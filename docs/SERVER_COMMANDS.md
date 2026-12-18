# Команды CS2-сервера и панели управления

Справочник по чат-командам игроков, RCON, CLI и обслуживанию сервера
CS2 Control. Адрес сервера, пароль входа и пароль RCON задаются при установке
и/или меняются администратором.

> В примерах ниже используются плейсхолдеры `<IP>`, `<LAN_IP>`,
> `<пароль>`. Не публикуйте реальные пароли и RCON-данные в открытых чатах и
> репозиториях.

---

## 1. Подключение к игровому серверу

В консоли CS2 (клавиша `~`):

```text
password <пароль сервера>
connect <IP>:27015
```

- Из локальной сети используется LAN-адрес сервера (по умолчанию
  `<LAN_IP>:27015`).
- Снаружи — публичный IP/домен и проброшенный порт `27015` TCP+UDP.
- SourceTV (если включён): `27020` UDP.
- Если Steam пишет `Badpassword`, сначала выполните `password <пароль>`, затем
  `connect <IP>:27015`.
- Пароль сервера и адрес подключения администратор видит в панели на дашборде
  в блоке «Подключение».

---

## 2. Чат-команды MatchZy (обычные игроки)

Префикс команд — точка `.` (в чате CS2). Команды пишутся строчными буквами.

### Подготовка к матчу

| Команда | Что делает |
|---|---|
| `.ready` (`.r`) | Отметить готовность к матчу |
| `.unready` (`.notready`, `.ur`) | Снять готовность |
| `.stay` | После ножевого раунда: остаться на текущей стороне (решает победитель ножа) |
| `.switch` (`.swap`) | После ножевого раунда: поменяться сторонами |
| `.coach ct` / `.coach t` | Встать тренером указанной команды |
| `.uncoach` | Покинуть слот тренера |
| `.pause` (`.p`) | Поставить паузу (в зависимости от настроек — техническую или обычную) |
| `.tech` | Техническая пауза |
| `.tac` | Тактический таймаут |
| `.unpause` (`.up`) | Снять паузу (для обычной паузы — по готовности команд) |
| `.help` | Показать доступные команды MatchZy в чате |

### Во время официального матча

- Не используйте `.exitprac`, `.prac`, `.restart`, `.endmatch` и подобные
  административные команды — матч запускает и завершает администратор панели.
- Не включайте NadeLauncher (`!nadelauncher on`) в матче: плагин меняет
  настройки сервера под тренировку.
- Если игрок вылетел/завис — сообщите администратору: он может поставить
  паузу, вернуть раунд или перезапустить матч.

---

## 3. Тренировка (MatchZy practice)

В режиме `practice` сервер запускается сразу в бесконечном варме. Команды
работают в чате с точкой `.`:

### Позиции и спавны

| Команда | Что делает |
|---|---|
| `.prac` / `.tactics` | Включить режим тренировки |
| `.exitprac` / `.match` | Выйти из тренировки в матч-режим |
| `.spawn <n>` | Телепорт на указанный спавн |
| `.ctspawn <n>` / `.tspawn <n>` | Спавн CT / T |
| `.bestspawn` / `.worstspawn` | Ближайший / дальний спавн |
| `.bestctspawn` / `.besttspawn` | Лучший спавн для CT / T |
| `.worstctspawn` / `.worsttspawn` | Худший спавн для CT / T |
| `.showspawns` / `.hidespawns` | Показать / скрыть маркеры спавнов |
| `.ct` / `.t` / `.spec` | Перейти в команду CT / T / наблюдатели |
| `.fas` / `.watchme` | Оставить игрока одного (остальных в спектаторы) |

### Тренировочные возможности

| Команда | Что делает |
|---|---|
| `.bot` / `.cbot` / `.crouchbot` | Заспавнить бота / присевшего бота |
| `.boost` / `.crouchboost` | Буст на боте |
| `.nobots` | Убрать ботов |
| `.god` | Бессмертие |
| `.noflash` / `.noblind` | Не слепнуть от флешек |
| `.impacts` | Показывать попадания |
| `.traj` / `.pip` | Показать траекторию гранаты |
| `.solid` | Столкновения с тиммейтами |
| `.clear` | Убрать дым, огонь и активные гранаты |
| `.break` | Разбить стёкла/двери |
| `.fastforward` / `.ff` | Промотать время вперёд |
| `.dryrun` / `.dry` | Сухой прогон раскидки |
| `.timer` / `.timer2` | Таймер |

