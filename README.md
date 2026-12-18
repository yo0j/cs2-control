# CS2 Control

**Коробочное решение «CS2 dedicated server + веб-панель» для команды.**
Одна команда на чистой Ubuntu/Debian — и получаете готовый сервер с режимами
тренировки, скримов, Competitive, Casual и Deathmatch, каталогом раскаток,
демками, RCON, бэкапами и управлением пользователями.

Версия: `0.3.0` (см. `VERSION`, `CHANGELOG.md`).

> English: CS2 Control is an opinionated all-in-one installer and web panel for
> a private team CS2 server (Ubuntu/Debian x86_64, systemd, Docker for panel).
> Features: practice/scrim/wingman (2x2)/competitive/casual/deathmatch modes, MatchZy +
> NadeLauncher grenade lineups, RCON allowlist, demos, backups, logs, RBAC,
> optional TOTP 2FA, first-run setup token, public competitive portal with team
> registration, seasons, MatchZy stats, and scrim launching. See `INSTALL.md`
> and `--help`.

---

## Быстрый старт

Требования: Ubuntu 24.04/26.04 (или Debian 12/13) x86_64, systemd, root/sudo,
~90 ГБ свободного диска для CS2 (~71 ГБ) + запас, 8+ ГБ RAM (минимум 4 ГБ),
Docker с Compose v2 (установщик может поставить `docker.io` + compose plugin
с флагом `--install-docker`).

```bash
sudo ./install.sh
```

Неинтерактивно:

```bash
sudo ./install.sh --yes --server-name "My Team" --admin-steamid 76561198072184092
```

Проверка без изменений:

```bash
./install.sh --dry-run --yes
```

Установщик:

1. проверяет ОС, архитектуру, systemd, диск, RAM, порты и Docker;
2. создаёт системных пользователей `cs2` и `cs2panel`, каталоги в
   `/srv/cs2-control`, `/etc/cs2-control`, `/var/log/cs2-control`;
3. ставит SteamCMD и CS2 dedicated server (`app_update 730`);
4. ставит Metamod 2.0.0-git1494, MatchZy 0.9.3 (with CSSharp) и
   NadeLauncher 1.0.3 — с проверкой SHA256;
5. рендерит 6 режимов (`practice`, `scrim`, `wingman`, `competitive`, `casual`,
   `deathmatch`) с вашими именем/паролями/картой;
6. ставит `cs2-mode`, `cs2-update`, `cs2-rcon`, `cs2-control`, host-helper и
   systemd-юниты (`cs2.service`, `cs2-control-helper.service`,
   `cs2-update.timer`);
7. собирает и запускает панель в Docker (web + Caddy) на LAN IP, выпускает
   self-signed сертификат, настраивает ufw;
8. запускает сервер в выбранном режиме и печатает ссылку первого запуска
   `/setup/?token=...` и пароль сервера.

После установки откройте напечатанный URL, создайте администратора (логин,
пароль) — и панель готова. При повторном запуске установщика существующие
секреты, пользователи, раскатки и БД сохраняются.

## Возможности

- **6 режимов:** тренировка (MatchZy practice + NadeLauncher), скрим 5v5
  (MatchZy match mode), **2×2 Wingman** (MatchZy match mode, `game_mode 2`),
  ванильные Competitive / Casual / Deathmatch. Переключение — из панели или
  `sudo cs2-control mode <mode>` (алиасы `2v2`/`2x2` для wingman).
- **Панель:** дашборд (A2S, CPU/RAM/диск, плагины), live-список игроков,
  кик/бан/объявления, RCON-консоль с allowlist, каталог раскаток NadeLauncher
  и MatchZy, демки, бэкапы, логи, журнал действий.
- **Настройки (`/settings/`):** карта для текущего режима, правила скрима
  (ножевой раунд, playout, минимум ready, показ урона), боты в ванильных
  режимах (количество 0–30, сложность 0–3). Настройки активного режима
  применяются на лету, без перезапуска сервера (карта — через `changelevel`,
  скрим — командами MatchZy, боты — через RCON); полный перезапуск `cs2`
  выполняется только при смене режима.
