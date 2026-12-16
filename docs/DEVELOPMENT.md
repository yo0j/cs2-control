# Разработка

## Проверки без установки

```bash
# синтаксис скриптов
bash -n install.sh bin/cs2-control bin/cs2-mode bin/cs2-update
python3 -m py_compile bin/cs2-rcon host/helper.py

# Django check продукта панели (без запуска живого сервера)
cd panel
docker build -t cs2-control-web:local .
docker run --rm --user 1000:1000 --tmpfs /tmp --entrypoint python \
  -v "$PWD/app:/app" -w /app \
  -e DJANGO_SECRET_KEY=test -e DJANGO_DB_PATH=/tmp/test.sqlite3 \
  -e DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost,web,testserver \
  -e PANEL_SETUP_TOKEN=testtoken \
  cs2-control-web:local manage.py check

# план установки
./install.sh --dry-run --yes
```

## Идеи следующих версий

- Публикация образа панели в GHCR и установка без локальной сборки.
- Публичный HTTPS-режим: домен + Let's Encrypt (Caddy), 2FA обязательна.
- Автообновление панели/helper/плагинов с проверкой запуска и откатом.
- Мультисерверность (несколько CS2 на одной панели / удалённые агенты).
- Редактор конфигов и управление расписанием тренировок.
- CI: сборка образа, Django tests, smoke-тест install.sh в чистой VM.
