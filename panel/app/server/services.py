from __future__ import annotations

import json
import re
import socket
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.utils import timezone

MODES = [
    {
        "key": "practice",
        "label": "Тренировка",
        "code": "PR",
        "subtitle": "Practice",
        "description": "Бесконечный варм, раскидки, noclip, боты. MatchZy practice + NadeLauncher.",
        "accent": "green",
        "tag": "30 слотов",
    },
    {
        "key": "scrim",
        "label": "Скрим 5v5",
        "code": "SC",
        "subtitle": "MatchZy scrim",
        "description": "Ready, knife-раунд, паузы, тренерские слоты. 10 игроков + спеки.",
        "accent": "orange",
        "tag": "30 слотов",
    },
    {
        "key": "wingman",
        "label": "2×2 Wingman",
        "code": "WG",
        "subtitle": "Wingman 2×2",
        "description": "Соревновательный Wingman 2×2 через MatchZy: 4 игрока, овертайм, ножевой раунд.",
        "accent": "blue",
        "tag": "30 слотов",
    },
    {
        "key": "competitive",
        "label": "Соревновательный",
        "code": "CP",
        "subtitle": "Vanilla Competitive",
        "description": "Стандартные правила Competitive: 5v5, экономика, MR12.",
        "accent": "red",
        "tag": "30 слотов",
    },
    {
        "key": "casual",
        "label": "Обычный",
        "code": "CL",
        "subtitle": "Casual",
        "description": "Ванильный Casual: свободная закупка, 10v10.",
        "accent": "blue",
        "tag": "30 слотов",
    },
    {
        "key": "deathmatch",
        "label": "Deathmatch",
        "code": "DM",
        "subtitle": "DM FFA",
        "description": "Ванильный Deathmatch на активных картах, без ботов.",
        "accent": "purple",
        "tag": "30 слотов",
    },
]
MODE_KEYS = [m["key"] for m in MODES]
VANILLA_MODE_KEYS = ("casual", "competitive", "deathmatch")

TYPE_LABELS = {
    "smoke": "Дым",
    "flash": "Флешка",
    "molotov": "Молотов",
    "he": "HE",
    "decoy": "Декоя",
    "": "Не указан",
}


class HelperError(Exception):
    pass


class A2SError(Exception):
    pass


# ---------------------------------------------------------------------------
# host helper (unix socket)
# ---------------------------------------------------------------------------

def helper_call(action: str, params: dict | None = None, timeout: float = 30) -> dict:
    sock_path = settings.CS2_HELPER_SOCKET
    payload = json.dumps({"action": action, "params": params or {}}, ensure_ascii=False) + "\n"
    chunks: list[bytes] = []
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(sock_path)
            sock.sendall(payload.encode("utf-8"))
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                if b"\n" in chunk:
                    break
    except (OSError, socket.timeout) as exc:
        raise HelperError(f"host-helper недоступен: {exc}") from exc

    raw = b"".join(chunks).decode("utf-8", "replace").strip()
    if not raw:
        raise HelperError("host-helper вернул пустой ответ")
    try:
        response = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HelperError("host-helper вернул некорректный ответ") from exc
    if not isinstance(response, dict):
        raise HelperError("host-helper вернул некорректный ответ")
    if not response.get("ok"):
        raise HelperError(str(response.get("error") or "неизвестная ошибка host-helper"))
    data = response.get("data")
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# A2S (Source server query)
# ---------------------------------------------------------------------------

def a2s_query(timeout: float = 1.5) -> dict:
    host = settings.CS2_SERVER_HOST
    port = int(settings.CS2_SERVER_PORT)
    req = b"\xff\xff\xff\xffTSource Engine Query\x00"
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        sock.sendto(req, (host, port))
        data, _ = sock.recvfrom(4096)
        if len(data) > 8 and data[4:5] == b"A":
            sock.sendto(req + data[5:9], (host, port))
            data, _ = sock.recvfrom(4096)
    except (OSError, socket.timeout) as exc:
        raise A2SError("сервер не отвечает на A2S-запрос") from exc
    finally:
        try:
            sock.close()
        except OSError:
            pass

    if len(data) < 6 or data[4:5] != b"I":
        raise A2SError("некорректный A2S-ответ")

    def cstr(index: int) -> tuple[str, int]:
        try:
            end = data.index(b"\x00", index)
        except ValueError as exc:
            raise A2SError("не удалось разобрать A2S-ответ") from exc
        return data[index:end].decode("utf-8", "replace"), end + 1

    try:
        i = 6  # skip header (4) + 'I' (1) + protocol (1)
        name, i = cstr(i)
        mapname, i = cstr(i)
        folder, i = cstr(i)
        game, i = cstr(i)
        i += 2  # appid
        players, maxplayers, bots = data[i], data[i + 1], data[i + 2]
    except (IndexError, A2SError) as exc:
        raise A2SError("не удалось разобрать A2S-ответ") from exc

    return {
        "name": name,
        "map": mapname,
        "folder": folder,
        "game": game,
        "players": players,
        "maxplayers": maxplayers,
        "bots": bots,
    }


