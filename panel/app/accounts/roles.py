from __future__ import annotations

ROLE_CHOICES = [
    ("admin", "Администратор"),
    ("operator", "Оператор"),
    ("viewer", "Наблюдатель"),
    ("custom", "Настраиваемый"),
]

ROLE_LABELS = dict(ROLE_CHOICES)

# (codename on server app, label, description)
PERMISSIONS = [
    ("view_dashboard", "Просмотр дашборда", "Статус сервера, игроки, метрики, плагины"),
    ("switch_mode", "Переключение режимов", "Practice / scrim / wingman / competitive / casual / deathmatch"),
    ("use_rcon", "RCON-консоль", "Разрешённые серверные команды из панели"),
    ("manage_players", "Управление игроками", "Кик, бан и объявления в чат"),
    ("view_lineups", "Каталог раскаток", "Сохранённые раскидки NadeLauncher и MatchZy"),
    ("view_logs", "Логи сервера", "Журнал сервиса и лог обновлений"),
    ("view_demos", "Демки", "Список и скачивание записанных демок"),
    ("view_backups", "Бэкапы", "Список и скачивание архивов конфигов"),
    ("view_audit", "Журнал действий", "Кто, что и когда делал в панели"),
    ("manage_users", "Пользователи и права", "Создание пользователей и выдача прав"),
    ("manage_settings", "Настройки сервера", "Карта, правила скрима, боты и безопасность"),
    ("view_stats", "Статистика соревнований", "Команды, игроки, матчи и таблицы в панели"),
    ("start_scrim", "Запуск скримов", "Выбор команд/микса и запуск матча в MatchZy"),
    ("manage_competition", "Модерация соревнований", "Заявки команд, сезоны, правка матчей"),
]

PERMISSION_CODENAMES = [p[0] for p in PERMISSIONS]
PERMISSION_LABELS = {p[0]: p[1] for p in PERMISSIONS}
PERMISSION_DESCRIPTIONS = {p[0]: p[2] for p in PERMISSIONS}

# manage_settings is intentionally Admin-only by default. It can still be
# granted to Operator/Custom users or any individual user via the checkboxes.

ROLE_PERMISSIONS = {
    "admin": list(PERMISSION_CODENAMES),
    "operator": [
        "view_dashboard",
        "switch_mode",
        "use_rcon",
        "manage_players",
        "view_lineups",
        "view_logs",
        "view_demos",
        "view_backups",
        "view_audit",
        "view_stats",
        "start_scrim",
    ],
    "viewer": [
        "view_dashboard",
        "view_lineups",
        "view_logs",
        "view_demos",
        "view_backups",
        "view_stats",
    ],
    "custom": [],
}


def permissions_for_role(role: str) -> list[str]:
    return list(ROLE_PERMISSIONS.get(role, []))


def set_user_permissions(user, codenames) -> None:
    from django.contrib.auth.models import Permission

    wanted = set(codenames or [])
    perms = Permission.objects.filter(content_type__app_label="server", codename__in=wanted)
    user.user_permissions.set(perms)


def get_user_permission_codenames(user) -> list[str]:
    if user.is_superuser:
        return list(PERMISSION_CODENAMES)
    return list(
        user.user_permissions.filter(content_type__app_label="server").values_list("codename", flat=True)
    )
