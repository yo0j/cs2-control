from __future__ import annotations

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from . import services
from .audit import log_action, mask_secrets
from .models import AuditLog, SiteSettings
from .services import A2SError, HelperError


@login_required
@permission_required("server.view_dashboard", raise_exception=True)
def dashboard(request):
    status = services.collect_status()
    audit_recent = None
    if request.user.has_perm("server.view_audit"):
        audit_recent = list(AuditLog.objects.select_related("user")[:6])
    return render(
        request,
        "server/dashboard.html",
        {
            "status": status,
            "modes": services.MODES,
            "audit_recent": audit_recent,
        },
    )


@login_required
@permission_required("server.view_dashboard", raise_exception=True)
@require_GET
def api_status(request):
    return JsonResponse(services.collect_status())


@login_required
@permission_required("server.switch_mode", raise_exception=True)
@require_POST
def switch_mode(request):
    mode = (request.POST.get("mode") or "").strip()
    if mode not in services.MODE_KEYS:
        messages.error(request, "Неизвестный режим.")
        return redirect("dashboard")
    try:
        result = services.switch_mode(mode)
    except HelperError as exc:
        log_action(request, "mode.switch", target=mode, detail=str(exc), success=False)
        messages.error(request, f"Не удалось переключить режим: {exc}")
    else:
        output = str(result.get("output") or "")
        log_action(request, "mode.switch", target=mode, detail=output[:1000], success=True)
        messages.success(request, f"Режим переключён: {mode}. Сервер перезапущен.")
    return redirect("dashboard")


QUICK_COMMANDS = [
    ("status", "Статус"),
    ("meta list", "Metamod"),
    ("css_plugins list", "Плагины CSSharp"),
    ("bot_kick", "Убрать ботов"),
    ("css_prac", "Войти в прак"),
    ("css_endmatch", "Завершить матч"),
    ("mp_warmup_start", "Включить варм"),
    ("mp_warmup_end", "Выключить варм"),
]


@login_required
@permission_required("server.use_rcon", raise_exception=True)
def rcon_view(request):
    command = ""
    output = None
    error = None
    if request.method == "POST":
        command = (request.POST.get("command") or "").strip()
        if not command:
            error = "Введите команду."
        else:
            try:
                output = services.run_rcon(command)
            except HelperError as exc:
                error = str(exc)
                log_action(request, "rcon.command", target=command[:160], detail=mask_secrets(command), success=False)
            else:
                log_action(
                    request,
                    "rcon.command",
                    target=command[:160],
                    detail=mask_secrets(command),
                    success=True,
                )
    return render(
        request,
        "server/rcon.html",
        {
            "command": command,
            "output": output,
            "error": error,
            "quick_commands": QUICK_COMMANDS,
        },
    )


@login_required
@permission_required("server.manage_players", raise_exception=True)
@require_POST
def players_action(request):
    action = (request.POST.get("action") or "").strip()
    command = ""
    target = ""
    if action == "say":
        text = " ".join((request.POST.get("message") or "").split())
        if not text:
            messages.error(request, "Текст объявления пуст.")
            return redirect("dashboard")
        text = text[:200]
        command = f"say {text}"
        target = "chat"
    elif action == "kick":
        userid = (request.POST.get("userid") or "").strip()
        if not userid.isdigit():
            messages.error(request, "Некорректный ID игрока.")
            return redirect("dashboard")
        command = f"kickid {userid}"
        target = f"userid:{userid}"
    elif action == "ban":
        userid = (request.POST.get("userid") or "").strip()
        if not userid.isdigit():
            messages.error(request, "Некорректный ID игрока.")
            return redirect("dashboard")
        command = f"banid 0 {userid}"
        target = f"userid:{userid}"
    else:
        messages.error(request, "Неизвестное действие.")
        return redirect("dashboard")

    try:
        services.run_rcon(command)
    except HelperError as exc:
        log_action(request, f"players.{action}", target=target, detail=str(exc), success=False)
        messages.error(request, f"Не удалось выполнить действие: {exc}")
    else:
        log_action(request, f"players.{action}", target=target, detail=mask_secrets(command), success=True)
        labels = {"say": "Объявление отправлено в чат.", "kick": "Игрок кикнут.", "ban": "Игрок забанен."}
        messages.success(request, labels.get(action, "Готово."))
    return redirect("dashboard")


