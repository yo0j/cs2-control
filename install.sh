#!/bin/bash
# CS2 Control installer for Ubuntu/Debian (x86_64, systemd).
# Usage: sudo ./install.sh [options]       (see --help)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CS2CTL_VERSION="$(cat "$SCRIPT_DIR/VERSION" 2>/dev/null || echo "0.1.0")"
CONFIG_DIR="/etc/cs2-control"

# ---------------------------------------------------------------------------
# defaults / flags
# ---------------------------------------------------------------------------
ASSUME_YES=0
DRY_RUN=0
SKIP_CS2=0
SKIP_PLUGINS=0
SKIP_PANEL=0
KEEP_MODES=0
UPDATE_CS2=0
FORCE_CERT=0
ENABLE_UFW=1
INSTALL_DOCKER=0

OPT_SERVER_NAME=""
OPT_SERVER_PASSWORD=""
OPT_RCON_PASSWORD=""
OPT_ADMIN_STEAMID=""
OPT_DEFAULT_MAP=""
OPT_DEFAULT_MODE=""
OPT_BIND_IP=""
OPT_HTTP_PORT=""
OPT_HTTPS_PORT=""
OPT_ROOT=""
OPT_PANEL_DIR=""
OPT_MAXPLAYERS=""

usage() {
    cat <<EOF
CS2 Control installer v$CS2CTL_VERSION

Usage: sudo ./install.sh [options]

Options:
  -y, --yes                 неинтерактивно, без вопросов (значения из env/по умолчанию)
  --dry-run                 проверить окружение и показать план, ничего не менять
  --skip-cs2                не скачивать SteamCMD/CS2 (только конфиги, helper, панель)
  --skip-plugins            не скачивать Metamod/MatchZy/NadeLauncher
  --skip-panel              не собирать и не запускать веб-панель
  --update-cs2              переустановить/проверить CS2 даже если уже установлен
  --keep-modes              не перезаписывать существующие файлы в CS2_MODES_DIR
  --force-cert              перегенерировать self-signed сертификат панели
  --no-ufw                  не настраивать ufw
  --install-docker          установить docker.io + compose plugin, если их нет
  --server-name NAME        имя сервера (например, "My Team")
  --server-password PASS    пароль входа на сервер (по умолчанию генерируется)
  --rcon-password PASS      пароль RCON (по умолчанию генерируется)
  --admin-steamid ID        SteamID64 администратора (необязательно)
  --default-map MAP         карта по умолчанию (de_dust2)
  --default-mode MODE       practice|scrim|wingman|competitive|casual|deathmatch
  --bind-ip IP              LAN IP сервера/панели (определяется автоматически)
  --http-port N             HTTP-порт панели (8080)
  --https-port N            HTTPS-порт панели (8443)
  --maxplayers N            слоты (30)
  --root DIR                каталог данных CS2 (по умолчанию /srv/cs2-control)
  --panel-dir DIR           каталог панели (по умолчанию /opt/cs2-control/panel)
  -h, --help                эта справка

Переменные окружения с теми же именами (CS2_SERVER_NAME, CS2_SERVER_PASSWORD,
CS2_RCON_PASSWORD, CS2_ADMIN_STEAMID64, CS2_DEFAULT_MAP, CS2_DEFAULT_MODE,
CS2_SERVER_IP, CS2_PANEL_HTTP_PORT, CS2_PANEL_HTTPS_PORT, CS2_MAXPLAYERS,
CS2_ROOT, CS2_PANEL_DIR, CS2_DOWNLOAD_CACHE) также поддерживаются.
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        -y|--yes) ASSUME_YES=1; shift ;;
        --dry-run) DRY_RUN=1; shift ;;
        --skip-cs2) SKIP_CS2=1; shift ;;
        --skip-plugins) SKIP_PLUGINS=1; shift ;;
        --skip-panel) SKIP_PANEL=1; shift ;;
        --update-cs2) UPDATE_CS2=1; shift ;;
        --keep-modes) KEEP_MODES=1; shift ;;
        --force-cert) FORCE_CERT=1; shift ;;
        --no-ufw) ENABLE_UFW=0; shift ;;
        --install-docker) INSTALL_DOCKER=1; shift ;;
        --server-name) OPT_SERVER_NAME="${2:-}"; shift 2 ;;
        --server-password) OPT_SERVER_PASSWORD="${2:-}"; shift 2 ;;
        --rcon-password) OPT_RCON_PASSWORD="${2:-}"; shift 2 ;;
        --admin-steamid) OPT_ADMIN_STEAMID="${2:-}"; shift 2 ;;
        --default-map) OPT_DEFAULT_MAP="${2:-}"; shift 2 ;;
        --default-mode) OPT_DEFAULT_MODE="${2:-}"; shift 2 ;;
        --bind-ip) OPT_BIND_IP="${2:-}"; shift 2 ;;
        --http-port) OPT_HTTP_PORT="${2:-}"; shift 2 ;;
        --https-port) OPT_HTTPS_PORT="${2:-}"; shift 2 ;;
        --maxplayers) OPT_MAXPLAYERS="${2:-}"; shift 2 ;;
        --root) OPT_ROOT="${2:-}"; shift 2 ;;
        --panel-dir) OPT_PANEL_DIR="${2:-}"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Неизвестный аргумент: $1" >&2; usage >&2; exit 1 ;;
    esac
done

# ---------------------------------------------------------------------------
# load existing config (for idempotent re-run / upgrade)
# ---------------------------------------------------------------------------
if [ -r "$CONFIG_DIR/config.env" ]; then
    # shellcheck disable=SC1090
    . "$CONFIG_DIR/config.env"
fi

# apply CLI overrides
[ -n "$OPT_SERVER_NAME" ] && CS2_SERVER_NAME="$OPT_SERVER_NAME"
[ -n "$OPT_SERVER_PASSWORD" ] && CS2_SERVER_PASSWORD="$OPT_SERVER_PASSWORD"
[ -n "$OPT_RCON_PASSWORD" ] && CS2_RCON_PASSWORD="$OPT_RCON_PASSWORD"
[ -n "$OPT_ADMIN_STEAMID" ] && CS2_ADMIN_STEAMID64="$OPT_ADMIN_STEAMID"
[ -n "$OPT_DEFAULT_MAP" ] && CS2_DEFAULT_MAP="$OPT_DEFAULT_MAP"
[ -n "$OPT_DEFAULT_MODE" ] && CS2_DEFAULT_MODE="$OPT_DEFAULT_MODE"
[ -n "$OPT_BIND_IP" ] && CS2_SERVER_IP="$OPT_BIND_IP"
[ -n "$OPT_HTTP_PORT" ] && CS2_PANEL_HTTP_PORT="$OPT_HTTP_PORT"
[ -n "$OPT_HTTPS_PORT" ] && CS2_PANEL_HTTPS_PORT="$OPT_HTTPS_PORT"
[ -n "$OPT_MAXPLAYERS" ] && CS2_MAXPLAYERS="$OPT_MAXPLAYERS"
[ -n "$OPT_ROOT" ] && CS2_ROOT="$OPT_ROOT"
[ -n "$OPT_PANEL_DIR" ] && CS2_PANEL_DIR="$OPT_PANEL_DIR"

