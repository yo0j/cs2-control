from __future__ import annotations

from django.contrib import messages
from django.db import IntegrityError
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from server.audit import client_ip, log_action
from server.models import SiteSettings
from server.throttle import rate_limit_consume

from .forms import TeamForm
from .models import PUBLIC_TEAM_COLORS, Team
from .teams import register_public_team, update_public_team


@require_http_methods(["GET", "POST"])
def register_team(request):
    site = SiteSettings.load()
    form = TeamForm(request.POST or None)
    error = ""
    if request.method == "POST":
        # Honeypot field: real users never see it.
        if (request.POST.get("website") or "").strip():
            return render(request, "competition/register/done.html", {"fake": True})
        if not site.registration_open:
            error = "Регистрация команд временно закрыта администратором."
        else:
            allowed, retry = rate_limit_consume("team_register", client_ip(request), 5, 3600)
            if not allowed:
                minutes = max(1, (retry + 59) // 60)
                error = f"Слишком много попыток регистрации с этого IP. Попробуйте через {minutes} мин."
            elif form.is_valid():
                try:
                    team, token = register_public_team(form.cleaned_data)
                except IntegrityError:
                    form.add_error(None, "Команда с таким названием или тегом уже существует. Обновите страницу и попробуйте снова.")
                else:
                    log_action(
                        request,
                        "team.register",
                        target=team.name[:160],
                        detail=f"tag={team.tag}; members={team.members.count()}; contact={team.contact[:80]}",
                        success=True,
                    )
                    messages.success(
                        request,
                        "Заявка отправлена на модерацию. Сохраните секретную ссылку — по ней можно следить за статусом и редактировать состав.",
                    )
                    return redirect(reverse("register_cabinet", kwargs={"token": token}) + "?created=1")
    context = {
        "form": form,
        "rows": form.roster_rows(),
        "palette": PUBLIC_TEAM_COLORS,
        "registration_open": site.registration_open,
        "error": error,
        "nav_active": "register",
    }
    return render(request, "competition/register/form.html", context)


@require_http_methods(["GET", "POST"])
def register_cabinet(request, token: str):
    token = (token or "").strip()
    team = Team.objects.prefetch_related("members").filter(access_token_hash=Team.token_hash(token)).first() if token else None
    if team is None:
        raise Http404("Заявка не найдена")
    can_edit = team.status in (Team.Status.PENDING, Team.Status.REJECTED)
    form = None
    rows = []
    if request.method == "POST":
        if not can_edit:
            messages.error(request, "После одобрения состав и данные команды меняет только администратор.")
            return redirect("register_cabinet", token=token)
        allowed, retry = rate_limit_consume("team_edit", client_ip(request), 30, 3600)
        if not allowed:
            minutes = max(1, (retry + 59) // 60)
            messages.error(request, f"Слишком много изменений. Попробуйте через {minutes} мин.")
            return redirect("register_cabinet", token=token)
        form = TeamForm(request.POST, instance=team)
        if form.is_valid():
            try:
                update_public_team(team, form.cleaned_data)
            except IntegrityError:
                form.add_error(None, "Команда с таким названием или тегом уже существует.")
            else:
                log_action(
                    request,
                    "team.update",
                    target=team.name[:160],
                    detail=f"status={team.status}; members={team.members.count()}",
                    success=True,
                )
                messages.success(request, "Изменения сохранены и отправлены на модерацию.")
                return redirect("register_cabinet", token=token)
    if form is None and can_edit:
        form = TeamForm(instance=team)
    if form is not None:
        rows = form.roster_rows()
    context = {
        "team": team,
        "token": token,
        "can_edit": can_edit,
        "form": form,
        "rows": rows,
        "palette": PUBLIC_TEAM_COLORS,
        "members": list(team.members.all()),
        "created": request.GET.get("created") == "1",
        "cabinet_url": request.build_absolute_uri(reverse("register_cabinet", kwargs={"token": token})),
        "nav_active": "register",
    }
    return render(request, "competition/register/cabinet.html", context)