# ---------------------------------------------------------------------------
# RCON status parsing
# ---------------------------------------------------------------------------

PLAYER_LINE_RE = re.compile(
    r"^\s*(\d+)\s+(\S+)\s+(\d+)\s+(\d+)\s+(\S+)\s+(\d+)\s+(\S+)\s+'(.*)'\s*$"
)
SUMMARY_RE = re.compile(
    r"^players\s*:\s*(\d+)\s+humans,\s*(\d+)\s+bots\s*\((\d+)\s+max\)", re.MULTILINE
)


def parse_rcon_status(text: str) -> dict:
    result = {"humans": 0, "bots": 0, "max": 0, "players": []}
    match = SUMMARY_RE.search(text or "")
    if match:
        result["humans"] = int(match.group(1))
        result["bots"] = int(match.group(2))
        result["max"] = int(match.group(3))
    in_players = False
    for line in (text or "").splitlines():
        if line.strip() == "---------players--------":
            in_players = True
            continue
        if not in_players:
            continue
        if line.strip().startswith("#end"):
            break
        player = PLAYER_LINE_RE.match(line)
        if not player:
            continue
        userid, connected, ping, loss, state, rate, adr, name = player.groups()
        if userid == "65535" or connected.upper() == "BOT":
            continue
        result["players"].append(
            {
                "userid": int(userid),
                "time": connected,
                "ping": int(ping),
                "loss": int(loss),
                "state": state,
                "rate": int(rate),
                "adr": adr,
                "name": name,
            }
        )
    return result


def format_duration(seconds: float | int | None) -> str:
    try:
        total = int(float(seconds or 0))
    except (TypeError, ValueError):
        total = 0
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    parts = []
    if days:
        parts.append(f"{days}д")
    if hours:
        parts.append(f"{hours}ч")
    if minutes:
        parts.append(f"{minutes}м")
    if not parts:
        parts.append(f"{secs}с")
    return " ".join(parts[:2])


# ---------------------------------------------------------------------------
# high level status / actions
# ---------------------------------------------------------------------------

def collect_status() -> dict:
    result = {
        "helper_ok": False,
        "helper_error": "",
        "service": "unknown",
        "mode": "unknown",
        "restarts": 0,
        "metrics": None,
        "server": None,
        "server_error": "",
        "players": None,
        "players_error": "",
        "meta_list": "",
        "css_plugins": "",
        "checked_at": timezone.now().isoformat(),
    }

    try:
        status = helper_call("status", timeout=6)
        result.update(
            helper_ok=True,
            service=status.get("service", "unknown"),
            mode=status.get("mode", "unknown"),
            restarts=status.get("restarts", 0),
        )
    except HelperError as exc:
        result["helper_error"] = str(exc)

    try:
        metrics = helper_call("metrics", timeout=6)
        if isinstance(metrics, dict):
            metrics["uptime_human"] = format_duration(metrics.get("uptime"))
            result["metrics"] = metrics
    except HelperError as exc:
        if not result["helper_error"]:
            result["helper_error"] = str(exc)

    try:
        result["server"] = a2s_query()
    except A2SError as exc:
        result["server_error"] = str(exc)

    if result["helper_ok"] and result["service"] == "active":
        try:
            out = helper_call("rcon", {"command": "status"}, timeout=12).get("output", "")
            result["players"] = parse_rcon_status(out)
        except HelperError as exc:
            result["players_error"] = str(exc)
        try:
            result["meta_list"] = helper_call("rcon", {"command": "meta list"}, timeout=12).get("output", "").strip()
        except HelperError:
            pass
        try:
            result["css_plugins"] = helper_call("rcon", {"command": "css_plugins list"}, timeout=12).get("output", "").strip()
        except HelperError:
            pass
    elif result["service"] != "active":
        result["players_error"] = "Сервер остановлен"

    return result


def switch_mode(mode: str) -> dict:
    if mode not in MODE_KEYS:
        raise HelperError("Неизвестный режим")
    return helper_call("mode.set", {"mode": mode}, timeout=320)


def run_rcon(command: str) -> str:
    return helper_call("rcon", {"command": command}, timeout=15).get("output", "")


def get_logs(source: str = "journal", lines: int = 200) -> str:
    return helper_call("logs", {"source": source, "lines": int(lines)}, timeout=15).get("text", "")


# ---------------------------------------------------------------------------
# per-mode settings
# ---------------------------------------------------------------------------