log()  { printf '[*] %s\n' "$*"; }
ok()   { printf '[+] %s\n' "$*"; }
warn() { printf '[!] %s\n' "$*" >&2; }
die()  { printf '[x] %s\n' "$*" >&2; exit 1; }

env_file_get() {
    local file=$1 key=$2
    [ -r "$file" ] || return 0
    sed -n "s/^${key}=//p" "$file" | tail -n 1 | sed 's/^"//; s/"$//'
}

gen_password() {
    local len=${1:-16}
    python3 - "$len" <<'PY'
import secrets, string, sys
n = int(sys.argv[1])
alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
sys.stdout.write("".join(secrets.choice(alphabet) for _ in range(n)))
PY
}

gen_token() {
    python3 -c 'import secrets; print(secrets.token_urlsafe(24))'
}

detect_ip() {
    ip -4 route get 1.1.1.1 2>/dev/null | awk '{for (i=1; i<=NF; i++) if ($i == "src") {print $(i+1); exit}}'
}

# ---------------------------------------------------------------------------
# defaults
# ---------------------------------------------------------------------------
CS2_ROOT="${CS2_ROOT:-/srv/cs2-control}"
CS2_ROOT="${CS2_ROOT%/}"
CS2_HOME="${CS2_HOME:-$CS2_ROOT/home}"
CS2_SERVER_DIR="${CS2_SERVER_DIR:-$CS2_ROOT/cs2-dedicated}"
CS2_STEAMCMD_DIR="${CS2_STEAMCMD_DIR:-$CS2_ROOT/steamcmd}"
CS2_MODES_DIR="${CS2_MODES_DIR:-$CS2_ROOT/modes}"
CS2_BACKUPS_DIR="${CS2_BACKUPS_DIR:-$CS2_ROOT/backups}"
CS2_PANEL_DATA_DIR="${CS2_PANEL_DATA_DIR:-$CS2_ROOT/panel-data}"
CS2_PANEL_DIR="${CS2_PANEL_DIR:-/opt/cs2-control/panel}"
CS2_CONFIG_DIR="$CONFIG_DIR"
CS2_LOG_DIR="${CS2_LOG_DIR:-/var/log/cs2-control}"
CS2_RUNTIME_DIR="${CS2_RUNTIME_DIR:-/run/cs2-control}"
CS2_GAME_USER="${CS2_GAME_USER:-cs2}"
CS2_GAME_GROUP="${CS2_GAME_GROUP:-cs2}"
CS2_PANEL_USER="${CS2_PANEL_USER:-cs2panel}"
CS2_PANEL_GROUP="${CS2_PANEL_GROUP:-cs2panel}"
CS2_SYSTEMD_SERVICE="${CS2_SYSTEMD_SERVICE:-cs2}"
CS2_HELPER_SERVICE="${CS2_HELPER_SERVICE:-cs2-control-helper}"
CS2_SERVER_PORT="${CS2_SERVER_PORT:-27015}"
CS2_TV_PORT="${CS2_TV_PORT:-27020}"
CS2_MAXPLAYERS="${CS2_MAXPLAYERS:-30}"
CS2_DEFAULT_MAP="${CS2_DEFAULT_MAP:-de_dust2}"
CS2_DEFAULT_MODE="${CS2_DEFAULT_MODE:-practice}"
CS2_SERVER_NAME="${CS2_SERVER_NAME:-CS2 Control}"
CS2_ADMIN_STEAMID64="${CS2_ADMIN_STEAMID64:-}"
CS2_PANEL_BIND_IP="${CS2_SERVER_IP:-${CS2_PANEL_BIND_IP:-}}"
if [ -z "$CS2_PANEL_BIND_IP" ]; then
    CS2_PANEL_BIND_IP="$(detect_ip || true)"
fi
if [ -z "$CS2_PANEL_BIND_IP" ]; then
    CS2_PANEL_BIND_IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
fi
[ -n "$CS2_PANEL_BIND_IP" ] || die "Не удалось определить IP. Укажите --bind-ip."
CS2_SERVER_IP="$CS2_PANEL_BIND_IP"
CS2_PANEL_HTTP_PORT="${CS2_PANEL_HTTP_PORT:-8080}"
CS2_PANEL_HTTPS_PORT="${CS2_PANEL_HTTPS_PORT:-8443}"
CS2_PANEL_URL="${CS2_PANEL_URL:-https://$CS2_PANEL_BIND_IP:$CS2_PANEL_HTTPS_PORT}"
CS2_PANEL_IMAGE="${CS2_PANEL_IMAGE:-cs2-control-web:local}"
CS2_PUBLIC_IP="${CS2_PUBLIC_IP:-}"
CS2_CONTROL_VERSION="$CS2CTL_VERSION"
TZ="${TZ:-Europe/Moscow}"

DEFAULT_HOSTNAME="$(hostname -s 2>/dev/null | tr 'A-Z' 'a-z' | sed 's/[^a-z0-9.-]/-/g')"
[ -n "$DEFAULT_HOSTNAME" ] || DEFAULT_HOSTNAME="cs2-control"
CS2_PANEL_HOSTNAME="${CS2_PANEL_HOSTNAME:-$DEFAULT_HOSTNAME}"
CS2_LAN_CIDR="${CS2_LAN_CIDR:-$(printf '%s' "$CS2_PANEL_BIND_IP" | awk -F. '{print $1"."$2"."$3".0/24"}')}"

# secrets: preserve existing or generate
OLD_SERVER_PW="$(env_file_get "$CONFIG_DIR/panel.env" CS2_CONNECT_PASSWORD)"
OLD_RCON_PW="$(env_file_get "$CONFIG_DIR/rcon.env" CS2_RCON_PASSWORD)"
OLD_SETUP_TOKEN="$(env_file_get "$CONFIG_DIR/panel.env" PANEL_SETUP_TOKEN)"
OLD_DJANGO_KEY="$(env_file_get "$CONFIG_DIR/panel.env" DJANGO_SECRET_KEY)"
[ -n "${CS2_SERVER_PASSWORD:-}" ] || CS2_SERVER_PASSWORD="$OLD_SERVER_PW"
[ -n "${CS2_RCON_PASSWORD:-}" ] || CS2_RCON_PASSWORD="$OLD_RCON_PW"
[ -n "${PANEL_SETUP_TOKEN:-}" ] || PANEL_SETUP_TOKEN="$OLD_SETUP_TOKEN"
[ -n "${DJANGO_SECRET_KEY:-}" ] || DJANGO_SECRET_KEY="$OLD_DJANGO_KEY"
[ -n "$CS2_SERVER_PASSWORD" ] || CS2_SERVER_PASSWORD="$(gen_password 12)"
[ -n "$CS2_RCON_PASSWORD" ] || CS2_RCON_PASSWORD="$(gen_token)"
[ -n "$PANEL_SETUP_TOKEN" ] || PANEL_SETUP_TOKEN="$(gen_token)"
[ -n "$DJANGO_SECRET_KEY" ] || DJANGO_SECRET_KEY="$(gen_token)$(gen_token)"

