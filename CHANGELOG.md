# Changelog

## 0.1.0 — 2026-12-16

Первый упакованный релиз.

- `install.sh`: установщик для Ubuntu/Debian x86_64 (systemd, root):
  preflight, мастер, пользователи `cs2`/`cs2panel`, FHS-каталоги,
  SteamCMD + CS2 dedicated server, Metamod/CSSharp/MatchZy/NadeLauncher
  с фиксированными версиями и SHA256, режимы, helper, systemd-юниты,
  Docker-панель + Caddy, self-signed сертификат с SAN, ufw, запуск.
- Первый запуск панели через `/setup/` с одноразовым токеном установки.
- `cs2-control` CLI: `status`, `doctor`, `setup-url`, `mode`, `update`,
  `backup`, `backups`, `logs`, `panel-*`, `admin`, `uninstall`.
- Параметризация панели: имя сервера, IP/порты, пароль подключения,
  публичный IP, имя панели, версия — через env.
- `cs2-mode`, `cs2-update`, `cs2-rcon`, helper — читают пути из
  `/etc/cs2-control/*.env`; хардкод `/home/cs2`, `/home/zero`, IP и UID убран.
- Ванильные режимы отключают DLL MatchZy/NadeLauncher (как в живой версии).
- Настройки: карта, скрим (ножевой раунд, playout, ready, урон), боты
  (количество/сложность) с `bot_quota_mode normal`.
- Право `manage_settings` (по умолчанию только у роли «Администратор»).
- Helper без `RuntimeDirectory` — сокет переживает рестарт helper.
- Документация: README, INSTALL, NOTICE.

### Известные ограничения

- Публичный доступ с Let's Encrypt пока не автоматизирован (LAN + self-signed).
- Образ панели собирается локально (`docker compose build`), публикация в GHCR — позже.
- Автообновление плагинов из CLI не реализовано (обновление CS2 — `cs2-update`).
