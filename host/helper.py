#!/usr/bin/env python3
"""Root host helper for the CS2 admin panel.

Listens on a unix socket and exposes a small, strictly allowlisted set of
server operations. The web container never gets root, docker.sock or a shell.
"""
from __future__ import annotations

import base64
import grp
import json
import os
import re
import shutil
import signal
import socket
import socketserver
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

CS2_ROOT = os.environ.get("CS2_ROOT", "/srv/cs2-control")
SERVER_DIR = os.environ.get("CS2_SERVER_DIR", f"{CS2_ROOT}/cs2-dedicated")
CONFIG_DIR = os.environ.get("CS2_CONFIG_DIR", "/etc/cs2-control")
SOCKET_PATH = os.environ.get("CS2_HELPER_SOCKET", "/run/cs2-control/helper.sock")
SOCKET_GROUP = os.environ.get("CS2_SOCKET_GROUP", "cs2panel")
MODES_DIR = os.environ.get("CS2_MODES_DIR", f"{CS2_ROOT}/modes")
MODE_FILE = os.environ.get("CS2_MODE_FILE", f"{CONFIG_DIR}/current_mode")
RCON_ENV_FILE = os.environ.get("CS2_RCON_ENV_FILE", f"{CONFIG_DIR}/rcon.env")
UPDATE_LOG = os.environ.get("CS2_UPDATE_LOG", "/var/log/cs2-control/update.log")
SERVICE = os.environ.get("CS2_SYSTEMD_SERVICE", "cs2")
MODE_BIN = os.environ.get("CS2_MODE_BIN", "/usr/local/bin/cs2-mode")
ALLOWED_MODES = ("practice", "scrim", "wingman", "competitive", "casual", "deathmatch")
VANILLA_MODES = ("competitive", "casual", "deathmatch")
BOT_OVERRIDE_FILES = {
    "casual": "gamemode_casual_server.cfg",
    "competitive": "gamemode_competitive_server.cfg",
    "deathmatch": "gamemode_deathmatch_server.cfg",
}
SCRIM_MODE = "scrim"
WINGMAN_MODE = "wingman"
MATCH_MODES = (SCRIM_MODE, WINGMAN_MODE)
MAPS_DIR = os.environ.get("CS2_MAPS_DIR", f"{SERVER_DIR}/game/csgo/maps")
MAP_RE = re.compile(r"^(de|cs)_[a-z0-9_]+$")
SCRIM_PENDING_FILE = os.path.join(CONFIG_DIR, "scrim.pending.json")
MATCHZY_PLUGIN_DIR = os.environ.get(
    "CS2_MATCHZY_PLUGIN_DIR",
    f"{SERVER_DIR}/game/csgo/addons/counterstrikesharp/plugins/MatchZy",
)
MATCHZY_DB = os.path.join(MATCHZY_PLUGIN_DIR, "matchzy.db")
MATCHZY_MATCH_DIR = os.environ.get("CS2_MATCHZY_MATCH_DIR", f"{SERVER_DIR}/game/csgo/MatchZy")
MAX_MATCHZY_SNAPSHOT_BYTES = 64 * 1024 * 1024
MATCH_CONFIG_NAME_RE = re.compile(r"^cc-[0-9]+\.json$")
ONLINE_RE = re.compile(r'"([^"]*)<(\d+)><\[U:1:(\d+)\]><[^>]*>"\s+(connected, address|disconnected)')
JOURNAL_PID_RE = re.compile(r"\b(?:bash|sh|cs2|cs2\.sh)\[(\d+)\]:")

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


class HelperError(Exception):
    pass


def run_cmd(args: list[str], timeout: int = 10) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


# --------------------------------------------------------------------------
# system / metrics / mode
# --------------------------------------------------------------------------