# sanitize names used inside cfg/json/env
CS2_SERVER_NAME="$(printf '%s' "$CS2_SERVER_NAME" | tr -d '"`$\\\n\r' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
[ -n "$CS2_SERVER_NAME" ] || die "Имя сервера пустое после очистки."
CS2_SERVER_PASSWORD="$(printf '%s' "$CS2_SERVER_PASSWORD" | tr -d '" \n\r')"
CS2_RCON_PASSWORD="$(printf '%s' "$CS2_RCON_PASSWORD" | tr -d '" \n\r')"
[ "${#CS2_SERVER_PASSWORD}" -ge 4 ] || die "Пароль сервера слишком короткий (минимум 4 символа)."
[ "${#CS2_RCON_PASSWORD}" -ge 8 ] || die "Пароль RCON слишком короткий (минимум 8 символов)."

# ---------------------------------------------------------------------------
# interactive wizard
# ---------------------------------------------------------------------------
if [ "$DRY_RUN" -eq 0 ] && [ "$ASSUME_YES" -eq 0 ] && [ -t 0 ]; then
    echo "=== CS2 Control installer v$CS2CTL_VERSION ==="
    read -r -p "Имя сервера [$CS2_SERVER_NAME]: " ans; CS2_SERVER_NAME="${ans:-$CS2_SERVER_NAME}"
    read -r -p "SteamID64 администратора (опционально) [$CS2_ADMIN_STEAMID64]: " ans; CS2_ADMIN_STEAMID64="${ans:-$CS2_ADMIN_STEAMID64}"
    read -r -p "Карта по умолчанию [$CS2_DEFAULT_MAP]: " ans; CS2_DEFAULT_MAP="${ans:-$CS2_DEFAULT_MAP}"
    read -r -p "Режим по умолчанию [$CS2_DEFAULT_MODE]: " ans; CS2_DEFAULT_MODE="${ans:-$CS2_DEFAULT_MODE}"
    read -r -p "LAN IP сервера/панели [$CS2_PANEL_BIND_IP]: " ans; CS2_PANEL_BIND_IP="${ans:-$CS2_PANEL_BIND_IP}"
    echo "Пароль сервера: $CS2_SERVER_PASSWORD (сгенерирован; будет показан в панели)"
    echo "Панель будет доступна: https://$CS2_PANEL_BIND_IP:$CS2_PANEL_HTTPS_PORT"
    read -r -p "Продолжить установку? [Y/n] " ans
    case "${ans:-y}" in y|Y|yes|YES|"") ;; *) echo "Отменено."; exit 0 ;; esac
    # apply changes made in the wizard
    CS2_SERVER_NAME="$(printf '%s' "$CS2_SERVER_NAME" | tr -d '"`$\\\n\r' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//')"
    [ -n "$CS2_SERVER_NAME" ] || CS2_SERVER_NAME="CS2 Control"
    CS2_SERVER_IP="$CS2_PANEL_BIND_IP"
    CS2_PANEL_URL="https://$CS2_PANEL_BIND_IP:$CS2_PANEL_HTTPS_PORT"
    CS2_LAN_CIDR="$(printf '%s' "$CS2_PANEL_BIND_IP" | awk -F. '{print $1"."$2"."$3".0/24"}')"
fi

# ---------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------
[[ "$CS2_DEFAULT_MAP" =~ ^(de|cs)_[a-z0-9_]+$ ]] || die "Некорректная карта: $CS2_DEFAULT_MAP"
case "$CS2_DEFAULT_MODE" in practice|scrim|wingman|competitive|casual|deathmatch) ;; *) die "Неизвестный режим: $CS2_DEFAULT_MODE" ;; esac
for p in "$CS2_SERVER_PORT" "$CS2_TV_PORT" "$CS2_PANEL_HTTP_PORT" "$CS2_PANEL_HTTPS_PORT" "$CS2_MAXPLAYERS"; do
    [[ "$p" =~ ^[0-9]+$ ]] || die "Ожидалось число: $p"
done
[ "$CS2_SERVER_PORT" -ge 1 ] && [ "$CS2_SERVER_PORT" -le 65535 ] || die "Некорректный порт CS2"
[ "$CS2_TV_PORT" -ge 1 ] && [ "$CS2_TV_PORT" -le 65535 ] || die "Некорректный порт SourceTV"
[ "$CS2_PANEL_HTTP_PORT" -ge 1 ] && [ "$CS2_PANEL_HTTP_PORT" -le 65535 ] || die "Некорректный HTTP-порт"
[ "$CS2_PANEL_HTTPS_PORT" -ge 1 ] && [ "$CS2_PANEL_HTTPS_PORT" -le 65535 ] || die "Некорректный HTTPS-порт"
[ "$CS2_MAXPLAYERS" -ge 2 ] && [ "$CS2_MAXPLAYERS" -le 64 ] || die "maxplayers должен быть 2..64"
if [ -n "$CS2_ADMIN_STEAMID64" ] && ! [[ "$CS2_ADMIN_STEAMID64" =~ ^[0-9]{17}$ ]]; then
    die "SteamID64 должен состоять из 17 цифр"
fi
case "$CS2_ROOT" in *" "*) die "Путь CS2_ROOT не должен содержать пробелы" ;; esac
case "$CS2_PANEL_DIR" in *" "*) die "Путь CS2_PANEL_DIR не должен содержать пробелы" ;; esac

# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------
if [ "$DRY_RUN" -eq 0 ] && [ "$(id -u)" -ne 0 ]; then
    die "Запусти установщик через sudo"
fi
[ -r /etc/os-release ] || die "Не найден /etc/os-release"
# shellcheck disable=SC1091
. /etc/os-release
case "${ID:-}" in ubuntu|debian) ;; *) warn "Поддерживаются Ubuntu/Debian; текущая ОС: ${PRETTY_NAME:-unknown} (продолжаю)" ;; esac
[ "$(uname -m)" = "x86_64" ] || die "CS2 dedicated server требует x86_64"
command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ] || die "Нужен systemd"
command -v python3 >/dev/null 2>&1 || die "Нужен python3"

CS2_ALREADY_INSTALLED=0
[ -f "$CS2_SERVER_DIR/game/cs2.sh" ] && CS2_ALREADY_INSTALLED=1

free_gb_for_path() {
    local p=$1
    while [ ! -e "$p" ] && [ "$p" != "/" ]; do p="$(dirname "$p")"; done
    df -BG --output=avail "$p" 2>/dev/null | tail -1 | tr -dc '0-9'
}
FREE_GB="$(free_gb_for_path "$CS2_ROOT")"
if [ "$SKIP_CS2" -eq 0 ] && [ "$CS2_ALREADY_INSTALLED" -eq 0 ] && [ "$UPDATE_CS2" -eq 0 ]; then
    if [ "${FREE_GB:-0}" -lt 75 ]; then
        die "Недостаточно места для CS2 (~71 ГБ + запас). Свободно: ${FREE_GB:-?} ГБ в $CS2_ROOT"
    elif [ "${FREE_GB:-0}" -lt 90 ]; then
        warn "Свободно ${FREE_GB} ГБ — для CS2 (~71 ГБ) впритык, рекомендуется 90+ ГБ"
    fi
