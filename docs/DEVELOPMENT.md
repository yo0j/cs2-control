# Разработка

## Проверки без установки

```bash
# синтаксис скриптов
bash -n install.sh bin/cs2-control bin/cs2-mode bin/cs2-update
python3 -m py_compile bin/cs2-rcon host/helper.py

# unit-тесты helper (горячее применение настроек без перезапуска cs2)
python3 -m unittest discover -s tests -v

# Django check, миграции и тесты продукта панели (без запуска живого сервера)
cd panel
docker build -t cs2-control-web:local .
docker run --rm --user 1000:1000 --tmpfs /tmp --entrypoint python \
  -v "$PWD/app:/app" -w /app \
  -e DJANGO_SECRET_KEY=test -e DJANGO_DB_PATH=/tmp/test.sqlite3 \
  -e DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,web,testserver \
  -e PANEL_SETUP_TOKEN=testtoken \
  cs2-control-web:local sh -c "python manage.py check && python manage.py makemigrations --check --dry-run && python manage.py test"

# план установки
./install.sh --dry-run --yes
```

## Тесты соревновательного раздела

`panel/app/competition/tests.py` покрывает:

- импорт MatchZy и baseline (старые матчи не импортируются), идемпотентность,
  привязку матчей из панели по резервному `matchid`, сохранение ручных правок;
- публичную регистрацию, валидацию составов (5–7, один капитан, уникальность
  SteamID), секретный кабинет, модерацию, rate-limit и honeypot;
- публичные страницы без входа и отсутствие SteamID64 в HTML;
- таблицу сезона (1/0, тайбрейки, исключение ничьих/незавершённых/вне зачёта);
- 2FA-энфорсмент, переключатели безопасности, rate-limit входа;
- запуск скримов командами и миксом (мок helper'а), редактирование матча.

## Helper

`host/helper.py` дополнительно умеет:

- горячее применение настроек (`settings.map.set`, `settings.scrim.set`,
  `settings.bots.set`): карта — `changelevel`, скрим — команды MatchZy
  (`matchzy_knife_enabled_default`, `matchzy_playout_enabled_default`,
  `matchzy_enable_damage_report`, `matchzy_minimum_ready_required`), боты —
  `bot_quota`/`bot_quota_mode`/`bot_difficulty`; `cs2-mode` при сохранении
  настроек не вызывается. Для скрима во время активного матча настройки
  откладываются (`scrim.pending.json`) и применяются в `scrim_status` при
  `gamestate=none` или в `scrim_loadmatch` перед загрузкой матча;
- `stats.matchzy_snapshot` — безопасный снапшот `matchzy.db` через SQLite
  backup API (base64 в ответе, без прямого доступа веб-контейнера к файлу БД);
- `players.online` — список подключённых людей из журнала `cs2` (SteamID3 →
  SteamID64) для микса;
- `scrim.status` — `get5_status` через RCON (+ применение отложенных настроек
  скрима при простое);
- `scrim.loadmatch` — запись `csgo/MatchZy/cc-<id>.json` (валидация имени и
  JSON, chown `cs2`), применение настроек скрима и загрузка через
  `matchzy_loadmatch` с проверкой `get5_status`.

## Идеи следующих версий

- Публикация образа панели в GHCR и установка без локальной сборки.
- Публичный HTTPS-режим: домен + Let's Encrypt (Caddy), проброс 80/443 или
  Cloudflare Tunnel; отдельный публичный контур для `/stats` и `/register`.
- Автообновление панели/helper/плагинов с проверкой запуска и откатом.
- Мультисерверность (несколько CS2 на одной панели / удалённые агенты).
- Редактор конфигов и управление расписанием тренировок.
- CI: сборка образа, smoke-тест install.sh в чистой VM.