### Раскидки MatchZy

| Команда | Что делает |
|---|---|
| `.savenade <имя> <описание>` (`.sn`) | Сохранить раскидку (позиция + бросок) |
| `.loadnade <имя>` (`.ln`) | Загрузить раскидку |
| `.listnades [фильтр]` (`.lin`) | Список сохранённых раскидок |
| `.deletenade <имя>` / `.delnade` (`.dn`) | Удалить раскидку |
| `.importnade <код>` (`.in`) | Импортировать раскидку по коду |
| `.rethrow` (`.rt`, `.throw`) | Повторить последний бросок |
| `.last` | Вернуться на позицию последнего броска |
| `.back <n>` | Вернуться к N-й гранате из истории |
| `.delay <сек>` | Задержка перед повтором броска |
| `.throwindex <n>` / `.throwidx <n>` | Бросить гранату из истории по индексу |
| `.rethrowsmoke` / `.rethrowflash` / `.rethrowmolotov` / `.rethrownade` / `.rethrowdecoy` | Повторить конкретный тип гранаты |
| `.lastindex` | Показать номер последнего броска |

---

## 4. NadeLauncher (тренировка раскидок)

Плагин NadeLauncher работает в `practice`, `scrim` и `wingman`, но **перед
официальным матчем его лучше выключить**. Команды работают с `!` (или `.`):

| Команда | Кто может | Что делает |
|---|---|---|
| `!nadelauncher on` / `off` | Владелец (админ) | Включить / выключить плагин |
| `!save [имя]` (`!s`) | Владелец | Сохранить текущую позицию; после команды бросьте гранату |
| `!savelast [имя]` (`!sl`) | Владелец | Сохранить последний бросок |
| `!desc <текст>` | Владелец | Добавить описание последней раскидке |
| `!show` / `!hide` | Владелец | Показать / скрыть маркеры раскидок |
| `!map <карта>` / `!maps` | Владелец | Сменить карту / открыть меню карт |
| `!kick <ник>` | Владелец | Кикнуть игрока |
| `!goto <id>` | Все | Телепорт к раскидке по ID |
| `!pos` | Все | Показать текущую позицию и углы |
| `!back` | Все | Вернуться к месту последнего броска |
| `!rethrow` (`!r`) | Все | Повторить последний бросок |
| `!filter <тип>` (`!f`) | Все | Фильтр меню: `smoke`, `flash`, `molotov`, `he`, `all` |
| `!markers` | Все | Обновить маркеры на карте |
| `!clear` (`!c`) | Все | Убрать дым, молотовы и декои |
| `!noflash` | Все | Вкл/выкл иммунитет к флешкам |
| `!ff [сек]` | Все | Промотать время (1–120 сек, по умолчанию 6) |

В игре: наведите прицел на маркер и нажмите `E` — телепорт к раскидке;
повторное `E` — ghost replay (повтор движения/прицела/броска). Зажмите `E` на
маркере — меню редактирования/удаления.

---

## 5. Административные команды MatchZy в чате

Доступны только игрокам с правами администратора MatchZy (задаются в
`cfg/MatchZy/admins.json`; для управления сервером обычно используется панель).

| Команда | Что делает |
|---|---|
| `.start` / `.force` / `.forcestart` | Принудительно начать матч |
| `.restart` / `.rr` | Перезапустить матч |
| `.endmatch` / `.forceend [team1\|team2]` | Завершить матч (можно указать победителя) |
| `.forcepause` (`fp`) / `.forceunpause` (`.fup`) | Пауза / снятие паузы администратором |
| `.roundknife` / `.rk` | Вкл/выкл ножевой раунд |
| `.playout` | Вкл/выкл доигрывание всех раундов |
| `.readyrequired <n>` | Минимум готовых игроков для старта |
| `.addreadytime <сек>` | Добавить время на готовность |
| `.settings` | Показать настройки текущего матча |
| `.map <карта>` | Сменить карту |
| `.reloadmap` | Перезагрузить карту |
| `.skipveto` (`sv`) | Пропустить veto |
| `.ban <карта>` / `.pick <карта>` | Бан / пик карты в veto |
| `.team1 <имя>` / `.team2 <имя>` | Переименовать команды |
| `.whitelist` (`wl`) | Вкл/выкл whitelist |
| `.globalnades` | Вкл/выкл глобальные раскидки |
| `.savepos` / `.loadpos` | Сохранить/загрузить позицию (practice) |
| `.reload_admins` | Перечитать список админов MatchZy |
| `.rcon <команда>` | Выполнить серверную команду (право `css_rcon`) |
| `.asay <текст>` | Сообщение от имени администратора в чат |
| `.stop` | Откат раунда (только если включён `matchzy_stop_command_available`) |