elif [ "$SKIP_CS2" -eq 1 ] && [ "${FREE_GB:-0}" -lt 5 ]; then
    warn "Свободно всего ${FREE_GB:-?} ГБ"
fi
if [ "$(free -m | awk '/^Mem:/ {print $2}')" -lt 3500 ]; then
    warn "Мало RAM (< 3.5 ГБ). CS2-серверу рекомендуется 8+ ГБ."
fi
DOCKER_MISSING=0
COMPOSE_MISSING=0
if [ "$SKIP_PANEL" -eq 0 ]; then
    if ! command -v docker >/dev/null 2>&1; then
        DOCKER_MISSING=1
    elif ! docker compose version >/dev/null 2>&1; then
        COMPOSE_MISSING=1
    fi
    if [ "$DOCKER_MISSING" -eq 1 ] || [ "$COMPOSE_MISSING" -eq 1 ]; then
        if [ "$INSTALL_DOCKER" -eq 1 ] || [ "$ASSUME_YES" -eq 1 ]; then
            :
        else
            die "Docker/Compose v2 не установлены. Запусти с --install-docker или установи Docker с Compose v2 вручную."
        fi
    fi
fi

PORT_CONFLICTS=""
for p in "$CS2_SERVER_PORT" "$CS2_TV_PORT" "$CS2_PANEL_HTTP_PORT" "$CS2_PANEL_HTTPS_PORT"; do
    if ss -H -ltn 2>/dev/null | awk '{print $4}' | grep -Eq "[:.]$p$"; then
        # ports of an existing CS2 Control installation are fine on re-run
        if [ "$DRY_RUN" -eq 0 ] && systemctl is-active --quiet "$CS2_SYSTEMD_SERVICE" 2>/dev/null; then :; else PORT_CONFLICTS="$PORT_CONFLICTS $p"; fi
    fi
done
[ -z "$PORT_CONFLICTS" ] || warn "Порты уже заняты:${PORT_CONFLICTS} (проверь, не запущены ли другие сервисы)"

if [ "$DRY_RUN" -eq 1 ]; then
    echo "=== CS2 Control installer v$CS2CTL_VERSION — DRY RUN ==="
    cat <<EOF
Будет установлено:
  CS2 data:        $CS2_ROOT
  CS2 server:      $CS2_SERVER_DIR
  SteamCMD:        $CS2_STEAMCMD_DIR
  Modes:           $CS2_MODES_DIR
  Backups:         $CS2_BACKUPS_DIR
  Panel:           $CS2_PANEL_DIR (+ Docker: web, caddy)
  Panel data:      $CS2_PANEL_DATA_DIR
  Config:          $CONFIG_DIR
  Logs:            $CS2_LOG_DIR
  Game user:       $CS2_GAME_USER
  Panel user:      $CS2_PANEL_USER
  Server name:     $CS2_SERVER_NAME
  Bind IP:         $CS2_PANEL_BIND_IP  (LAN $CS2_LAN_CIDR)
  Game/TV ports:   $CS2_SERVER_PORT/$CS2_TV_PORT  (maxplayers $CS2_MAXPLAYERS)
  Panel URL:       $CS2_PANEL_URL
  Default mode:    $CS2_DEFAULT_MODE, map: $CS2_DEFAULT_MAP
  Admin SteamID64: ${CS2_ADMIN_STEAMID64:-<не задан>}
  CS2 installed:   $CS2_ALREADY_INSTALLED
  Free disk:       ${FREE_GB:-?} GB
  Docker:          $(command -v docker >/dev/null 2>&1 && echo present || echo "missing (will install)"), Compose: $([ "$COMPOSE_MISSING" -eq 1 ] && echo "missing (will install)" || echo present)
  Skip CS2:        $SKIP_CS2
  Skip plugins:    $SKIP_PLUGINS
  Skip panel:      $SKIP_PANEL
EOF
    exit 0
fi

# ---------------------------------------------------------------------------
# logging
# ---------------------------------------------------------------------------
install -d -m 0750 "$CS2_LOG_DIR"
exec > >(tee -a "$CS2_LOG_DIR/install.log") 2>&1
log "CS2 Control installer v$CS2CTL_VERSION — $(date -Is)"
log "Лог установки: $CS2_LOG_DIR/install.log"

# ---------------------------------------------------------------------------
# packages
# ---------------------------------------------------------------------------
export DEBIAN_FRONTEND=noninteractive
APT_PACKAGES=(ca-certificates curl tar unzip xz-utils openssl python3 iproute2 lib32gcc-s1 lib32stdc++6 libsdl2-2.0-0 libicu-dev ufw)
log "Устанавливаю системные зависимости..."
apt-get update -qq
apt-get install -y -qq "${APT_PACKAGES[@]}"

if [ "$SKIP_PANEL" -eq 0 ]; then
    if ! command -v docker >/dev/null 2>&1; then
        log "Устанавливаю docker.io..."
        apt-get install -y -qq docker.io || die "Не удалось установить docker.io"
        systemctl enable --now docker
    fi
    if ! docker compose version >/dev/null 2>&1; then
        log "Устанавливаю Docker Compose plugin..."
        apt-get install -y -qq docker-compose-v2 2>/dev/null || apt-get install -y -qq docker-compose-plugin 2>/dev/null || die "Не удалось установить compose plugin"
    fi
    docker compose version >/dev/null 2>&1 || die "Docker Compose v2 недоступен (нужна команда 'docker compose')"
fi

# ---------------------------------------------------------------------------
# users / groups
# ---------------------------------------------------------------------------
if ! getent group "$CS2_GAME_GROUP" >/dev/null; then
    groupadd --system "$CS2_GAME_GROUP"
fi
if ! id -u "$CS2_GAME_USER" >/dev/null 2>&1; then
    useradd --system --gid "$CS2_GAME_GROUP" --home-dir "$CS2_HOME" --create-home --shell /usr/sbin/nologin "$CS2_GAME_USER"
fi
if ! getent group "$CS2_PANEL_GROUP" >/dev/null; then
    groupadd --system "$CS2_PANEL_GROUP"
fi
if ! id -u "$CS2_PANEL_USER" >/dev/null 2>&1; then
    useradd --system --gid "$CS2_PANEL_GROUP" --home-dir "$CS2_PANEL_DATA_DIR" --no-create-home --shell /usr/sbin/nologin "$CS2_PANEL_USER"
fi
PANEL_UID="$(id -u "$CS2_PANEL_USER")"
PANEL_GID="$(id -g "$CS2_PANEL_USER")"
GAME_UID="$(id -u "$CS2_GAME_USER")"
GAME_GID="$(id -g "$CS2_GAME_GROUP")"