@login_required
@permission_required("server.view_lineups", raise_exception=True)
def lineups_view(request):
    all_items = services.load_lineups()
    maps = sorted({item["map"] for item in all_items if item["map"]})
    types = sorted({item["type"] for item in all_items if item["type"]})
    type_options = [{"value": t, "label": services.TYPE_LABELS.get(t, t)} for t in types]

    q = (request.GET.get("q") or "").strip()
    map_filter = (request.GET.get("map") or "").strip()
    type_filter = (request.GET.get("type") or "").strip()
    source_filter = (request.GET.get("source") or "").strip()

    items = all_items
    if map_filter:
        items = [i for i in items if i["map"] == map_filter]
    if type_filter:
        items = [i for i in items if i["type"] == type_filter]
    if source_filter:
        items = [i for i in items if i["source"] == source_filter]
    if q:
        needle = q.lower()
        items = [
            i
            for i in items
            if needle in i["name"].lower()
            or needle in i["description"].lower()
            or needle in i["map"].lower()
        ]
    items = sorted(items, key=lambda i: (i["map"], i["name"].lower()))

    context = {
        "items": items,
        "total": len(all_items),
        "maps": maps,
        "type_options": type_options,
        "filters": {"q": q, "map": map_filter, "type": type_filter, "source": source_filter},
        "sources": [("nadelauncher", "NadeLauncher"), ("matchzy", "MatchZy")],
    }
    return render(request, "server/lineups.html", context)


@login_required
@permission_required("server.view_logs", raise_exception=True)
def logs_view(request):
    source = (request.GET.get("source") or "journal").strip()
    if source not in ("journal", "update"):
        source = "journal"
    try:
        lines = int(request.GET.get("lines") or 200)
    except (TypeError, ValueError):
        lines = 200
    lines = max(100, min(500, lines))
    text = ""
    error = None
    try:
        text = services.get_logs(source, lines)
    except HelperError as exc:
        error = str(exc)
    return render(
        request,
        "server/logs.html",
        {"source": source, "lines": lines, "line_options": [100, 200, 500], "text": text, "error": error},
    )


@login_required
@permission_required("server.view_demos", raise_exception=True)
def demos_view(request):
    items = services.list_files(settings.CS2_DEMOS_DIR, (".dem", ".dem.gz"))
    return render(request, "server/demos.html", {"items": items})


@login_required
@permission_required("server.view_demos", raise_exception=True)
def download_demo(request, filename: str):
    path = services.safe_file_path(settings.CS2_DEMOS_DIR, filename)
    if path is None:
        raise Http404("Демка не найдена")
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


@login_required
@permission_required("server.view_backups", raise_exception=True)
def backups_view(request):
    items = services.list_files(settings.CS2_BACKUPS_DIR, (".tar.gz", ".tgz", ".zip"))
    return render(request, "server/backups.html", {"items": items})


@login_required
@permission_required("server.view_backups", raise_exception=True)
def download_backup(request, filename: str):
    path = services.safe_file_path(settings.CS2_BACKUPS_DIR, filename)
    if path is None:
        raise Http404("Бэкап не найден")
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


@login_required
@permission_required("server.view_audit", raise_exception=True)
def audit_view(request):
    entries = list(AuditLog.objects.select_related("user")[:300])
    return render(request, "server/audit.html", {"entries": entries})


# ---------------------------------------------------------------------------
# settings: map, scrim rules, bots
# ---------------------------------------------------------------------------

DIFFICULTY_CHOICES = [
    (0, "Легко"),
    (1, "Обычно"),
    (2, "Сложно"),
    (3, "Эксперт"),
]
MODE_LABEL_BY_KEY = {mode["key"]: mode["label"] for mode in services.MODES}
DEFAULT_SCRIM_SETTINGS = {
    "knife_round": True,
    "playout": True,
    "ready_required": 10,
    "damage_report": True,
}