- **Соревнования и статистика (0.2.0):**
  - **Публичный портал** (`/stats/`, `/stats/teams/`, `/stats/players/`,
    `/stats/matches/`) — без входа; таблица сезона, команды, профили игроков
    с рейтингом/ADR/K/D/HS%/графиком, карточки матчей со статистикой по картам.
    SteamID64 на публичных страницах скрыт.
  - **Регистрация команд** (`/register/`) — публичная форма 5–7 игроков
    (SteamID64, ник, роль капитан/игрок), ровно один капитан, секретный
    кабинет `/register/team/<token>/` для статуса и правок до одобрения.
  - **Модерация** (`/manage/teams/`) — одобрение/отклонение с причиной,
    создание и правка составов, архив/восстановление, проверка конфликтов
    SteamID. **Сезоны** (`/manage/seasons/`) — активный/закрытые, таблица
    по сезону, очки 1/0, овертайм, тайбрейк по раундам/личным встречам.
  - **Импорт MatchZy:** helper делает снапшот `matchzy.db`; импортируются
    завершённые матчи после baseline (старые не бэкфиллятся). Ручные матчи —
    «Вне зачёта», админ может привязать команды/сезон и поправить счёт/победителя.
  - **Запуск скрима** (`/manage/scrim/`) — матч зарегистрированных команд
    (выбор 5 стартующих из 5–7), микс 5×5 (игроки онлайн/вручную,
    авто-баланс по рейтингу + ручная правка/перемешивание) и **микс 2×2
    (Wingman)** — 4 игрока, авто-баланс 2 на 2 и ручная правка; для 2×2
    сервер переключается в отдельный режим `wingman`; конфиг загружается в
    MatchZy через `matchzy_loadmatch`.
- **Пользователи и права:** роли Администратор / Оператор / Наблюдатель /
  Настраиваемый + точечные права (`view_stats`, `start_scrim`,
  `manage_competition` и др.); временные пароли с обязательной сменой;
  блокировка после 5 неудачных входов + rate-limit по IP; 2FA (TOTP) —
  включается в профиле, а в «Настройках → Безопасность» есть переключатель
  обязательной 2FA для администраторов/операторов и открытой регистрации.
- **Безопасность по умолчанию:** панель только в LAN (ufw + bind на LAN IP),
  self-signed сертификат с SAN, `/django-admin/` удалён, RCON-пароль только на
  хосте (helper), веб-контейнер без root/docker.sock/read-only rootfs, helper с
  allowlist действий и RCON; на публичных страницах нет SteamID64.
- **Обслуживание:** `cs2-update` (SteamCMD, бэкапы, проверка игроков),
  еженедельный таймер, бэкапы конфигов/режимов/БД, `doctor`.
- **CLI:** `cs2-control status|doctor|mode|update|backup|backups|logs|panel-*|admin|uninstall`.

## Архитектура

```text
Браузер в LAN
  │ https://<LAN_IP>:8443  (http :8080 → редирект)
Caddy (Docker) ── reverse_proxy ── Django + Gunicorn (Docker, uid cs2panel,
                                     read-only rootfs, SQLite в /srv/.../panel-data)
                                         │ unix-socket /run/cs2-control/helper.sock
                                    host-helper (systemd, root, allowlist)
                                         ├─ systemctl status/restart cs2
                                         ├─ cs2-mode (6 режимов)
                                         ├─ RCON (allowlist; пароль на хосте)
                                         ├─ метрики хоста / journalctl
                                         └─ настройки (карта, скрим, боты)
CS2 dedicated server (systemd, пользователь cs2, /srv/cs2-control/cs2-dedicated)
```

Каталоги по умолчанию:

| Что | Путь |
|---|---|
| Данные CS2 | `/srv/cs2-control` (`cs2-dedicated`, `steamcmd`, `home`, `modes`, `backups`, `panel-data`) |
| Конфиги | `/etc/cs2-control` (`config.env`, `panel.env`, `rcon.env`, `helper.env`, `mode.env`, `current_mode`) |
| Панель (compose, Caddy, сертификат) | `/opt/cs2-control/panel` |
| Логи | `/var/log/cs2-control` (`install.log`, `update.log`) |
| CLI | `/usr/local/bin/cs2-control`, `cs2-mode`, `cs2-update`, `cs2-rcon` |
| Helper | `/usr/local/lib/cs2-control/helper.py`, systemd `cs2-control-helper` |

## CLI

```bash
sudo cs2-control status
sudo cs2-control doctor
sudo cs2-control setup-url
sudo cs2-control mode status
sudo cs2-control mode scrim
sudo cs2-control mode wingman
sudo cs2-control update
sudo cs2-control backup
sudo cs2-control backups
sudo cs2-control logs service|update|panel
sudo cs2-control panel-up|panel-down|panel-restart|panel-update|panel-logs
sudo cs2-control admin create
sudo cs2-control admin reset <username>
sudo cs2-control uninstall [--purge] [-y]
```