# ---------------------------------------------------------------------------
# directories
# ---------------------------------------------------------------------------
log "Создаю каталоги..."
install -d -m 0755 "$CS2_ROOT"
install -d -m 0750 -o "$CS2_GAME_USER" -g "$CS2_GAME_GROUP" "$CS2_HOME"
install -d -m 0755 -o "$CS2_GAME_USER" -g "$CS2_GAME_GROUP" "$CS2_SERVER_DIR"
install -d -m 0750 -o "$CS2_GAME_USER" -g "$CS2_GAME_GROUP" "$CS2_STEAMCMD_DIR"
install -d -m 0755 "$CS2_MODES_DIR"
install -d -m 2750 -g "$CS2_PANEL_GROUP" "$CS2_BACKUPS_DIR"
install -d -m 0750 -o "$CS2_PANEL_USER" -g "$CS2_PANEL_GROUP" "$CS2_PANEL_DATA_DIR"
install -d -m 0750 "$CONFIG_DIR"
install -d -m 0755 "$CS2_RUNTIME_DIR"
install -d -m 0755 /opt/cs2-control "$CS2_PANEL_DIR"

# ---------------------------------------------------------------------------
# config files
# ---------------------------------------------------------------------------
log "Пишу конфигурацию в $CONFIG_DIR..."
{
    printf 'CS2_CONTROL_VERSION=%q\n' "$CS2CTL_VERSION"
    printf 'CS2_ROOT=%q\n' "$CS2_ROOT"
    printf 'CS2_HOME=%q\n' "$CS2_HOME"
    printf 'CS2_SERVER_DIR=%q\n' "$CS2_SERVER_DIR"
    printf 'CS2_STEAMCMD_DIR=%q\n' "$CS2_STEAMCMD_DIR"
    printf 'CS2_MODES_DIR=%q\n' "$CS2_MODES_DIR"
    printf 'CS2_BACKUPS_DIR=%q\n' "$CS2_BACKUPS_DIR"
    printf 'CS2_PANEL_DATA_DIR=%q\n' "$CS2_PANEL_DATA_DIR"
    printf 'CS2_PANEL_DIR=%q\n' "$CS2_PANEL_DIR"
    printf 'CS2_CONFIG_DIR=%q\n' "$CONFIG_DIR"
    printf 'CS2_LOG_DIR=%q\n' "$CS2_LOG_DIR"
    printf 'CS2_RUNTIME_DIR=%q\n' "$CS2_RUNTIME_DIR"
    printf 'CS2_GAME_USER=%q\n' "$CS2_GAME_USER"
    printf 'CS2_GAME_GROUP=%q\n' "$CS2_GAME_GROUP"
    printf 'CS2_PANEL_USER=%q\n' "$CS2_PANEL_USER"
    printf 'CS2_PANEL_GROUP=%q\n' "$CS2_PANEL_GROUP"
    printf 'CS2_SYSTEMD_SERVICE=%q\n' "$CS2_SYSTEMD_SERVICE"
    printf 'CS2_HELPER_SERVICE=%q\n' "$CS2_HELPER_SERVICE"
    printf 'CS2_SERVER_IP=%q\n' "$CS2_SERVER_IP"
    printf 'CS2_SERVER_PORT=%q\n' "$CS2_SERVER_PORT"
    printf 'CS2_TV_PORT=%q\n' "$CS2_TV_PORT"
    printf 'CS2_MAXPLAYERS=%q\n' "$CS2_MAXPLAYERS"
    printf 'CS2_DEFAULT_MAP=%q\n' "$CS2_DEFAULT_MAP"
    printf 'CS2_DEFAULT_MODE=%q\n' "$CS2_DEFAULT_MODE"
    printf 'CS2_SERVER_NAME=%q\n' "$CS2_SERVER_NAME"
    printf 'CS2_ADMIN_STEAMID64=%q\n' "$CS2_ADMIN_STEAMID64"
    printf 'CS2_PANEL_BIND_IP=%q\n' "$CS2_PANEL_BIND_IP"
    printf 'CS2_PANEL_HTTP_PORT=%q\n' "$CS2_PANEL_HTTP_PORT"
    printf 'CS2_PANEL_HTTPS_PORT=%q\n' "$CS2_PANEL_HTTPS_PORT"
    printf 'CS2_PANEL_HOSTNAME=%q\n' "$CS2_PANEL_HOSTNAME"
    printf 'CS2_PANEL_URL=%q\n' "$CS2_PANEL_URL"
    printf 'CS2_PANEL_IMAGE=%q\n' "$CS2_PANEL_IMAGE"
    printf 'CS2_PUBLIC_IP=%q\n' "$CS2_PUBLIC_IP"
    printf 'CS2_LAN_CIDR=%q\n' "$CS2_LAN_CIDR"
} > "$CONFIG_DIR/config.env"
chmod 0640 "$CONFIG_DIR/config.env"

cat > "$CONFIG_DIR/rcon.env" <<EOF
CS2_RCON_HOST=$CS2_SERVER_IP
CS2_RCON_PORT=$CS2_SERVER_PORT
CS2_RCON_PASSWORD=$CS2_RCON_PASSWORD
EOF
chmod 0600 "$CONFIG_DIR/rcon.env"

cat > "$CONFIG_DIR/helper.env" <<EOF
CS2_ROOT=$CS2_ROOT
CS2_SERVER_DIR=$CS2_SERVER_DIR
CS2_CONFIG_DIR=$CONFIG_DIR
CS2_MODES_DIR=$CS2_MODES_DIR
CS2_BACKUPS_DIR=$CS2_BACKUPS_DIR
CS2_MODE_FILE=$CONFIG_DIR/current_mode
CS2_RCON_ENV_FILE=$CONFIG_DIR/rcon.env
CS2_UPDATE_LOG=$CS2_LOG_DIR/update.log
CS2_HELPER_SOCKET=$CS2_RUNTIME_DIR/helper.sock
CS2_SOCKET_GROUP=$CS2_PANEL_GROUP
CS2_MAPS_DIR=$CS2_SERVER_DIR/game/csgo/maps
CS2_MODE_BIN=/usr/local/bin/cs2-mode
CS2_SYSTEMD_SERVICE=$CS2_SYSTEMD_SERVICE
EOF
chmod 0644 "$CONFIG_DIR/helper.env"