Полезные действия администратора через RCON:

```text
css_prac            # перейти в тренировку
css_exitprac        # выйти из тренировки
css_endmatch        # завершить матч
css_forceunpause    # снять паузу
css_forcepause      # поставить паузу администратором
css_restart         # перезапустить матч
css_forceend        # завершить матч (при необходимости с team1/team2)
```

> На сервере CS2 Control обычные администраторы работают через веб-панель —
> она сама загружает конфиг матча, переключает режим и собирает статистику.
> Ручные команды нужны для диагностики/нестандартных ситуаций.

---

## 6. RCON

### Через веб-панель

Панель → «RCON-консоль» (право `use_rcon`). Команды проходят строгий
allowlist host-helper'а; пароль RCON в веб-контейнер не передаётся.

Разрешённые через панель команды:

```text
status
meta list
css_plugins list
bot_kick
mp_warmup_start
mp_warmup_end
css_prac
css_exitprac
css_endmatch
css_forceunpause
say <текст до 200 символов>
changelevel <карта>
mp_restartgame <1-99>
kickid <userid> [причина]
banid 0 <userid> [причина]
sv_password <новый пароль>
```

Остальные команды helper отклонит. Все действия панели пишутся в журнал
`AuditLog` (пароли маскируются).

### С хоста сервера (полный RCON)

Локальная утилита `cs2-rcon` подключается к RCON напрямую, используя
`/etc/cs2-control/rcon.env` (только root), поэтому через неё доступны любые
консольные команды сервера:

```bash
sudo cs2-rcon "status"
sudo cs2-rcon "changelevel de_mirage"
sudo cs2-rcon "css_prac"
sudo cs2-rcon "meta list"
sudo cs2-rcon "css_plugins list"
sudo cs2-rcon "mp_maxrounds 9999"
sudo cs2-rcon "exec server.cfg"
```

Будьте осторожны: команды выполняются сразу на живом сервере и могут прервать
матч. Для обычной работы используйте панель.

---

## 7. CLI управления сервером (хост)

Установка по умолчанию: данные CS2 — `/srv/cs2-control`, конфиги —
`/etc/cs2-control`, панель — `/opt/cs2-control/panel`.

### `cs2-control`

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
sudo cs2-control panel-up
sudo cs2-control panel-down
sudo cs2-control panel-restart
sudo cs2-control panel-update
sudo cs2-control panel-logs
sudo cs2-control admin create
sudo cs2-control admin reset <username>
sudo cs2-control uninstall [--purge] [-y]
```

### `cs2-mode`

```bash
sudo cs2-mode status
sudo cs2-mode list
sudo cs2-mode practice
sudo cs2-mode scrim
sudo cs2-mode wingman        # алиасы: 2v2, 2x2
sudo cs2-mode competitive
sudo cs2-mode casual
sudo cs2-mode deathmatch
```

Переключение режима **перезапускает `cs2`** (обычно 15–40 секунд), прерывает
текущую игру и применяет конфиг режима. Сами настройки в панели (`/settings/`)
активный сервер не перезапускают: карта меняется через RCON `changelevel`,
правила скрима применяются в MatchZy командами, боты — через RCON
`bot_quota`/`bot_difficulty`. В ванильных режимах
(`competitive`/`casual`/`deathmatch`) DLL MatchZy и NadeLauncher временно
отключаются — поэтому `css_plugins list` там может показывать 0 плагинов, это
нормально.

### systemd

```bash
sudo systemctl status cs2
sudo systemctl start|stop|restart cs2
sudo journalctl -u cs2 -f
sudo journalctl -u cs2 -n 200 --no-pager

sudo systemctl status cs2-control-helper
sudo systemctl restart cs2-control-helper
sudo journalctl -u cs2-control-helper -f

sudo systemctl list-timers 'cs2-*'
sudo systemctl status cs2-update.timer
sudo systemctl status cs2-control-stats-sync.timer
```

- `cs2.service` — игровой сервер;
- `cs2-control-helper.service` — root-helper панели (unix-сокет
  `/run/cs2-control/helper.sock`);
- `cs2-update.timer` — еженедельное автообновление CS2;
- `cs2-control-stats-sync.timer` — синхронизация статистики MatchZy каждые
  2 минуты.

### Docker-панель

```bash
cd /opt/cs2-control/panel
docker compose ps
docker compose logs web --tail 100
docker compose logs caddy --tail 50
docker compose restart web
docker compose up -d --build      # пересборка после изменения кода
```

Полезные management-команды Django внутри контейнера:

```bash
cd /opt/cs2-control/panel

