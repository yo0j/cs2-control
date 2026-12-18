# Установка CS2 Control

## Требования

- Ubuntu 24.04 / 26.04 LTS или Debian 12/13, x86_64, systemd.
- root/sudo.
- Свободное место: ~75 ГБ минимум для CS2 (реально ~71 ГБ), рекомендуется 90+ ГБ
  (образы Docker, бэкапы, демки).
- RAM: 8+ ГБ рекомендуется, 4 ГБ минимум.
- Docker с плагином Compose v2 (`docker compose version`). Если Docker не
  установлен, установщик может поставить `docker.io` + compose plugin
  (`--install-docker` или интерактивное подтверждение / `--yes`).
- Свободные порты: `27015/tcp+udp`, `27020/udp`, `8080/tcp`, `8443/tcp`
  (порты панели можно изменить флагами `--http-port`, `--https-port`).
- Доступ в интернет: GitHub (плагины), Steam CDN (SteamCMD/CS2), Docker Hub
  (образы `python`, `caddy`), PyPI (pip при сборке образа), apt-репозитории.

## Быстрая установка

```bash
cd cs2-control
sudo ./install.sh
```

Мастер спросит:

- имя сервера (по умолчанию `CS2 Control`);
- SteamID64 администратора (необязательно; можно добавить позже);
- карту по умолчанию (`de_dust2`);
- режим по умолчанию (`practice`);
- LAN IP сервера/панели (определяется автоматически).

Пароли сервера и RCON генерируются случайно (если не переданы флагами),
сохраняются в `/etc/cs2-control/`. В конце установщик печатает:

- URL панели: `https://<IP>:8443`;
- ссылку первого запуска: `https://<IP>:8443/setup/?token=<TOKEN>`;
- пароль сервера для команды;
- путь к сертификату и расположение логов.

CS2 скачивается 30–90 минут в зависимости от канала. Лог установки:
`/var/log/cs2-control/install.log`, лог SteamCMD:
`/var/log/cs2-control/steamcmd-install.log`.

## Неинтерактивная установка

```bash
sudo ./install.sh --yes \
  --server-name "Team Practice" \
  --admin-steamid 76561198072184092 \
  --default-map de_mirage \
  --default-mode practice \
  --install-docker
```

Все параметры:

| Флаг | Переменная | По умолчанию |
|---|---|---|
| `--server-name` | `CS2_SERVER_NAME` | `CS2 Control` |
| `--server-password` | `CS2_SERVER_PASSWORD` | генерируется |
| `--rcon-password` | `CS2_RCON_PASSWORD` | генерируется |
| `--admin-steamid` | `CS2_ADMIN_STEAMID64` | пусто |
| `--default-map` | `CS2_DEFAULT_MAP` | `de_dust2` |
| `--default-mode` | `CS2_DEFAULT_MODE` | `practice` |
| `--bind-ip` | `CS2_SERVER_IP` | автоопределение |
| `--http-port` | `CS2_PANEL_HTTP_PORT` | `8080` |
| `--https-port` | `CS2_PANEL_HTTPS_PORT` | `8443` |
| `--maxplayers` | `CS2_MAXPLAYERS` | `30` |
| `--root` | `CS2_ROOT` | `/srv/cs2-control` |
| `--panel-dir` | `CS2_PANEL_DIR` | `/opt/cs2-control/panel` |

Флаги режимов установки:

- `--dry-run` — проверка и план без изменений.
- `--skip-cs2` — не скачивать SteamCMD/CS2 (для отладки панели).
- `--skip-plugins` — не скачивать плагины.
- `--skip-panel` — не ставить панель.
- `--keep-modes` — не перезаписывать `/srv/cs2-control/modes`.
- `--update-cs2` — переустановить/проверить CS2, даже если уже установлен.
- `--force-cert` — перегенерировать self-signed сертификат.
- `--no-ufw` — не трогать ufw.
- `--install-docker` — разрешить установку `docker.io` + compose plugin.
- `-y`, `--yes` — без вопросов.

Кэш плагинов: если задать `CS2_DOWNLOAD_CACHE=/path` и положить туда
`mmsource.tar.gz`, `matchzy.zip`, `NadeLauncher.dll` (с теми же SHA256),
установщик возьмёт их оттуда, не скачивая с GitHub.

## После установки

1. Откройте ссылку `/setup/?token=...`, задайте логин/пароль администратора.
   Токен установки находится в `/etc/cs2-control/panel.env`
   (`sudo cs2-control setup-url` покажет актуальную ссылку, если пользователей
   ещё нет).
2. Войдите в панель: `https://<IP>:8443`.
3. Проверьте: `sudo cs2-control doctor`.
4. Для игры из LAN: `connect <IP>:27015` и пароль сервера (виден в панели на
   дашборде в блоке «Подключение»).
5. Для игры из интернета пробросьте на роутере только:
   - `27015` TCP+UDP (игра/RCON);
   - `27020` UDP (SourceTV).
   **Порты панели 8080/8443 наружу не пробрасывать.**