def read_text(path: str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return default


def current_mode() -> str:
    return read_text(MODE_FILE, "unknown") or "unknown"


def system_status() -> dict:
    state_proc = run_cmd(["systemctl", "is-active", SERVICE], timeout=5)
    state = (state_proc.stdout or "").strip() or "unknown"
    restarts = 0
    try:
        r = run_cmd(["systemctl", "show", SERVICE, "-p", "NRestarts", "--value"], timeout=5)
        restarts = int((r.stdout or "0").strip() or 0)
    except (ValueError, subprocess.TimeoutExpired):
        pass
    return {
        "service": state,
        "mode": current_mode(),
        "restarts": restarts,
    }


def cpu_percent(sample_delay: float = 0.08) -> float | None:
    def snap():
        try:
            with open("/proc/stat", encoding="ascii") as fh:
                parts = fh.readline().split()
            nums = [int(x) for x in parts[1:]]
            idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
            return sum(nums), idle
        except Exception:
            return None

    first = snap()
    time.sleep(sample_delay)
    second = snap()
    if not first or not second:
        return None
    total_delta = second[0] - first[0]
    idle_delta = second[1] - first[1]
    if total_delta <= 0:
        return None
    return round(max(0.0, min(100.0, (1.0 - idle_delta / total_delta) * 100.0)), 1)


def memory_info() -> dict:
    vals: dict[str, int] = {}
    try:
        with open("/proc/meminfo", encoding="ascii") as fh:
            for line in fh:
                if ":" not in line:
                    continue
                key, value = line.split(":", 1)
                parts = value.strip().split()
                if parts and parts[0].isdigit():
                    vals[key] = int(parts[0])
    except OSError:
        pass
    total = vals.get("MemTotal", 0) * 1024
    available = vals.get("MemAvailable", vals.get("MemFree", 0) * 1024) * 1024
    used = max(0, total - available)
    percent = round(used / total * 100.0, 1) if total else 0.0
    return {"total": total, "used": used, "available": available, "percent": percent}


def disk_info() -> dict:
    usage = shutil.disk_usage("/")
    percent = round(usage.used / usage.total * 100.0, 1) if usage.total else 0.0
    return {
        "total": usage.total,
        "used": usage.used,
        "free": usage.free,
        "percent": percent,
    }


def uptime_seconds() -> float:
    try:
        return round(float(Path("/proc/uptime").read_text().split()[0]), 0)
    except Exception:
        return 0.0


def system_metrics() -> dict:
    load = os.getloadavg()
    return {
        "service": run_cmd(["systemctl", "is-active", SERVICE], timeout=5).stdout.strip() or "unknown",
        "mode": current_mode(),
        "uptime": uptime_seconds(),
        "cpu_percent": cpu_percent(),
        "cpu_count": os.cpu_count() or 0,
        "load": [round(x, 2) for x in load],
        "memory": memory_info(),
        "disk": disk_info(),
    }


# --------------------------------------------------------------------------
# modes
# --------------------------------------------------------------------------

def modes_list() -> list[str]:
    return [m for m in ALLOWED_MODES if (Path(MODES_DIR) / m / "server.cfg").is_file()]


def run_cs2_mode(mode: str) -> str:
    try:
        proc = run_cmd([MODE_BIN, mode], timeout=300)
    except subprocess.TimeoutExpired:
        raise HelperError("cs2-mode timed out")
    output = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    if proc.returncode != 0:
        raise HelperError(f"cs2-mode failed (rc={proc.returncode}): {output.strip()[-800:]}")
    return output.strip()


def mode_set(params: dict) -> dict:
    mode = str(params.get("mode", "")).strip()
    if mode not in ALLOWED_MODES or mode not in modes_list():
        raise HelperError(f"Unknown mode: {mode!r}")
    output = run_cs2_mode(mode)
    return {"mode": mode, "output": output, "status": system_status()}


# --------------------------------------------------------------------------
# per-mode settings (map, scrim rules, bots)
# --------------------------------------------------------------------------

def _atomic_write(path: Path, text: str) -> None:
    try:
        stat = path.stat()
    except OSError as exc:
        raise HelperError(f"cannot access {path}: {exc}")
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.chmod(tmp, stat.st_mode & 0o777)
    try:
        os.chown(tmp, stat.st_uid, stat.st_gid)
    except OSError:
        pass
    os.replace(tmp, path)


def _cfg_get(path: Path, key: str, default: str = "") -> str:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return default
    pattern = re.compile(r"^\s*" + re.escape(key) + r"(?:\s+(.*?))?\s*$")
    for line in lines:
        if line.lstrip().startswith("//"):
            continue
        match = pattern.match(line)
        if match:
            return (match.group(1) or "").strip()
    return default


def _cfg_set(path: Path, key: str, value: str) -> str | None:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise HelperError(f"cannot read {path}: {exc}")
    pattern = re.compile(r"^(\s*)" + re.escape(key) + r"(?:\s+(.*?))?\s*$")
    old: str | None = None
    replaced = False
    for index, line in enumerate(lines):
        if line.lstrip().startswith("//"):
            continue
        match = pattern.match(line)
        if match:
            old = (match.group(2) or "").strip()
            lines[index] = f"{key} {value}"
            replaced = True
            break
    if not replaced:
        lines.append(f"{key} {value}")
    _atomic_write(path, "\n".join(lines) + "\n")
    return old


def _bool_from_cfg(value: str, default: bool = False) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _bool_param(params: dict, key: str) -> bool:
    value = params.get(key)
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    raise HelperError(f"Invalid boolean field: {key}")


def _int_param(params: dict, key: str, minimum: int, maximum: int) -> int:
    value = params.get(key)
    if isinstance(value, bool):
        raise HelperError(f"Invalid number field: {key}")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise HelperError(f"Invalid number field: {key}")
    if number < minimum or number > maximum:
        raise HelperError(f"Field {key} must be between {minimum} and {maximum}")
    return number


def _mode_path(mode: str, name: str) -> Path:
    return Path(MODES_DIR) / mode / name


def available_maps() -> list[str]:
    names: set[str] = set()
    try:
        for entry in Path(MAPS_DIR).iterdir():
            if not entry.is_file() or entry.suffix != ".vpk":
                continue
            name = entry.stem
            if name.endswith("_vanity") or name.endswith("_night"):
                continue
            if MAP_RE.fullmatch(name):
                names.add(name)
    except OSError:
        pass
    return sorted(names)


def get_map_for_mode(mode: str) -> str:
    env = _mode_path(mode, "mode.env")
    try:
        text = env.read_text(encoding="utf-8")
    except OSError:
        return ""
    match = re.search(r"(?:^|\s)\+map\s+(\S+)", text)
    return match.group(1) if match else ""


def get_scrim_settings() -> dict:
    path = _mode_path(SCRIM_MODE, "config_override.cfg")
    ready_raw = _cfg_get(path, "matchzy_minimum_ready_required", "10")
    try:
        ready = int(ready_raw)
    except ValueError:
        ready = 10
    ready = max(1, min(30, ready))
    return {
        "knife_round": _bool_from_cfg(_cfg_get(path, "matchzy_knife_enabled_default", "1"), True),
        "playout": _bool_from_cfg(_cfg_get(path, "matchzy_playout_enabled_default", "1"), True),
        "ready_required": ready,
        "damage_report": _bool_from_cfg(_cfg_get(path, "matchzy_enable_damage_report", "1"), True),
    }


def _bot_override_path(mode: str) -> Path:
    return Path(MODES_DIR) / "common" / BOT_OVERRIDE_FILES[mode]


def get_bot_settings(mode: str) -> dict:
    # gamemode_<mode>_server.cfg is executed after the stock gamemode cfg,
    # so it is the source of truth (stock cfg forces bot_quota 10/1 in casual).
    path = _bot_override_path(mode)
    quota_raw = _cfg_get(path, "bot_quota", "")
    difficulty_raw = _cfg_get(path, "bot_difficulty", "")
    if quota_raw == "" or difficulty_raw == "":
        fallback = _mode_path(mode, "server.cfg")
        if quota_raw == "":
            quota_raw = _cfg_get(fallback, "bot_quota", "0")
        if difficulty_raw == "":
            difficulty_raw = _cfg_get(fallback, "bot_difficulty", "1")
    try:
        quota = max(0, min(30, int(quota_raw)))
    except ValueError:
        quota = 0
    try:
        difficulty = max(0, min(3, int(difficulty_raw)))
    except ValueError:
        difficulty = 1
    return {"bot_quota": quota, "bot_difficulty": difficulty}


def settings_overview() -> dict:
    return {
        "maps": available_maps(),
        "current_mode": current_mode(),
        "mode_maps": {mode: get_map_for_mode(mode) for mode in modes_list()},
        "scrim": get_scrim_settings(),
        "bots": {mode: get_bot_settings(mode) for mode in VANILLA_MODES},
    }


def _service_is_active() -> bool:
    try:
        proc = run_cmd(["systemctl", "is-active", SERVICE], timeout=5)
        return (proc.stdout or "").strip() == "active"
    except (OSError, subprocess.TimeoutExpired):
        return False


def _apply_scrim_runtime(settings: dict | None = None) -> dict:
    """Push MatchZy default settings into the running plugin without restarting CS2."""
    settings = settings or get_scrim_settings()
    commands = [
        f"matchzy_knife_enabled_default {'1' if settings.get('knife_round') else '0'}",
        f"matchzy_playout_enabled_default {'1' if settings.get('playout') else '0'}",
        f"matchzy_enable_damage_report {'1' if settings.get('damage_report') else '0'}",
        f"matchzy_minimum_ready_required {int(settings.get('ready_required', 10))}",
    ]
    outputs: list[str] = []
    try:
        for command in commands:
            outputs.append(rcon_exec(command).strip())
    except HelperError as exc:
        return {"ok": False, "output": "\n".join(outputs)[-1000:], "error": str(exc)}
    combined = "\n".join(output for output in outputs if output)
    if "unknown command" in combined.lower():
        return {
            "ok": False,
            "output": combined[-1000:],
            "error": "MatchZy не принял одну из команд настроек",
        }
    return {"ok": True, "output": combined[-1000:], "error": ""}


def _mark_scrim_pending() -> None:
    try:
        path = Path(SCRIM_PENDING_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(get_scrim_settings(), ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _clear_scrim_pending() -> None:
    try:
        Path(SCRIM_PENDING_FILE).unlink()
    except OSError:
        pass


def settings_map_set(params: dict) -> dict:
    map_name = str(params.get("map", "")).strip()
    if not MAP_RE.fullmatch(map_name) or map_name not in available_maps():
        raise HelperError(f"Unknown map: {map_name!r}")
    mode = current_mode()
    if mode not in ALLOWED_MODES or mode not in modes_list():
        raise HelperError(f"Current mode is unknown: {mode!r}")
    env_path = _mode_path(mode, "mode.env")
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HelperError(f"cannot read {env_path}: {exc}")
    updated, count = re.subn(r"(?<!\S)\+map\s+\S+", f"+map {map_name}", text, count=1)
    if count == 0:
        updated = text.rstrip("\n") + f" +map {map_name}\n"
    _atomic_write(env_path, updated)

    service_active = _service_is_active()
    result = {
        "mode": mode,
        "map": map_name,
        "service_active": service_active,
        "applied_live": False,
        "live_error": "",
        "output": "",
        "status": system_status(),
    }
    if not service_active:
        return result
    try:
        if mode in MATCH_MODES:
            status_raw = rcon_exec("get5_status")
            status_obj = _extract_json_object(status_raw)
            gamestate = status_obj.get("gamestate") if isinstance(status_obj, dict) else None
            if gamestate not in (None, "none"):
                rcon_exec("css_endmatch")
        result["output"] = rcon_exec(f"changelevel {map_name}").strip()
        result["applied_live"] = True
    except HelperError as exc:
        result["live_error"] = str(exc)
    result["status"] = system_status()
    return result


def settings_scrim_set(params: dict) -> dict:
    knife = _bool_param(params, "knife_round")
    playout = _bool_param(params, "playout")
    damage = _bool_param(params, "damage_report")
    ready = _int_param(params, "ready_required", 1, 30)
    for target_mode in MATCH_MODES:
        path = _mode_path(target_mode, "config_override.cfg")
        if path.is_file():
            _cfg_set(path, "matchzy_knife_enabled_default", "1" if knife else "0")
            _cfg_set(path, "matchzy_playout_enabled_default", "1" if playout else "0")
            _cfg_set(path, "matchzy_enable_damage_report", "1" if damage else "0")
            _cfg_set(path, "matchzy_minimum_ready_required", str(ready))

    current = current_mode()
    service_active = _service_is_active()
    result = {
        "settings": get_scrim_settings(),
        "current_mode": current,
        "service_active": service_active,
        "applied_live": False,
        "pending_next_match": False,
        "live_error": "",
        "output": "",
        "status": system_status(),
    }
    if current not in MATCH_MODES or not service_active:
        return result
    try:
        status_raw = rcon_exec("get5_status")
        status_obj = _extract_json_object(status_raw)
        gamestate = status_obj.get("gamestate") if isinstance(status_obj, dict) else None
        match_active = gamestate not in (None, "none")
    except HelperError as exc:
        result["live_error"] = str(exc)
        return result
    if match_active:
        _mark_scrim_pending()
        result["pending_next_match"] = True
        return result
    applied = _apply_scrim_runtime(get_scrim_settings())
    if applied["ok"]:
        _clear_scrim_pending()
    result["applied_live"] = applied["ok"]
    result["output"] = applied["output"]
    result["live_error"] = applied["error"]
    return result


def settings_bots_set(params: dict) -> dict:
    mode = str(params.get("mode", "")).strip()
    if mode not in VANILLA_MODES:
        raise HelperError(f"Bots are configurable only for: {', '.join(VANILLA_MODES)}")
    quota = _int_param(params, "bot_quota", 0, 30)
    difficulty = _int_param(params, "bot_difficulty", 0, 3)
    path = _mode_path(mode, "server.cfg")
    override_path = _bot_override_path(mode)
    for target in (path, override_path):
        _cfg_set(target, "bot_quota", str(quota))
        _cfg_set(target, "bot_quota_mode", "normal")
        _cfg_set(target, "bot_difficulty", str(difficulty))

    current = current_mode()
    service_active = _service_is_active()
    result = {
        "mode": mode,
        "bots": get_bot_settings(mode),
        "current_mode": current,
        "service_active": service_active,
        "applied_live": False,
        "live_error": "",
        "output": "",
        "status": system_status(),
    }
    if current != mode or not service_active:
        return result
    outputs: list[str] = []
    try:
        for command in (
            f"bot_quota {quota}",
            "bot_quota_mode normal",
            f"bot_difficulty {difficulty}",
        ):
            outputs.append(rcon_exec(command).strip())
        result["applied_live"] = True
        result["output"] = "\n".join(output for output in outputs if output)[-1000:]
    except HelperError as exc:
        result["live_error"] = str(exc)
        result["output"] = "\n".join(output for output in outputs if output)[-1000:]
    result["status"] = system_status()
    return result


def service_restart(_params: dict) -> dict:
    try:
        proc = run_cmd(["systemctl", "restart", SERVICE], timeout=60)
    except subprocess.TimeoutExpired:
        raise HelperError("systemctl restart timed out")
    output = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    if proc.returncode != 0:
        raise HelperError(f"systemctl restart failed: {output}")
    return {"status": system_status()}


# --------------------------------------------------------------------------
# RCON
# --------------------------------------------------------------------------

def load_rcon_env() -> dict[str, str]:
    env: dict[str, str] = {}
    try:
        with open(RCON_ENV_FILE, encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip().strip('"').strip("'")
    except OSError:
        pass
    return env


def _rcon_pack(packet_id: int, packet_type: int, body: str) -> bytes:
    payload = body.encode("utf-8") + b"\x00\x00"
    # size = id(4) + type(4) + body + 2 nulls
    return struct.pack("<iii", 4 + 4 + len(payload), packet_id, packet_type) + payload


def _rcon_read(sock: socket.socket):
    raw_size = sock.recv(4)
    if len(raw_size) < 4:
        return None
    size = struct.unpack("<i", raw_size)[0]
    if size < 10 or size > 1024 * 1024:
        return None
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            return None
        data += chunk
    packet_id, packet_type = struct.unpack("<ii", data[:8])
    body = data[8:-2].decode("utf-8", "replace")
    return packet_id, packet_type, body


def rcon_exec(command: str) -> str:
    env = load_rcon_env()
    host = env.get("CS2_RCON_HOST", "127.0.0.1")
    port = int(env.get("CS2_RCON_PORT", "27015"))
    password = env.get("CS2_RCON_PASSWORD", "")
    if not password:
        raise HelperError("RCON password is not configured")
    try:
        sock = socket.create_connection((host, port), timeout=5)
    except OSError as exc:
        raise HelperError(f"RCON connection failed: {exc}")
    try:
        sock.settimeout(5)
        sock.sendall(_rcon_pack(1, 3, password))
        while True:
            packet = _rcon_read(sock)
            if packet is None:
                raise HelperError("RCON connection closed during auth")
            packet_id, _ptype, _body = packet
            if packet_id == -1:
                raise HelperError("RCON authentication failed")
            if packet_id == 1:
                break

        sock.sendall(_rcon_pack(2, 2, command))
        sock.settimeout(1.0)
        chunks: list[str] = []
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                packet = _rcon_read(sock)
            except socket.timeout:
                break
            if packet is None:
                break
            packet_id, _ptype, body = packet
            if packet_id == 2:
                if body:
                    chunks.append(body)
                else:
                    break
        return "".join(chunks)
    finally:
        try:
            sock.close()
        except OSError:
            pass


def validate_rcon(command: str) -> str:
    if not isinstance(command, str):
        raise HelperError("Command must be a string")
    cmd = command.strip()
    if not cmd:
        raise HelperError("Empty command")
    if len(cmd) > 300 or any(ch in cmd for ch in "\r\n\x00"):
        raise HelperError("Command contains forbidden characters")
    if any(ord(ch) < 32 for ch in cmd):
        raise HelperError("Command contains control characters")

    if cmd in {
        "status",
        "meta list",
        "css_plugins list",
        "bot_kick",
        "mp_warmup_start",
        "mp_warmup_end",
        "css_prac",
        "css_exitprac",
        "css_endmatch",
        "css_forceunpause",
    }:
        return cmd

    patterns = [
        r"say .{1,200}",
        r"changelevel [a-z0-9_]{1,64}",
        r"mp_restartgame [1-9][0-9]?",
        r"kickid [0-9]{1,6}( .{1,120})?",
        r"banid 0 [0-9]{1,20}( .{1,120})?",
        r"sv_password [^ ]{1,64}",
    ]
    for pattern in patterns:
        if re.fullmatch(pattern, cmd):
            return cmd
    raise HelperError("Command is not allowed by the server allowlist")


def rcon_action(params: dict) -> dict:
    cmd = validate_rcon(params.get("command", ""))
    output = rcon_exec(cmd)
    return {"command": cmd, "output": output}


# --------------------------------------------------------------------------
# MatchZy: stats snapshot, online players, scrim status/load
# --------------------------------------------------------------------------

def matchzy_snapshot(_params: dict) -> dict:
    db_path = Path(MATCHZY_DB)
    if not db_path.is_file():
        raise HelperError("MatchZy database not found")
    fd, tmp_name = tempfile.mkstemp(prefix="matchzy-snapshot-", suffix=".db")
    os.close(fd)
    try:
        try:
            src = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
        except sqlite3.Error as exc:
            raise HelperError(f"cannot open matchzy.db: {exc}") from exc
        try:
            dst = sqlite3.connect(tmp_name)
            try:
                src.backup(dst)
            finally:
                dst.close()
        except sqlite3.Error as exc:
            raise HelperError(f"cannot snapshot matchzy.db: {exc}") from exc
        finally:
            src.close()
        size = os.path.getsize(tmp_name)
        if size > MAX_MATCHZY_SNAPSHOT_BYTES:
            raise HelperError("matchzy.db snapshot is too large")
        data = Path(tmp_name).read_bytes()
        return {
            "snapshot_b64": base64.b64encode(data).decode("ascii"),
            "size": size,
            "mtime": db_path.stat().st_mtime,
        }
    finally:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass


def _extract_json_object(text: str) -> dict | None:
    if not text:
        return None
    decoder = json.JSONDecoder()
    for index, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            obj, _end = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def scrim_status(_params: dict) -> dict:
    mode = current_mode()
    try:
        output = rcon_exec("get5_status")
    except HelperError as exc:
        return {"mode": mode, "status": None, "raw": "", "error": str(exc), "scrim_settings_applied": None}
    status_obj = _extract_json_object(output)
    applied = None
    if (
        mode in MATCH_MODES
        and isinstance(status_obj, dict)
        and status_obj.get("gamestate") == "none"
        and Path(SCRIM_PENDING_FILE).is_file()
        and _service_is_active()
    ):
        res = _apply_scrim_runtime(get_scrim_settings())
        if res["ok"]:
            _clear_scrim_pending()
        applied = {"ok": res["ok"], "output": res["output"], "error": res["error"]}
    return {
        "mode": mode,
        "status": status_obj,
        "raw": output[-3000:],
        "error": "",
        "scrim_settings_applied": applied,
    }


def scrim_loadmatch(params: dict) -> dict:
    filename = str(params.get("filename", "")).strip()
    base = filename[len("MatchZy/"):] if filename.startswith("MatchZy/") else filename
    if not MATCH_CONFIG_NAME_RE.fullmatch(base):
        raise HelperError("Invalid match config filename")
    config = params.get("config")
    if not isinstance(config, dict):
        raise HelperError("Invalid match config")
    for key in ("maplist", "team1", "team2", "num_maps", "matchid"):
        if key not in config:
            raise HelperError(f"Match config is missing {key}")
    matchid = config.get("matchid")
    if isinstance(matchid, bool) or not isinstance(matchid, int) or matchid <= 0:
        raise HelperError("Match config matchid must be a positive integer")
    payload = json.dumps(config, ensure_ascii=False, separators=(",", ":"))
    if len(payload.encode("utf-8")) > 256 * 1024:
        raise HelperError("Match config is too large")

    target_dir = Path(MATCHZY_MATCH_DIR)
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HelperError(f"cannot create match config dir: {exc}") from exc
    target = target_dir / base
    tmp = target.with_name(target.name + ".tmp")
    try:
        tmp.write_text(payload, encoding="utf-8")
        try:
            st = (Path(SERVER_DIR) / "game" / "csgo").stat()
            os.chown(tmp, st.st_uid, st.st_gid)
        except OSError:
            pass
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except OSError as exc:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise HelperError(f"cannot write match config: {exc}") from exc

    rel = f"MatchZy/{base}"
    scrim_settings_applied = None
    if current_mode() in MATCH_MODES:
        scrim_settings_applied = _apply_scrim_runtime(get_scrim_settings())
        if scrim_settings_applied["ok"]:
            _clear_scrim_pending()
    loaded = False
    status_obj = None
    last_raw = ""
    last_error = ""
    attempts = 0
    for attempts in range(1, 21):
        try:
            rcon_exec(f"matchzy_loadmatch {rel}")
        except HelperError as exc:
            last_error = str(exc)
        try:
            raw = rcon_exec("get5_status")
            last_raw = raw
            status_obj = _extract_json_object(raw)
            if isinstance(status_obj, dict) and status_obj.get("matchid") is not None:
                try:
                    if int(status_obj["matchid"]) == matchid:
                        loaded = True
                        break
                except (TypeError, ValueError):
                    pass
        except HelperError as exc:
            last_error = str(exc)
        if attempts < 20:
            time.sleep(1.5)
    return {
        "loaded": loaded,
        "filename": rel,
        "attempts": attempts,
        "output": last_raw[-3000:],
        "status": status_obj,
        "error": last_error,
        "scrim_settings_applied": scrim_settings_applied,
    }


def players_online(_params: dict) -> dict:
    try:
        proc = run_cmd(
            ["journalctl", "-u", SERVICE, "-b", "-n", "6000", "--no-pager", "--output=short-iso"],
            timeout=15,
        )
    except subprocess.TimeoutExpired as exc:
        raise HelperError("journalctl timed out") from exc
    players: dict[int, dict] = {}
    last_pid: str | None = None
    for line in (proc.stdout or "").splitlines():
        pid_match = JOURNAL_PID_RE.search(line)
        if pid_match:
            pid = pid_match.group(1)
            if last_pid is not None and pid != last_pid:
                players.clear()
            last_pid = pid
        match = ONLINE_RE.search(line)
        if not match:
            continue
        name, _uid, account_id_raw, action = match.groups()
        try:
            account_id = int(account_id_raw)
        except ValueError:
            continue
        if account_id <= 0:
            continue
        if action.startswith("connected"):
            clean_name = ANSI_RE.sub("", name).strip()[:64] or f"Player {account_id}"
            players[account_id] = {
                "steam_id64": str(76561197960265728 + account_id),
                "account_id": account_id,
                "name": clean_name,
            }
        else:
            players.pop(account_id, None)
    return {"players": list(players.values())}


# --------------------------------------------------------------------------
# logs
# --------------------------------------------------------------------------

def logs_action(params: dict) -> dict:
    source = str(params.get("source", "journal"))
    try:
        lines = int(params.get("lines", 200))
    except (TypeError, ValueError):
        lines = 200
    lines = max(20, min(500, lines))

    if source == "update":
        text = ""
        try:
            with open(UPDATE_LOG, encoding="utf-8", errors="replace") as fh:
                text = "".join(fh.readlines()[-lines:])
        except OSError:
            text = "update log is not available yet"
        return {"source": "update", "text": ANSI_RE.sub("", text), "lines": lines}

    if source == "journal":
        proc = run_cmd(
            ["journalctl", "-u", SERVICE, "-n", str(lines), "--no-pager", "--output=short-iso"],
            timeout=10,
        )
        return {"source": "journal", "text": proc.stdout or proc.stderr, "lines": lines}

    raise HelperError(f"Unknown log source: {source!r}")


# --------------------------------------------------------------------------
# dispatch / server
# --------------------------------------------------------------------------

def dispatch(action: str, params: dict) -> dict:
    if action == "ping":
        return {"pong": True, "time": time.time()}
    if action in ("status", "metrics"):
        return system_status() if action == "status" else system_metrics()
    if action == "modes.list":
        return {"modes": modes_list(), "current": current_mode()}
    if action == "mode.set":
        return mode_set(params)
    if action == "settings.overview":
        return settings_overview()
    if action == "settings.map.set":
        return settings_map_set(params)
    if action == "settings.scrim.set":
        return settings_scrim_set(params)
    if action == "settings.bots.set":
        return settings_bots_set(params)
    if action == "service.restart":
        return service_restart(params)
    if action == "rcon":
        return rcon_action(params)
    if action == "logs":
        return logs_action(params)
    if action == "stats.matchzy_snapshot":
        return matchzy_snapshot(params)
    if action == "players.online":
        return players_online(params)
    if action == "scrim.status":
        return scrim_status(params)
    if action == "scrim.loadmatch":
        return scrim_loadmatch(params)
    raise HelperError(f"Unknown action: {action!r}")


class Handler(socketserver.StreamRequestHandler):
    def handle(self) -> None:
        try:
            raw = self.rfile.readline(65536)
            if not raw:
                return
            request = json.loads(raw.decode("utf-8"))
            if not isinstance(request, dict):
                raise HelperError("Invalid request")
            action = str(request.get("action", ""))
            params = request.get("params") or {}
            if not isinstance(params, dict):
                raise HelperError("Invalid params")
            data = dispatch(action, params)
            response = {"ok": True, "data": data}
        except HelperError as exc:
            response = {"ok": False, "error": str(exc)}
        except json.JSONDecodeError:
            response = {"ok": False, "error": "Invalid JSON"}
        except Exception as exc:  # pragma: no cover - defensive
            traceback.print_exc()
            response = {"ok": False, "error": f"Internal helper error: {type(exc).__name__}"}
        try:
            self.wfile.write((json.dumps(response, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError:
            pass


class ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    os.umask(0o027)
    sock_path = Path(SOCKET_PATH)
    sock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(sock_path.parent, 0o755)
    except OSError:
        pass
    if sock_path.exists():
        try:
            sock_path.unlink()
        except OSError:
            pass

    server = ThreadingUnixServer(str(sock_path), Handler)
    try:
        gid = grp.getgrnam(SOCKET_GROUP).gr_gid
    except KeyError:
        gid = 0
    try:
        os.chown(sock_path, 0, gid)
        os.chmod(sock_path, 0o660)
    except OSError as exc:
        print(f"helper: could not set socket ownership: {exc}", file=sys.stderr, flush=True)

    def stop(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"helper: listening on {sock_path}", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    finally:
        server.server_close()
        try:
            sock_path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