@login_required
@permission_required("server.manage_settings", raise_exception=True)
def settings_view(request):
    status = services.collect_status()
    error = None
    overview = {
        "maps": [],
        "current_mode": status.get("mode", "unknown"),
        "mode_maps": {},
        "scrim": dict(DEFAULT_SCRIM_SETTINGS),
        "bots": {mode: {"bot_quota": 0, "bot_difficulty": 1} for mode in services.VANILLA_MODE_KEYS},
    }
    try:
        overview = services.settings_overview()
    except HelperError as exc:
        error = str(exc)

    current_mode = overview.get("current_mode") or status.get("mode") or "unknown"
    current_map = (status.get("server") or {}).get("map") or overview.get("mode_maps", {}).get(current_mode, "")

    vanilla_modes = []
    for mode in services.MODES:
        if mode["key"] not in services.VANILLA_MODE_KEYS:
            continue
        item = dict(mode)
        item["bots"] = overview.get("bots", {}).get(mode["key"], {"bot_quota": 0, "bot_difficulty": 1})
        item["is_current"] = mode["key"] == current_mode
        item["map"] = overview.get("mode_maps", {}).get(mode["key"], "")
        vanilla_modes.append(item)

    context = {
        "status": status,
        "overview": overview,
        "error": error,
        "current_mode": current_mode,
        "current_mode_label": MODE_LABEL_BY_KEY.get(current_mode, current_mode),
        "current_map": current_map,
        "maps": overview.get("maps", []),
        "scrim": overview.get("scrim", dict(DEFAULT_SCRIM_SETTINGS)),
        "vanilla_modes": vanilla_modes,
        "difficulty_choices": DIFFICULTY_CHOICES,
        "site_settings": SiteSettings.load(),
    }
    return render(request, "server/settings.html", context)


@login_required
@permission_required("server.manage_settings", raise_exception=True)
@require_POST
def settings_security(request):
    site = SiteSettings.load()
    before = f"require_2fa_admins={site.require_2fa_admins}; registration_open={site.registration_open}"
    site.require_2fa_admins = (request.POST.get("require_2fa_admins") or "").lower() in {"on", "1", "true", "yes"}
    site.registration_open = (request.POST.get("registration_open") or "").lower() in {"on", "1", "true", "yes"}
    site.save()
    after = f"require_2fa_admins={site.require_2fa_admins}; registration_open={site.registration_open}"
    log_action(request, "settings.security", target="security", detail=f"{before} -> {after}", success=True)
    messages.success(request, "Настройки безопасности и регистрации сохранены.")
    return redirect("settings_view")


@login_required
@permission_required("server.manage_settings", raise_exception=True)
@require_POST
def settings_map(request):
    map_name = (request.POST.get("map") or "").strip()
    if not map_name:
        messages.error(request, "Выберите карту.")
        return redirect("settings_view")
    try:
        result = services.set_map(map_name)
    except HelperError as exc:
        log_action(request, "settings.map", target=map_name, detail=str(exc), success=False)
        messages.error(request, f"Не удалось сменить карту: {exc}")
    else:
        mode = str(result.get("mode") or "unknown")
        applied_live = bool(result.get("applied_live"))
        service_active = bool(result.get("service_active", True))
        live_error = str(result.get("live_error") or "").strip()
        output = str(result.get("output") or "")
        detail = f"applied_live={applied_live}; service_active={service_active}"
        if live_error:
            detail += f"; live_error={live_error}"
        if output:
            detail += f"; output={output[:500]}"
        log_action(
            request,
            "settings.map",
            target=f"{mode}:{map_name}",
            detail=detail[:1000],
            success=True,
        )
        label = MODE_LABEL_BY_KEY.get(mode, mode)
        if applied_live:
            messages.success(request, f"Карта изменена на {map_name} (режим «{label}») без перезапуска сервера.")
        elif service_active:
            suffix = f": {live_error}" if live_error else ""
            messages.warning(
                request,
                f"Карта {map_name} сохранена для режима «{label}», но применить сразу не удалось{suffix}. "
                "Она применится при следующем запуске сервера.",
            )
        else:
            messages.success(
                request,
                f"Карта {map_name} сохранена для режима «{label}». Сервер сейчас остановлен — карта применится при следующем запуске.",
            )
    return redirect("settings_view")