cat > "$CONFIG_DIR/panel.env" <<EOF
CS2_CONTROL_VERSION=$CS2CTL_VERSION
DJANGO_DEBUG=0
DJANGO_SECRET_KEY=$DJANGO_SECRET_KEY
DJANGO_DB_PATH=/app/data/db.sqlite3
DJANGO_ALLOWED_HOSTS=$CS2_PANEL_BIND_IP,$CS2_PANEL_HOSTNAME,127.0.0.1,localhost,web
DJANGO_CSRF_TRUSTED_ORIGINS=https://$CS2_PANEL_BIND_IP:$CS2_PANEL_HTTPS_PORT,http://$CS2_PANEL_BIND_IP:$CS2_PANEL_HTTP_PORT,https://$CS2_PANEL_HOSTNAME:$CS2_PANEL_HTTPS_PORT
CS2_HELPER_SOCKET=$CS2_RUNTIME_DIR/helper.sock
CS2_SERVER_HOST=$CS2_SERVER_IP
CS2_SERVER_PORT=$CS2_SERVER_PORT
CS2_TV_PORT=$CS2_TV_PORT
CS2_MAXPLAYERS=$CS2_MAXPLAYERS
CS2_MATCHZY_DIR=/mnt/cs2/matchzy
CS2_LINEUPS_DIR=/mnt/cs2/lineups
CS2_DEMOS_DIR=/mnt/cs2/demos
CS2_BACKUPS_DIR=/mnt/cs2/backups
CS2_PANEL_NAME="CS2 Control"
CS2_SERVER_NAME="$CS2_SERVER_NAME"
CS2_CONNECT_PASSWORD="$CS2_SERVER_PASSWORD"
CS2_PUBLIC_IP="$CS2_PUBLIC_IP"
PANEL_SETUP_TOKEN="$PANEL_SETUP_TOKEN"
TZ="$TZ"
EOF
chmod 0600 "$CONFIG_DIR/panel.env"

# ---------------------------------------------------------------------------
# modes
# ---------------------------------------------------------------------------
if [ "$KEEP_MODES" -eq 1 ] && [ -d "$CS2_MODES_DIR/practice" ]; then
    log "Сохраняю существующие режимы (--keep-modes)"
else
    log "Рендерю шаблоны режимов в $CS2_MODES_DIR..."
    python3 - "$SCRIPT_DIR/modes" "$CS2_MODES_DIR" \
        "$CS2_SERVER_NAME" "$CS2_SERVER_PASSWORD" "$CS2_RCON_PASSWORD" \
        "$CS2_SERVER_PORT" "$CS2_TV_PORT" "$CS2_MAXPLAYERS" "$CS2_DEFAULT_MAP" <<'PY'
import pathlib, sys
src, dst, name, spw, rpw, port, tv, maxp, dmap = sys.argv[1:]
repl = {
    "__SERVER_NAME__": name,
    "__SERVER_PASSWORD__": spw,
    "__RCON_PASSWORD__": rpw,
    "__SERVER_PORT__": port,
    "__TV_PORT__": tv,
    "__MAXPLAYERS__": maxp,
    "__DEFAULT_MAP__": dmap,
}
src_root = pathlib.Path(src)
dst_root = pathlib.Path(dst)
for path in src_root.rglob("*"):
    if path.is_dir():
        continue
    rel = path.relative_to(src_root)
    target = dst_root / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8")
    for key, value in repl.items():
        text = text.replace(key, value)
    target.write_text(text, encoding="utf-8")
PY
    find "$CS2_MODES_DIR" -type d -exec chmod 0755 {} +
    find "$CS2_MODES_DIR" -type f -exec chmod 0644 {} +
fi

# ---------------------------------------------------------------------------
# steamcmd + CS2
# ---------------------------------------------------------------------------
if [ "$SKIP_CS2" -eq 0 ]; then
    if [ ! -f "$CS2_STEAMCMD_DIR/steamcmd.sh" ]; then
        log "Скачиваю SteamCMD..."
        tmp_tar="$(mktemp /tmp/steamcmd.XXXXXX.tar.gz)"
        curl -fsSL --retry 3 -o "$tmp_tar" https://steamcdn-a.akamaihd.net/client/installer/steamcmd_linux.tar.gz
        tar xzf "$tmp_tar" -C "$CS2_STEAMCMD_DIR"
        rm -f "$tmp_tar"
        chown -R "$CS2_GAME_USER:$CS2_GAME_GROUP" "$CS2_STEAMCMD_DIR"
    fi
    if [ "$CS2_ALREADY_INSTALLED" -eq 0 ] || [ "$UPDATE_CS2" -eq 1 ]; then
        log "Устанавливаю CS2 dedicated server (~71 ГБ, 30–90 минут)..."
        set +e
        runuser -u "$CS2_GAME_USER" -- env HOME="$CS2_HOME" \
            "$CS2_STEAMCMD_DIR/steamcmd.sh" \
            +force_install_dir "$CS2_SERVER_DIR" \
            +login anonymous +app_update 730 validate +quit 2>&1 | tee -a "$CS2_LOG_DIR/steamcmd-install.log"
        rc=${PIPESTATUS[0]}
        set -e
        [ "$rc" -eq 0 ] || die "SteamCMD завершился с ошибкой ($rc). См. $CS2_LOG_DIR/steamcmd-install.log"
    else
        log "CS2 уже установлен ($CS2_SERVER_DIR) — пропускаю загрузку (--update-cs2 для переустановки)"
    fi
    install -d -m 0755 "$CS2_SERVER_DIR"
    install -d -m 0750 -o "$CS2_GAME_USER" -g "$CS2_GAME_GROUP" "$CS2_HOME"
    chown "$CS2_GAME_USER:$CS2_GAME_GROUP" "$CS2_SERVER_DIR" "$CS2_HOME"
    mkdir -p "$CS2_HOME/.steam/sdk64"
    ln -sf "$CS2_STEAMCMD_DIR/linux64/steamclient.so" "$CS2_HOME/.steam/sdk64/steamclient.so"
    chown -R "$CS2_GAME_USER:$CS2_GAME_GROUP" "$CS2_HOME/.steam"
fi