6. Соревновательный портал доступен без входа на том же адресе:
   - `/stats/` — таблица сезона, последние матчи, топ игроков;
   - `/stats/teams/`, `/stats/players/`, `/stats/matches/`;
   - `/register/` — публичная регистрация команд (включается/выключается в
     «Настройки → Безопасность»).
   Первый заход в панель под администратором: создайте сезон
   («Соревнования → Сезоны») и одобряйте заявки команд в «Модерация команд».
   Синхронизация статистики MatchZy идёт автоматически (таймер
   `cs2-control-stats-sync.timer`, раз в 2 минуты); при первом запуске старые
   матчи из `matchzy.db` не импортируются (фиксируется baseline).
   В «Настройки → Безопасность» можно включить обязательную 2FA для
   администраторов/операторов (по умолчанию выключено).

## Установка сертификата (убрать предупреждение браузера)

Сертификат: `/opt/cs2-control/panel/cs2-control-ca.crt`
(он же `caddy/certs/server.crt`). Установите его как доверенный корневой
сертификат на устройствах:

- Windows: двойной клик → «Установить сертификат» → «Локальный компьютер» →
  «Доверенные корневые центры сертификации».
- macOS: Keychain Access → System → импортировать → «Always Trust».
- Linux (Chrome/Firefox): импорт в хранилище ОС или браузера.
- Android/iOS: установить профиль/сертификат CA.

Или просто примите предупреждение браузера (трафик всё равно шифруется).

## Управление и обслуживание

```bash
sudo cs2-control status
sudo cs2-control doctor
sudo cs2-control mode practice|scrim|wingman|competitive|casual|deathmatch
sudo cs2-control update
sudo cs2-control backup
sudo cs2-control backups
sudo cs2-control logs service|update|panel
sudo cs2-control admin reset <username>
```

- Планировщик обновлений CS2: воскресенье 05:00 (`cs2-update.timer`), скрипт
  пропускает обновление, если на сервере есть живые игроки, делает бэкапы
  конфигов/режимов, патчит `gameinfo.gi` и восстанавливает `server.cfg`.
- Синхронизация статистики MatchZy: `cs2-control-stats-sync.timer` (раз в 2
  минуты) вызывает `sync_matchzy_stats` в контейнере `web`; можно запустить
  вручную: `cd /opt/cs2-control/panel && docker compose exec web python manage.py sync_matchzy_stats`.
- Панель: `cd /opt/cs2-control/panel && docker compose ps|logs|restart`.
- Переопределения режимов: `/srv/cs2-control/modes/<режим>/` (server.cfg,
  config_override.cfg, mode.env) и `/srv/cs2-control/modes/common/`.
  Настройки из панели пишутся туда же; после ручной правки переключите режим
  или перезапустите `cs2`.
- Если обновление CS2 сломало плагины: проверьте `sudo cs2-control doctor`,
  логи `docker compose logs`/`journalctl -u cs2`, при необходимости обновите
  CSSharp/MatchZy/NadeLauncher вручную (версии закреплены в `install.sh`).

## Повторный запуск / обновление установки

`sudo ./install.sh` можно запускать повторно: существующие
`/etc/cs2-control/*.env` значения (пароли, токен, ключ Django) сохраняются,
пользователи и БД панели не трогаются, CS2 не перекачивается (если файлы уже
есть). Флаг `--keep-modes` сохраняет ваши изменения в `/srv/cs2-control/modes`.
Для обновления только панели после изменения кода:
`sudo cs2-control panel-update`.

## Удаление

```bash
sudo cs2-control uninstall          # удалит сервисы/панель/конфиги, данные CS2 оставит
sudo cs2-control uninstall --purge  # + удалит /srv/cs2-control (CS2, демки, БД)
```

## Troubleshooting

- **Порты заняты.** Установщик предупредит. Остановите конфликтующий сервис или
  укажите другие порты (`--http-port`, `--https-port`).
- **Мало места.** Нужно ~75 ГБ минимум (лучше 90+). Освободите диск или
  смонтируйте отдельный том в `/srv/cs2-control` (симлинк/монтирование до
  установки).
- **Docker не установлен.** `--install-docker` или установите Docker Engine с
  Compose v2 вручную.
- **Панель не отвечает.** `cd /opt/cs2-control/panel && docker compose logs`;
  `sudo systemctl status cs2-control-helper`; `sudo cs2-control doctor`.
- **CS2 не поднялся.** `sudo cs2-control logs service`, `journalctl -u cs2 -n 100`;
  проверьте, что порты свободны и `$CS2_HOME/.steam/sdk64/steamclient.so`
  существует (`steamclient.so` ставит установщик).
- **Забыли пароль администратора.** `sudo cs2-control admin reset <username>`
  или `sudo cs2-control admin create`.
- **Не приходит код 2FA / потеряли приложение.** Администратор может сбросить
  2FA в разделе «Пользователи» → «Сбросить 2FA»; если админ один —
  `sudo cs2-control admin reset <username>`.
- **Боты не видны сразу.** CS2 подключает ботов после входа первого игрока
  (`bot_join_after_player 1`) — это стандартное поведение.
- **Смена карты/правил скрима/ботов в активном режиме применяется без
  перезапуска сервера:** карта — через RCON `changelevel` (текущий раунд/матч
  прерывается), правила скрима — через настройки MatchZy (во время матча — к
  следующему матчу), боты — через RCON `bot_quota`/`bot_difficulty`. Полный
  перезапуск `cs2` (~15–40 с) выполняется только при смене режима сервера.