## Сертификат и HTTPS

Установщик создаёт self-signed сертификат с SAN `IP:<LAN_IP>`, `IP:127.0.0.1`,
`DNS:<hostname>`, `DNS:localhost` и кладёт его копию в
`/opt/cs2-control/panel/cs2-control-ca.crt`. Чтобы браузер не показывал
предупреждение, установите этот файл как доверенный корневой сертификат на
устройствах (или нажмите «Дополнительно → Перейти»).

## Безопасность

- Панель слушает только LAN IP; порты панели **не пробрасывать** на роутере.
- Наружу для игры нужны только `27015/tcp+udp` и `27020/udp`.
- RCON-пароль хранится в `/etc/cs2-control/rcon.env` (0600 root) и не попадает
  в веб-контейнер; RCON-команды проходят allowlist helper.
- Пароль сервера и токен установки находятся в `/etc/cs2-control/panel.env`
  (0600 root) и передаются веб-контейнеру через env.
- Веб-контейнер работает от `cs2panel`, rootfs read-only, без `docker.sock`.
- Helper слушает unix-сокет `root:cs2panel 0660`; группа `cs2` (игровой процесс)
  доступа к сокету не имеет.
- Права соревновательного раздела: `view_stats` (Администратор/Оператор/
  Наблюдатель), `start_scrim` (Администратор/Оператор), `manage_competition`
  (Администратор) — можно выдавать точечно в «Пользователи → Изменить».
- Синхронизация статистики: `cs2-control-stats-sync.timer` каждые 2 минуты
  запускает `manage.py sync_matchzy_stats` в контейнере `web` (снапшот
  `matchzy.db` через helper); дополнительно страницы статистики обновляют
  данные не чаще раза в минуту.

## Документация

- [`docs/REGISTRATION.md`](docs/REGISTRATION.md) — инструкция для капитанов и
  игроков: регистрация команды, кабинет, участие в скримах, частые ошибки.
- [`docs/SERVER_COMMANDS.md`](docs/SERVER_COMMANDS.md) — команды CS2-сервера:
  чат-команды MatchZy/NadeLauncher, RCON, CLI `cs2-control`/`cs2-mode`,
  systemd, Docker и типовые проблемы.
- [`docs/ADMIN_GUIDE.md`](docs/ADMIN_GUIDE.md) — полное руководство
  администратора: роли и права, настройки, безопасность, модерация команд,
  сезоны, матчи и статистика, запуск скримов, бэкапы и обслуживание.
- [`INSTALL.md`](INSTALL.md) — подробная установка, параметры, обновление, удаление.
- [`CHANGELOG.md`](CHANGELOG.md) — изменения версий.
- [`NOTICE.md`](NOTICE.md) — сторонние компоненты и лицензии.
- [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) — заметки по разработке и тестам.

## Разработка

```bash
# Проверка Python/Django
cd panel
docker build -t cs2-control-web:local .
# (для проверки без установки можно переиспользовать любой Django-образ)
```

Структура репозитория:

```text
cs2-control/
├── install.sh                 # установщик
├── VERSION
├── bin/                       # cs2-control, cs2-mode, cs2-update, cs2-rcon
├── host/helper.py             # root helper (env-driven)
├── host/systemd/*.in|service|timer
├── modes/                     # шаблоны режимов с __PLACEHOLDER__
├── panel/                     # Dockerfile, compose, Caddyfile.template, Django app
├── docs/                      # REGISTRATION.md, SERVER_COMMANDS.md, ADMIN_GUIDE.md, DEVELOPMENT.md
├── README.md, INSTALL.md, CHANGELOG.md, LICENSE, NOTICE.md
```

## Ограничения 0.3.0

- Публичный доступ с Let's Encrypt не автоматизирован: портал `/stats/` и
  регистрация `/register/` работают без входа, но панель пока слушает LAN IP
  с self-signed сертификатом. Для публикации из интернета позже понадобится
  домен/проброс 80/443 (или Cloudflare Tunnel).
- Образ панели собирается локально; публикация в GHCR и обновление панели
  одной командой — следующий шаг.
- Автообновление плагинов не реализовано; после обновления CS2 проверяйте
  совместимость CSSharp/MatchZy/NadeLauncher (см. `cs2-control doctor`).
- Каталог раскаток в панели только для чтения; создание/правка — в игре.
- Единственный сервер на установку (мультисерверность не заложена).