def settings_overview() -> dict:
    return helper_call("settings.overview", timeout=15)


def set_map(map_name: str) -> dict:
    return helper_call("settings.map.set", {"map": map_name}, timeout=35)


def set_scrim_settings(knife_round: bool, playout: bool, ready_required: int, damage_report: bool) -> dict:
    return helper_call(
        "settings.scrim.set",
        {
            "knife_round": bool(knife_round),
            "playout": bool(playout),
            "ready_required": int(ready_required),
            "damage_report": bool(damage_report),
        },
        timeout=30,
    )


def set_bot_settings(mode: str, bot_quota: int, bot_difficulty: int) -> dict:
    return helper_call(
        "settings.bots.set",
        {"mode": mode, "bot_quota": int(bot_quota), "bot_difficulty": int(bot_difficulty)},
        timeout=30,
    )


# ---------------------------------------------------------------------------
# lineups
# ---------------------------------------------------------------------------

def normalize_type(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    aliases = {
        "molly": "molotov",
        "incendiary": "molotov",
        "molotov": "molotov",
        "flashbang": "flash",
        "flash": "flash",
        "hegrenade": "he",
        "he": "he",
        "smoke": "smoke",
        "decoy": "decoy",
    }
    return aliases.get(value, value)


def type_label(raw: str | None) -> str:
    value = normalize_type(raw)
    return TYPE_LABELS.get(value, value or TYPE_LABELS[""])


def load_lineups() -> list[dict]:
    items: list[dict] = []

    # NadeLauncher: one JSON array per map in data/lineups/.
    lineups_dir = Path(settings.CS2_LINEUPS_DIR)
    try:
        files = sorted(lineups_dir.glob("*.json"))
    except OSError:
        files = []
    for path in files:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, list):
            continue
        for entry in raw:
            if not isinstance(entry, dict):
                continue
            gtype = normalize_type(entry.get("grenadeType"))
            items.append(
                {
                    "source": "nadelauncher",
                    "source_label": "NadeLauncher",
                    "map": str(entry.get("mapName") or path.stem),
                    "name": str(entry.get("name") or "Без названия"),
                    "type": gtype,
                    "type_label": TYPE_LABELS.get(gtype, gtype or TYPE_LABELS[""]),
                    "description": str(entry.get("description") or ""),
                    "id": str(entry.get("id") or ""),
                    "creator": str(entry.get("creatorId") or ""),
                    "throw_type": str(entry.get("throwType") or ""),
                    "throw_strength": str(entry.get("throwStrength") or ""),
                    "pos": "",
                }
            )

    # MatchZy: cfg/MatchZy/savednades.json = {owner: {name: {Map, Type, Desc, ...}}}.
    saved_path = Path(settings.CS2_MATCHZY_DIR) / "savednades.json"
    try:
        saved = json.loads(saved_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        saved = {}
    if isinstance(saved, dict):
        for owner, nades in saved.items():
            if not isinstance(nades, dict):
                continue
            for name, info in nades.items():
                if not isinstance(info, dict):
                    continue
                gtype = normalize_type(info.get("Type"))
                items.append(
                    {
                        "source": "matchzy",
                        "source_label": "MatchZy",
                        "map": str(info.get("Map") or "unknown"),
                        "name": str(name),
                        "type": gtype,
                        "type_label": TYPE_LABELS.get(gtype, gtype or TYPE_LABELS[""]),
                        "description": str(info.get("Desc") or ""),
                        "id": "",
                        "creator": "Общая база" if owner == "default" else str(owner),
                        "throw_type": "",
                        "throw_strength": "",
                        "pos": str(info.get("LineupPos") or ""),
                    }
                )
    return items


# ---------------------------------------------------------------------------
# demos / backups
# ---------------------------------------------------------------------------

def list_files(directory, suffixes: tuple[str, ...]) -> list[dict]:
    base = Path(directory)
    try:
        paths = list(base.iterdir())
    except OSError:
        return []
    items: list[dict] = []
    for path in paths:
        try:
            if not path.is_file():
                continue
            lower = path.name.lower()
            if not any(lower.endswith(suffix) for suffix in suffixes):
                continue
            stat = path.stat()
            items.append(
                {
                    "name": path.name,
                    "size": stat.st_size,
                    "mtime": datetime.fromtimestamp(stat.st_mtime, tz=timezone.get_current_timezone()),
                }
            )
        except OSError:
            continue
    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items


def safe_file_path(directory, filename: str):
    if not filename or Path(filename).name != filename:
        return None
    base = Path(directory).resolve()
    try:
        candidate = (base / filename).resolve()
    except OSError:
        return None
    if candidate.parent != base or not candidate.is_file():
        return None
    return candidate