@login_required
@permission_required("server.manage_settings", raise_exception=True)
@require_POST
def settings_scrim(request):
    knife = (request.POST.get("knife_round") or "").lower() in {"on", "1", "true", "yes"}
    playout = (request.POST.get("playout") or "").lower() in {"on", "1", "true", "yes"}
    damage = (request.POST.get("damage_report") or "").lower() in {"on", "1", "true", "yes"}
    try:
        ready = int((request.POST.get("ready_required") or "").strip())
    except (TypeError, ValueError):
        messages.error(request, "Минимум готовых игроков должен быть числом от 1 до 30.")
        return redirect("settings_view")

    try:
        result = services.set_scrim_settings(knife, playout, ready, damage)
    except HelperError as exc:
        log_action(request, "settings.scrim", target="scrim", detail=str(exc), success=False)
        messages.error(request, f"Не удалось сохранить настройки скрима: {exc}")
    else:
        applied_live = bool(result.get("applied_live"))
        pending_next = bool(result.get("pending_next_match"))
        service_active = bool(result.get("service_active", True))
        live_error = str(result.get("live_error") or "").strip()
        current_mode = str(result.get("current_mode") or "")
        output = str(result.get("output") or "")
        detail = (
            f"knife_round={knife}; playout={playout}; ready_required={ready}; "
            f"damage_report={damage}; current_mode={current_mode}; applied_live={applied_live}; "
            f"pending_next_match={pending_next}; service_active={service_active}"
        )
        if live_error:
            detail += f"; live_error={live_error}"
        if output:
            detail += f"; output={output[:500]}"
        log_action(request, "settings.scrim", target="scrim", detail=detail[:1500], success=True)
        if applied_live:
            messages.success(request, "Настройки скрима сохранены и применены без перезапуска сервера.")
        elif pending_next:
            messages.success(
                request,
                "Настройки скрима сохранены. Сейчас идёт матч — новые правила применятся к следующему матчу без перезапуска сервера.",
            )
        elif current_mode in ("scrim", "wingman"):
            if not service_active:
                messages.success(
                    request,
                    "Настройки скрима сохранены. Сервер сейчас остановлен — они применятся при следующем запуске.",
                )
            else:
                suffix = f": {live_error}" if live_error else ""
                messages.warning(
                    request,
                    f"Настройки скрима сохранены, но применить сразу не удалось{suffix}. "
                    "Они применятся при следующем запуске или матче.",
                )
        else:
            messages.success(
                request,
                "Настройки скрима сохранены. Они применятся при следующем запуске скрима (сейчас активен другой режим).",
            )
    return redirect("settings_view")


@login_required
@permission_required("server.manage_settings", raise_exception=True)
@require_POST
def settings_bots(request):
    mode = (request.POST.get("mode") or "").strip()
    try:
        quota = int((request.POST.get("bot_quota") or "").strip())
        difficulty = int((request.POST.get("bot_difficulty") or "").strip())
    except (TypeError, ValueError):
        messages.error(request, "Некорректные значения количества или сложности ботов.")
        return redirect("settings_view")

    try:
        result = services.set_bot_settings(mode, quota, difficulty)
    except HelperError as exc:
        log_action(request, "settings.bots", target=mode, detail=str(exc), success=False)
        messages.error(request, f"Не удалось сохранить настройки ботов: {exc}")
    else:
        applied_live = bool(result.get("applied_live"))
        service_active = bool(result.get("service_active", True))
        live_error = str(result.get("live_error") or "").strip()
        current_mode = str(result.get("current_mode") or "")
        output = str(result.get("output") or "")
        detail = (
            f"bot_quota={quota}; bot_difficulty={difficulty}; current_mode={current_mode}; "
            f"applied_live={applied_live}; service_active={service_active}"
        )
        if live_error:
            detail += f"; live_error={live_error}"
        if output:
            detail += f"; output={output[:500]}"
        log_action(request, "settings.bots", target=mode, detail=detail[:1000], success=True)
        label = MODE_LABEL_BY_KEY.get(mode, mode)
        if current_mode == mode:
            if applied_live:
                messages.success(
                    request,
                    f"Настройки ботов для «{label}» сохранены и применены без перезапуска сервера.",
                )
            elif not service_active:
                messages.success(
                    request,
                    f"Настройки ботов для «{label}» сохранены. Сервер сейчас остановлен — они применятся при следующем запуске.",
                )
            else:
                suffix = f": {live_error}" if live_error else ""
                messages.warning(
                    request,
                    f"Настройки ботов для «{label}» сохранены, но применить сразу не удалось{suffix}. "
                    "Они применятся при следующем запуске режима.",
                )
        else:
            messages.success(
                request,
                f"Настройки ботов для «{label}» сохранены. Они применятся при следующем переключении в этот режим.",
            )
    return redirect("settings_view")