# ручная синхронизация статистики MatchZy
docker compose exec web python manage.py sync_matchzy_stats

# смена пароля пользователю панели
docker compose exec web python manage.py changepassword <username>

# оболочка Django
docker compose exec web python manage.py shell

# проверка состояния установки
sudo cs2-control doctor
```

> В старых/нестандартных установках пути могут отличаться (например, панель в
> `/home/zero/...` или данные в `/home/cs2`). Актуальные пути смотрите в
> `/etc/cs2-control/config.env` (или в `docker-compose.yml` панели).

---

## 8. Резервное копирование и обновление

```bash
sudo cs2-control backup     # конфиги CS2, режимы и БД панели
sudo cs2-control backups    # список архивов
sudo cs2-control update     # обновить CS2 (пропустит, если есть игроки)
```

`backup` создаёт в `/srv/cs2-control/backups/`:

- `cs2-config-*.tar.gz` — конфиги `cfg`, CSSharp, NadeLauncher, `gameinfo.gi`;
- `cs2-modes-*.tar.gz` — каталог режимов;
- `cs2-panel-*.sqlite3` — безопасный снапшот БД панели.

Перед обновлением CS2 скрипт сам делает бэкапы и восстанавливает конфиги после
SteamCMD. Автообновление — по таймеру `cs2-update.timer` (воскресенье 05:00).

---

## 9. Порты и firewall

| Порт | Протокол | Назначение |
|---|---|---|
| `27015` | TCP + UDP | Игровой сервер / RCON |
| `27020` | UDP | SourceTV |
| `8080` | TCP | Панель (редирект на HTTPS), только LAN |
| `8443` | TCP | Панель HTTPS, только LAN |

Наружу для игры пробрасываются только `27015` TCP+UDP и `27020` UDP.
**Порты панели 8080/8443 наружу не пробрасывать**, пока не настроен публичный
HTTPS-контур и защита (подробнее — в [`ADMIN_GUIDE.md`](ADMIN_GUIDE.md)).

---

## 10. Типовые проблемы

**Персонаж не двигается / «game over» в тренировке:**

```bash
sudo cs2-rcon "mp_maxrounds; mp_timelimit"    # должны быть большие значения (не 0)
sudo cs2-rcon "css_prac"
sudo cs2-rcon "changelevel de_dust2"
```

**Застрял в паузе:**

```bash
sudo cs2-rcon "css_forceunpause"
```

**Застрял в матче / нужно вернуть тренировку:**

```bash
sudo cs2-rcon "css_endmatch"
sudo cs2-rcon "css_prac"
```

**Плагины не видны в `css_plugins list`:**

- в `competitive` / `casual` / `deathmatch` это ожидаемо (DLL MatchZy и
  NadeLauncher отключены специально);
- в `practice` / `scrim` / `wingman` проверьте `sudo cs2-rcon "meta list"` и
  `sudo journalctl -u cs2 -n 200`.

**Сервер не отвечает после переключения режима:**

```bash
sudo cs2-mode status
sudo systemctl status cs2
sudo journalctl -u cs2 -n 100 --no-pager
```

**Панель не отвечает:**

```bash
sudo systemctl status cs2-control-helper
curl -sk -o /dev/null -w '%{http_code}\n' https://<LAN_IP>:8443/login/
cd /opt/cs2-control/panel && docker compose logs web --tail 100
```

**Матч не появился в статистике:** подождите 1–2 минуты (таймер синхронизации)
или нажмите «Обновить из MatchZy» в панели на странице «Матчи» (нужно право
`manage_competition`). Проверьте, что матч завершён и БД MatchZy на месте —
подробнее в [`ADMIN_GUIDE.md`](ADMIN_GUIDE.md).

---

## 11. Полезные бинды для игроков

В консоли CS2 можно повесить частые команды на клавиши:

```text
bind "F5" "say .rethrow"
bind "F6" "say .last"
bind "F7" "say .clear"
bind "F8" "say .fastforward"
bind "F9" "say .ready"
```

Для NadeLauncher удобнее использовать маркеры и клавишу `E`.