# ---------------------------------------------------------------------------
# plugins (Metamod, CounterStrikeSharp + MatchZy, NadeLauncher)
# ---------------------------------------------------------------------------
CSGO_DIR="$CS2_SERVER_DIR/game/csgo"
if [ "$SKIP_PLUGINS" -eq 0 ] && [ -d "$CSGO_DIR" ]; then
    log "Устанавливаю плагины (Metamod, CSSharp+MatchZy, NadeLauncher)..."
    tmp_dl="$(mktemp -d /tmp/cs2-control-plugins.XXXXXX)"
    trap 'rm -rf "$tmp_dl"' EXIT
    fetch() {
        local url=$1 out=$2 sha=$3 cache_name=${4:-}
        if [ -n "${CS2_DOWNLOAD_CACHE:-}" ] && [ -n "$cache_name" ] && [ -f "$CS2_DOWNLOAD_CACHE/$cache_name" ]; then
            cp "$CS2_DOWNLOAD_CACHE/$cache_name" "$out"
        else
            curl -fSL --retry 3 --retry-delay 3 -o "$out" "$url" || die "Не удалось скачать $url"
        fi
        echo "$sha  $out" | sha256sum -c - >/dev/null || die "Неверная контрольная сумма для $out"
    }
    fetch "https://github.com/alliedmodders/metamod-source/releases/download/2.0.0.1494/mmsource-2.0.0-git1494-linux.tar.gz" \
          "$tmp_dl/mmsource.tar.gz" "5f9bd83abd8a3188e048c1c6ff6c4e8fee50ec2e982f6dd277262c3e8c5b7881" "mmsource.tar.gz"
    fetch "https://github.com/shobhit-pathak/MatchZy/releases/download/0.9.3/MatchZy-0.9.3-with-cssharp-linux.zip" \
          "$tmp_dl/matchzy.zip" "d4a3e84e997b08b5cbed7afdd2d5f1c84c7545cac2498bfad3900c14f7683377" "matchzy.zip"
    fetch "https://github.com/StefanKunde/NadeLauncher/releases/download/v1.0.3/NadeLauncher.dll" \
          "$tmp_dl/NadeLauncher.dll" "da63bc9cc053473f30c4f9a93c2119fecbcb2e91425caeb7bb2ca2a02dfe4aab" "NadeLauncher.dll"

    tar xzf "$tmp_dl/mmsource.tar.gz" -C "$CSGO_DIR"
    unzip -oq "$tmp_dl/matchzy.zip" -d "$CSGO_DIR"
    install -d "$CSGO_DIR/addons/counterstrikesharp/plugins/NadeLauncher"
    install -m 0644 "$tmp_dl/NadeLauncher.dll" "$CSGO_DIR/addons/counterstrikesharp/plugins/NadeLauncher/NadeLauncher.dll"
    install -d "$CSGO_DIR/addons/counterstrikesharp/plugins/NadeLauncher/data/lineups"

    GI="$CSGO_DIR/gameinfo.gi"
    if [ -f "$GI" ] && ! grep -q 'csgo/addons/metamod' "$GI"; then
        sed -i '/Game_LowViolence[[:space:]]*csgo_lv/a\\t\t\tGame\tcsgo/addons/metamod' "$GI"
    fi

    python3 - "$CSGO_DIR" "$CS2_ADMIN_STEAMID64" <<'PY'
import json, pathlib, sys
csgo = pathlib.Path(sys.argv[1])
admin = sys.argv[2].strip()
def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
write(csgo / "cfg/MatchZy/admins.json", {admin: ""} if admin else {})
write(csgo / "addons/counterstrikesharp/configs/admins.json",
      {"admin": {"identity": admin, "flags": ["@css/root"]}} if admin else {})
write(csgo / "addons/counterstrikesharp/configs/plugins/NadeLauncher/NadeLauncher.json",
      {"ConfigVersion": 1, "ChatPrefix": "[NadeLauncher] ", "MenuPageSize": 5,
       "OwnerSteamIds": [admin] if admin else [], "AutoActivate": False})
PY
    chown -R "$CS2_GAME_USER:$CS2_GAME_GROUP" "$CSGO_DIR"
    rm -rf "$tmp_dl"
    trap - EXIT
else
    [ "$SKIP_PLUGINS" -eq 1 ] && warn "Плагины пропущены (--skip-plugins)"
fi

# ---------------------------------------------------------------------------
# host scripts, helper, systemd
# ---------------------------------------------------------------------------
log "Устанавливаю CLI, helper и systemd-юниты..."
install -m 0755 "$SCRIPT_DIR/bin/cs2-control" /usr/local/bin/cs2-control
install -m 0755 "$SCRIPT_DIR/bin/cs2-mode" /usr/local/bin/cs2-mode
install -m 0755 "$SCRIPT_DIR/bin/cs2-update" /usr/local/bin/cs2-update
install -m 0755 "$SCRIPT_DIR/bin/cs2-rcon" /usr/local/bin/cs2-rcon
install -d -m 0755 /usr/local/lib/cs2-control
install -m 0755 "$SCRIPT_DIR/host/helper.py" /usr/local/lib/cs2-control/helper.py

render_template() {
    python3 - "$1" "$2" "${@:3}" <<'PY'
import pathlib, sys
src, dst, *pairs = sys.argv[1:]
text = pathlib.Path(src).read_text(encoding="utf-8")
for pair in pairs:
    key, value = pair.split("=", 1)
    text = text.replace(key, value)
pathlib.Path(dst).write_text(text, encoding="utf-8")
PY
}

render_template "$SCRIPT_DIR/host/systemd/cs2.service.in" /etc/systemd/system/cs2.service \
    "__GAME_USER__=$CS2_GAME_USER" "__GAME_GROUP__=$CS2_GAME_GROUP" \
    "__CS2_HOME__=$CS2_HOME" "__SERVER_DIR__=$CS2_SERVER_DIR" "__CONFIG_DIR__=$CONFIG_DIR"
render_template "$SCRIPT_DIR/host/systemd/cs2-control-helper.service.in" /etc/systemd/system/cs2-control-helper.service \
    "__CONFIG_DIR__=$CONFIG_DIR"
install -m 0644 "$SCRIPT_DIR/host/systemd/cs2-update.service" /etc/systemd/system/cs2-update.service
install -m 0644 "$SCRIPT_DIR/host/systemd/cs2-update.timer" /etc/systemd/system/cs2-update.timer
render_template "$SCRIPT_DIR/host/systemd/cs2-control-stats-sync.service.in" /etc/systemd/system/cs2-control-stats-sync.service \
    "__PANEL_DIR__=$CS2_PANEL_DIR"
install -m 0644 "$SCRIPT_DIR/host/systemd/cs2-control-stats-sync.timer" /etc/systemd/system/cs2-control-stats-sync.timer
systemctl daemon-reload
systemctl enable cs2-control-helper.service >/dev/null 2>&1 || true
systemctl enable cs2-update.timer >/dev/null 2>&1 || true
systemctl restart cs2-control-helper.service
sleep 1
[ -S "$CS2_RUNTIME_DIR/helper.sock" ] || die "Helper не создал сокет $CS2_RUNTIME_DIR/helper.sock"

# Ensure demo dir exists before Docker bind-mounts it read-only.
CSGO_DIR="$CS2_SERVER_DIR/game/csgo"
if [ -d "$CSGO_DIR" ]; then
    install -d -m 0755 -o "$CS2_GAME_USER" -g "$CS2_GAME_GROUP" "$CSGO_DIR/MatchZy"
fi

# ---------------------------------------------------------------------------
# panel (Docker)
# ---------------------------------------------------------------------------
if [ "$SKIP_PANEL" -eq 0 ]; then
    log "Готовлю панель в $CS2_PANEL_DIR..."
    rm -rf "$CS2_PANEL_DIR/app"
    cp -a "$SCRIPT_DIR/panel/app" "$CS2_PANEL_DIR/app"
    install -m 0644 "$SCRIPT_DIR/panel/Dockerfile" "$CS2_PANEL_DIR/Dockerfile"
    install -m 0755 "$SCRIPT_DIR/panel/entrypoint.sh" "$CS2_PANEL_DIR/entrypoint.sh"
    install -m 0644 "$SCRIPT_DIR/panel/requirements.txt" "$CS2_PANEL_DIR/requirements.txt"
    install -m 0644 "$SCRIPT_DIR/panel/docker-compose.yml" "$CS2_PANEL_DIR/docker-compose.yml"
    install -m 0644 "$SCRIPT_DIR/panel/.dockerignore" "$CS2_PANEL_DIR/.dockerignore"
    install -d -m 0755 "$CS2_PANEL_DIR/caddy/certs"

    cat > "$CS2_PANEL_DIR/.env" <<EOF
