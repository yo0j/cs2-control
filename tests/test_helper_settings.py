from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HELPER_PATH = Path(__file__).resolve().parent.parent / "host" / "helper.py"
spec = importlib.util.spec_from_file_location("cs2_control_helper", HELPER_PATH)
helper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(helper)


class HelperSettingsHotApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.modes = root / "modes"
        self.maps = root / "maps"
        self.config = root / "config"
        self.server = root / "cs2-dedicated"
        self.match_dir = root / "MatchZy"
        self.config.mkdir(parents=True)
        self.maps.mkdir()
        self.modes.mkdir()
        self.match_dir.mkdir()
        for map_name in ("de_dust2", "de_mirage"):
            (self.maps / f"{map_name}.vpk").write_bytes(b"")
        for mode in ("practice", "scrim", "wingman", "competitive", "casual", "deathmatch"):
            mode_dir = self.modes / mode
            mode_dir.mkdir()
            (mode_dir / "mode.env").write_text(f"+game_type 0 +map de_dust2 +maxplayers 30\n", encoding="utf-8")
            (mode_dir / "server.cfg").write_text("hostname \"Test\"\nbot_quota 0\nbot_difficulty 1\n", encoding="utf-8")
            if mode in ("scrim", "wingman"):
                (mode_dir / "config_override.cfg").write_text(
                    "matchzy_autostart_mode 1\n"
                    "matchzy_knife_enabled_default 1\n"
                    "matchzy_minimum_ready_required 10\n"
                    "matchzy_playout_enabled_default 1\n"
                    "matchzy_enable_damage_report 1\n",
                    encoding="utf-8",
                )
        common = self.modes / "common"
        common.mkdir()
        for filename in (
            "gamemode_casual_server.cfg",
            "gamemode_competitive_server.cfg",
            "gamemode_deathmatch_server.cfg",
        ):
            (common / filename).write_text("bot_quota 0\nbot_quota_mode normal\nbot_difficulty 1\n", encoding="utf-8")
        self.mode_file = self.config / "current_mode"
        self.mode_file.write_text("casual\n", encoding="utf-8")
        self.pending_file = self.config / "scrim.pending.json"

        patches = [
            patch.object(helper, "MODES_DIR", str(self.modes)),
            patch.object(helper, "MAPS_DIR", str(self.maps)),
            patch.object(helper, "CONFIG_DIR", str(self.config)),
            patch.object(helper, "MODE_FILE", str(self.mode_file)),
            patch.object(helper, "SCRIM_PENDING_FILE", str(self.pending_file)),
            patch.object(helper, "SERVER_DIR", str(self.server)),
            patch.object(helper, "MATCHZY_MATCH_DIR", str(self.match_dir)),
            patch.object(helper, "run_cs2_mode", side_effect=AssertionError("run_cs2_mode must not be called")),
            patch.object(helper, "system_status", return_value={"service": "active", "mode": "casual", "restarts": 0}),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def _set_mode(self, mode: str):
        self.mode_file.write_text(f"{mode}\n", encoding="utf-8")

    def _rcon(self, calls, gamestate="none", matchid=None, fail_commands=None):
        fail_commands = fail_commands or set()
        loaded = {"value": False}

        def fake(command: str) -> str:
            calls.append(command)
            if command == "get5_status":
                if loaded["value"] and matchid is not None:
                    return json.dumps({"gamestate": "warmup", "matchid": matchid})
                return json.dumps({"gamestate": gamestate, "matchid": matchid if gamestate not in ("none", None) else None})
            if command.startswith("matchzy_loadmatch"):
                loaded["value"] = True
                return ""
            if command in fail_commands:
                raise helper.HelperError("rcon failed")
            return ""

        return fake

    def test_map_live_changelevel_without_restart(self):
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls)
        ):
            result = helper.settings_map_set({"map": "de_mirage"})
        self.assertTrue(result["applied_live"])
        self.assertTrue(result["service_active"])
        self.assertEqual(calls, ["changelevel de_mirage"])
        self.assertIn("+map de_mirage", (self.modes / "casual" / "mode.env").read_text(encoding="utf-8"))

    def test_map_in_scrim_with_loaded_match_ends_match_first(self):
        self._set_mode("scrim")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="live")
        ):
            result = helper.settings_map_set({"map": "de_mirage"})
        self.assertTrue(result["applied_live"])
        self.assertEqual(calls, ["get5_status", "css_endmatch", "changelevel de_mirage"])
        self.assertIn("+map de_mirage", (self.modes / "scrim" / "mode.env").read_text(encoding="utf-8"))

    def test_map_in_wingman_with_loaded_match_ends_match_first(self):
        self._set_mode("wingman")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="live")
        ):
            result = helper.settings_map_set({"map": "de_mirage"})
        self.assertTrue(result["applied_live"])
        self.assertEqual(calls, ["get5_status", "css_endmatch", "changelevel de_mirage"])
        self.assertIn("+map de_mirage", (self.modes / "wingman" / "mode.env").read_text(encoding="utf-8"))

    def test_map_saved_when_service_inactive(self):
        calls = []
        with patch.object(helper, "_service_is_active", return_value=False), patch.object(
            helper, "rcon_exec", side_effect=AssertionError("rcon must not be called")
        ):
            result = helper.settings_map_set({"map": "de_mirage"})
        self.assertFalse(result["applied_live"])
        self.assertFalse(result["service_active"])
        self.assertEqual(result["live_error"], "")
        self.assertEqual(calls, [])

    def test_map_live_rcon_error_is_nonfatal(self):
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, fail_commands={"changelevel de_mirage"})
        ):
            result = helper.settings_map_set({"map": "de_mirage"})
        self.assertFalse(result["applied_live"])
        self.assertTrue(result["service_active"])
        self.assertIn("rcon failed", result["live_error"])
        self.assertIn("+map de_mirage", (self.modes / "casual" / "mode.env").read_text(encoding="utf-8"))

    def test_scrim_settings_apply_live_when_idle(self):
        self._set_mode("scrim")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="none")
        ):
            result = helper.settings_scrim_set(
                {"knife_round": False, "playout": False, "damage_report": False, "ready_required": 8}
            )
        self.assertTrue(result["applied_live"])
        self.assertFalse(result["pending_next_match"])
        self.assertFalse(self.pending_file.exists())
        self.assertEqual(
            calls,
            [
                "get5_status",
                "matchzy_knife_enabled_default 0",
                "matchzy_playout_enabled_default 0",
                "matchzy_enable_damage_report 0",
                "matchzy_minimum_ready_required 8",
            ],
        )
        text = (self.modes / "scrim" / "config_override.cfg").read_text(encoding="utf-8")
        self.assertIn("matchzy_knife_enabled_default 0", text)
        self.assertIn("matchzy_playout_enabled_default 0", text)
        self.assertIn("matchzy_enable_damage_report 0", text)
        self.assertIn("matchzy_minimum_ready_required 8", text)

    def test_scrim_settings_deferred_during_active_match_then_applied_when_idle(self):
        self._set_mode("scrim")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="live")
        ):
            result = helper.settings_scrim_set(
                {"knife_round": False, "playout": False, "damage_report": False, "ready_required": 8}
            )
        self.assertFalse(result["applied_live"])
        self.assertTrue(result["pending_next_match"])
        self.assertTrue(self.pending_file.exists())
        self.assertEqual(calls, ["get5_status"])
        # When the match is over (gamestate none), status applies the pending settings once.
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="none")
        ):
            status = helper.scrim_status({})
        self.assertEqual(calls[0], "get5_status")
        self.assertIn("matchzy_knife_enabled_default 0", calls)
        self.assertTrue(status["scrim_settings_applied"]["ok"])
        self.assertFalse(self.pending_file.exists())

    def test_scrim_settings_apply_live_in_wingman_mode_and_sync_both_configs(self):
        self._set_mode("wingman")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="none")
        ):
            result = helper.settings_scrim_set(
                {"knife_round": False, "playout": False, "damage_report": False, "ready_required": 4}
            )
        self.assertTrue(result["applied_live"])
        self.assertEqual(result["current_mode"], "wingman")
        self.assertIn("matchzy_knife_enabled_default 0", calls)
        self.assertIn("matchzy_minimum_ready_required 4", calls)
        for mode in ("scrim", "wingman"):
            text = (self.modes / mode / "config_override.cfg").read_text(encoding="utf-8")
            self.assertIn("matchzy_knife_enabled_default 0", text)
            self.assertIn("matchzy_playout_enabled_default 0", text)
            self.assertIn("matchzy_enable_damage_report 0", text)
            self.assertIn("matchzy_minimum_ready_required 4", text)

    def test_scrim_settings_other_mode_or_inactive_service(self):
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=AssertionError("rcon must not be called")
        ):
            result = helper.settings_scrim_set(
                {"knife_round": False, "playout": False, "damage_report": False, "ready_required": 8}
            )
        self.assertFalse(result["applied_live"])
        self.assertFalse(result["pending_next_match"])
        self.assertEqual(result["current_mode"], "casual")
        self._set_mode("scrim")
        with patch.object(helper, "_service_is_active", return_value=False), patch.object(
            helper, "rcon_exec", side_effect=AssertionError("rcon must not be called")
        ):
            result = helper.settings_scrim_set(
                {"knife_round": True, "playout": True, "damage_report": True, "ready_required": 10}
            )
        self.assertFalse(result["applied_live"])
        self.assertFalse(result["service_active"])
        self.assertEqual(calls, [])

    def test_scrim_live_error_nonfatal(self):
        self._set_mode("scrim")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper,
            "rcon_exec",
            side_effect=self._rcon(calls, gamestate="none", fail_commands={"matchzy_minimum_ready_required 8"}),
        ):
            result = helper.settings_scrim_set(
                {"knife_round": True, "playout": True, "damage_report": True, "ready_required": 8}
            )
        self.assertFalse(result["applied_live"])
        self.assertTrue(result["service_active"])
        self.assertIn("rcon failed", result["live_error"])

    def test_bots_apply_live_without_restart(self):
        self._set_mode("casual")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls)
        ):
            result = helper.settings_bots_set({"mode": "casual", "bot_quota": 4, "bot_difficulty": 2})
        self.assertTrue(result["applied_live"])
        self.assertEqual(result["bots"], {"bot_quota": 4, "bot_difficulty": 2})
        self.assertEqual(calls, ["bot_quota 4", "bot_quota_mode normal", "bot_difficulty 2"])
        for path in (
            self.modes / "casual" / "server.cfg",
            self.modes / "common" / "gamemode_casual_server.cfg",
        ):
            text = path.read_text(encoding="utf-8")
            self.assertIn("bot_quota 4", text)
            self.assertIn("bot_quota_mode normal", text)
            self.assertIn("bot_difficulty 2", text)

    def test_bots_other_mode_or_inactive_service(self):
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=AssertionError("rcon must not be called")
        ):
            result = helper.settings_bots_set({"mode": "competitive", "bot_quota": 3, "bot_difficulty": 1})
        self.assertFalse(result["applied_live"])
        self.assertEqual(result["current_mode"], "casual")
        self.assertIn("bot_quota 3", (self.modes / "competitive" / "server.cfg").read_text(encoding="utf-8"))
        with patch.object(helper, "_service_is_active", return_value=False), patch.object(
            helper, "rcon_exec", side_effect=AssertionError("rcon must not be called")
        ):
            result = helper.settings_bots_set({"mode": "casual", "bot_quota": 1, "bot_difficulty": 1})
        self.assertFalse(result["applied_live"])
        self.assertFalse(result["service_active"])
        self.assertEqual(calls, [])

    def test_bots_rcon_error_nonfatal(self):
        self._set_mode("casual")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, fail_commands={"bot_difficulty 2"})
        ):
            result = helper.settings_bots_set({"mode": "casual", "bot_quota": 4, "bot_difficulty": 2})
        self.assertFalse(result["applied_live"])
        self.assertIn("rcon failed", result["live_error"])

    def test_scrim_loadmatch_applies_saved_settings_before_loading(self):
        self._set_mode("scrim")
        self.pending_file.write_text("{}", encoding="utf-8")
        calls = []
        config = {
            "matchid": 1000000009,
            "maplist": ["de_dust2"],
            "num_maps": 1,
            "team1": {"name": "A", "players": {"76561198000000001": "a"}},
            "team2": {"name": "B", "players": {"76561198000000002": "b"}},
        }
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, matchid=1000000009)
        ):
            result = helper.scrim_loadmatch({"filename": "MatchZy/cc-9.json", "config": config})
        self.assertTrue(result["loaded"])
        self.assertTrue(result["scrim_settings_applied"]["ok"])
        self.assertFalse(self.pending_file.exists())
        self.assertLess(calls.index("matchzy_minimum_ready_required 10"), calls.index("matchzy_loadmatch MatchZy/cc-9.json"))

    def test_scrim_status_does_not_apply_pending_while_match_active(self):
        self._set_mode("scrim")
        self.pending_file.write_text("{}", encoding="utf-8")
        calls = []
        with patch.object(helper, "_service_is_active", return_value=True), patch.object(
            helper, "rcon_exec", side_effect=self._rcon(calls, gamestate="live")
        ):
            status = helper.scrim_status({})
        self.assertIsNone(status["scrim_settings_applied"])
        self.assertTrue(self.pending_file.exists())
        self.assertEqual(calls, ["get5_status"])


if __name__ == "__main__":
    unittest.main()
