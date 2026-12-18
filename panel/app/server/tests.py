from __future__ import annotations

from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.roles import permissions_for_role, set_user_permissions
from server.models import AuditLog

User = get_user_model()


@override_settings(COMPETITION_AUTO_SYNC=False)
class SettingsHotApplyViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username="admin", password="StrongPass!234", role="admin")
        set_user_permissions(self.admin, permissions_for_role("admin"))
        self.client.force_login(self.admin)

    def _map_result(self, **overrides):
        result = {
            "mode": "casual",
            "map": "de_mirage",
            "service_active": True,
            "applied_live": True,
            "live_error": "",
            "output": "",
            "status": {"service": "active", "mode": "casual"},
        }
        result.update(overrides)
        return result

    def _scrim_result(self, **overrides):
        result = {
            "settings": {
                "knife_round": True,
                "playout": True,
                "ready_required": 10,
                "damage_report": True,
            },
            "current_mode": "scrim",
            "service_active": True,
            "applied_live": True,
            "pending_next_match": False,
            "live_error": "",
            "output": "",
            "status": {"service": "active", "mode": "scrim"},
        }
        result.update(overrides)
        return result

    def _bots_result(self, **overrides):
        result = {
            "mode": "casual",
            "bots": {"bot_quota": 2, "bot_difficulty": 1},
            "current_mode": "casual",
            "service_active": True,
            "applied_live": True,
            "live_error": "",
            "output": "",
            "status": {"service": "active", "mode": "casual"},
        }
        result.update(overrides)
        return result

    def test_settings_page_has_no_restart_confirm_copy(self):
        status = {"mode": "casual", "server": {"map": "de_dust2"}}
        overview = {
            "maps": ["de_dust2", "de_mirage"],
            "current_mode": "casual",
            "mode_maps": {"casual": "de_dust2", "scrim": "de_dust2"},
            "scrim": {"knife_round": True, "playout": True, "ready_required": 10, "damage_report": True},
            "bots": {mode: {"bot_quota": 0, "bot_difficulty": 1} for mode in ("casual", "competitive", "deathmatch")},
        }
        with patch("server.views.services.collect_status", return_value=status), patch(
            "server.views.services.settings_overview", return_value=overview
        ):
            response = self.client.get(reverse("settings_view"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Сохранить и перезапустить")
        self.assertNotContains(response, "Скрим перезапущен")
        self.assertContains(response, "без перезапуска сервера")

    def test_map_live_applied_message_and_audit(self):
        with patch("server.views.services.set_map", return_value=self._map_result()):
            response = self.client.post(reverse("settings_map"), {"map": "de_mirage"}, follow=True)
        self.assertContains(response, "Карта изменена на de_mirage (режим «Обычный») без перезапуска сервера.")
        entry = AuditLog.objects.filter(action="settings.map").latest("id")
        self.assertIn("applied_live=True", entry.detail)
        self.assertIn("service_active=True", entry.detail)

    def test_map_saved_when_service_inactive(self):
        result = self._map_result(service_active=False, applied_live=False)
        with patch("server.views.services.set_map", return_value=result):
            response = self.client.post(reverse("settings_map"), {"map": "de_mirage"}, follow=True)
        self.assertContains(response, "Сервер сейчас остановлен")
        self.assertContains(response, "Карта de_mirage сохранена")
        self.assertNotContains(response, "Режим перезапущен")

    def test_map_live_error_warning(self):
        result = self._map_result(applied_live=False, live_error="RCON connection failed")
        with patch("server.views.services.set_map", return_value=result):
            response = self.client.post(reverse("settings_map"), {"map": "de_mirage"}, follow=True)
        self.assertContains(response, "применить сразу не удалось")
        self.assertContains(response, "RCON connection failed")
        entry = AuditLog.objects.filter(action="settings.map").latest("id")
        self.assertIn("live_error=RCON connection failed", entry.detail)

    def test_scrim_live_applied(self):
        with patch("server.views.services.set_scrim_settings", return_value=self._scrim_result()):
            response = self.client.post(
                reverse("settings_scrim"),
                {"knife_round": "on", "playout": "on", "damage_report": "on", "ready_required": "10"},
                follow=True,
            )
        self.assertContains(response, "применены без перезапуска сервера")
        entry = AuditLog.objects.filter(action="settings.scrim").latest("id")
        self.assertIn("applied_live=True", entry.detail)
        self.assertIn("current_mode=scrim", entry.detail)

    def test_scrim_pending_next_match(self):
        result = self._scrim_result(applied_live=False, pending_next_match=True)
        with patch("server.views.services.set_scrim_settings", return_value=result):
            response = self.client.post(
                reverse("settings_scrim"),
                {"knife_round": "on", "playout": "on", "damage_report": "on", "ready_required": "10"},
                follow=True,
            )
        self.assertContains(response, "применятся к следующему матчу без перезапуска сервера")
        self.assertNotContains(response, "Скрим перезапущен")

    def test_scrim_inactive_mode_and_live_error(self):
        result = self._scrim_result(current_mode="practice", applied_live=False, pending_next_match=False)
        with patch("server.views.services.set_scrim_settings", return_value=result):
            response = self.client.post(
                reverse("settings_scrim"),
                {"knife_round": "on", "playout": "on", "damage_report": "on", "ready_required": "10"},
                follow=True,
            )
        self.assertContains(response, "при следующем запуске скрима")
        error_result = self._scrim_result(applied_live=False, pending_next_match=False, live_error="boom")
        with patch("server.views.services.set_scrim_settings", return_value=error_result):
            response = self.client.post(
                reverse("settings_scrim"),
                {"knife_round": "on", "playout": "on", "damage_report": "on", "ready_required": "10"},
                follow=True,
            )
        self.assertContains(response, "применить сразу не удалось")
        self.assertContains(response, "boom")

    def test_wingman_mode_is_available_and_switchable(self):
        from server import services

        keys = [mode["key"] for mode in services.MODES]
        self.assertIn("wingman", keys)
        self.assertNotIn("wingman", services.VANILLA_MODE_KEYS)
        self.assertEqual(services.MODES[keys.index("wingman")]["label"], "2×2 Wingman")
        with patch("server.views.services.switch_mode", return_value={"mode": "wingman", "output": ""}) as mocked:
            response = self.client.post(reverse("switch_mode"), {"mode": "wingman"})
        self.assertEqual(response.status_code, 302)
        mocked.assert_called_once_with("wingman")

    def test_bots_live_applied_and_inactive(self):
        with patch("server.views.services.set_bot_settings", return_value=self._bots_result()):
            response = self.client.post(
                reverse("settings_bots"), {"mode": "casual", "bot_quota": "2", "bot_difficulty": "1"}, follow=True
            )
        self.assertContains(response, "применены без перезапуска сервера")
        entry = AuditLog.objects.filter(action="settings.bots").latest("id")
        self.assertIn("applied_live=True", entry.detail)
        inactive = self._bots_result(current_mode="practice", applied_live=False, service_active=False)
        with patch("server.views.services.set_bot_settings", return_value=inactive):
            response = self.client.post(
                reverse("settings_bots"), {"mode": "casual", "bot_quota": "2", "bot_difficulty": "1"}, follow=True
            )
        self.assertContains(response, "при следующем переключении в этот режим")
        error = self._bots_result(applied_live=False, live_error="rcon down")
        with patch("server.views.services.set_bot_settings", return_value=error):
            response = self.client.post(
                reverse("settings_bots"), {"mode": "casual", "bot_quota": "2", "bot_difficulty": "1"}, follow=True
            )
        self.assertContains(response, "применить сразу не удалось")
        self.assertContains(response, "rcon down")