COMPOSE_PROJECT_NAME=cs2-control
CS2_CONTROL_VERSION=$CS2CTL_VERSION
CS2_PANEL_IMAGE=$CS2_PANEL_IMAGE
PANEL_UID=$PANEL_UID
PANEL_GID=$PANEL_GID
CS2_ROOT=$CS2_ROOT
CS2_SERVER_DIR=$CS2_SERVER_DIR
CS2_BACKUPS_DIR=$CS2_BACKUPS_DIR
CS2_RUNTIME_DIR=$CS2_RUNTIME_DIR
CS2_PANEL_DATA_DIR=$CS2_PANEL_DATA_DIR
CS2_PANEL_BIND_IP=$CS2_PANEL_BIND_IP
CS2_PANEL_HTTP_PORT=$CS2_PANEL_HTTP_PORT
CS2_PANEL_HTTPS_PORT=$CS2_PANEL_HTTPS_PORT
EOF
    chmod 0600 "$CS2_PANEL_DIR/.env"

    render_template "$SCRIPT_DIR/panel/caddy/Caddyfile.template" "$CS2_PANEL_DIR/caddy/Caddyfile" \
        "__PANEL_BIND_IP__=$CS2_PANEL_BIND_IP" "__PANEL_HTTP_PORT__=$CS2_PANEL_HTTP_PORT" \
        "__PANEL_HTTPS_PORT__=$CS2_PANEL_HTTPS_PORT" "__PANEL_HOSTNAME__=$CS2_PANEL_HOSTNAME"

    CERT="$CS2_PANEL_DIR/caddy/certs/server.crt"
    KEY="$CS2_PANEL_DIR/caddy/certs/server.key"
    if [ "$FORCE_CERT" -eq 1 ] || [ ! -f "$CERT" ] || [ ! -f "$KEY" ]; then
        log "Генерирую self-signed сертификат для $CS2_PANEL_BIND_IP и $CS2_PANEL_HOSTNAME..."
        openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 3650 \
            -keyout "$KEY" -out "$CERT" \
            -subj "/CN=$CS2_PANEL_HOSTNAME" \
            -addext "subjectAltName=IP:$CS2_PANEL_BIND_IP,IP:127.0.0.1,DNS:$CS2_PANEL_HOSTNAME,DNS:localhost" \
            -addext "basicConstraints=critical,CA:TRUE" \
            -addext "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign" \
            -addext "extendedKeyUsage=serverAuth" >/dev/null 2>&1
    fi
    chmod 0600 "$KEY"
    chmod 0644 "$CERT"
    cp "$CERT" "$CS2_PANEL_DIR/cs2-control-ca.crt"
    chmod 0644 "$CS2_PANEL_DIR/cs2-control-ca.crt"

    log "Собираю и запускаю панель (Docker)..."
    (cd "$CS2_PANEL_DIR" && docker compose up -d --build) || die "Не удалось запустить панель. Логи: cd $CS2_PANEL_DIR && docker compose logs"

    log "Жду готовности панели..."
    panel_up=0
    for _ in $(seq 1 60); do
        code=$(curl -sk -o /dev/null -w '%{http_code}' --max-time 4 "https://$CS2_PANEL_BIND_IP:$CS2_PANEL_HTTPS_PORT/login/" 2>/dev/null || true)
        if [ "$code" = "200" ] || [ "$code" = "302" ]; then panel_up=1; break; fi
        sleep 2
    done
    [ "$panel_up" -eq 1 ] || warn "Панель пока не отвечает по HTTPS. Проверь: cd $CS2_PANEL_DIR && docker compose logs"
    systemctl enable cs2-control-stats-sync.timer >/dev/null 2>&1 || true
    systemctl restart cs2-control-stats-sync.timer >/dev/null 2>&1 || true
fi

# ---------------------------------------------------------------------------
# firewall
# ---------------------------------------------------------------------------
if [ "$ENABLE_UFW" -eq 1 ] && command -v ufw >/dev/null 2>&1; then
    log "Настраиваю ufw..."
    ufw allow 22/tcp >/dev/null 2>&1 || true
    ufw allow "$CS2_SERVER_PORT/tcp" >/dev/null 2>&1 || true
    ufw allow "$CS2_SERVER_PORT/udp" >/dev/null 2>&1 || true
    ufw allow "$CS2_TV_PORT/udp" >/dev/null 2>&1 || true
    ufw allow from "$CS2_LAN_CIDR" to any port "$CS2_PANEL_HTTP_PORT" proto tcp >/dev/null 2>&1 || true
    ufw allow from "$CS2_LAN_CIDR" to any port "$CS2_PANEL_HTTPS_PORT" proto tcp >/dev/null 2>&1 || true
    ufw --force enable >/dev/null 2>&1 || true
fi

# ---------------------------------------------------------------------------
# start CS2 in the selected mode
# ---------------------------------------------------------------------------
if [ "$SKIP_CS2" -eq 0 ] && [ -f "$CS2_SERVER_DIR/game/cs2.sh" ]; then
    systemctl enable "$CS2_SYSTEMD_SERVICE" >/dev/null 2>&1 || true
    log "Запускаю CS2 в режиме $CS2_DEFAULT_MODE (карта $CS2_DEFAULT_MAP)..."
    if ! cs2-mode "$CS2_DEFAULT_MODE"; then
        warn "CS2 не ответил после запуска. Проверь: sudo cs2-control logs service"
    fi
else
    printf '%s\n' "$CS2_DEFAULT_MODE" > "$CONFIG_DIR/current_mode" 2>/dev/null || true
    chmod 0644 "$CONFIG_DIR/current_mode" 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# summary
# ---------------------------------------------------------------------------
cat <<EOF

===================================================================
 CS2 Control v$CS2CTL_VERSION установлен
===================================================================
Панель:          $CS2_PANEL_URL
Первый запуск:   $CS2_PANEL_URL/setup/?token=$PANEL_SETUP_TOKEN
                 (если панель уже настроена — просто войди: $CS2_PANEL_URL/login/)
Сервер:          $CS2_SERVER_IP:$CS2_SERVER_PORT  (пароль: $CS2_SERVER_PASSWORD)
SourceTV:        $CS2_SERVER_IP:$CS2_TV_PORT
Режим / карта:   $(cat "$CONFIG_DIR/current_mode" 2>/dev/null || echo "$CS2_DEFAULT_MODE") / $CS2_DEFAULT_MAP
Сертификат:      $CS2_PANEL_DIR/cs2-control-ca.crt
Конфиги:         $CONFIG_DIR
Логи:            $CS2_LOG_DIR  (установка: install.log, обновления: update.log)
CLI:             sudo cs2-control status | doctor | mode | update | backup | logs

Проверка:        sudo cs2-control doctor
Сброс пароля:    sudo cs2-control admin reset <username>
===================================================================
EOF
