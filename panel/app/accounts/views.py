from __future__ import annotations

import hmac
import json
from datetime import timedelta

import pyotp
import segno
from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth import (
    authenticate,
    get_user_model,
    login as auth_login,
    logout as auth_logout,
    update_session_auth_hash,
)
from django.contrib.auth.decorators import login_required, permission_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from server.audit import log_action, client_ip
from server.throttle import rate_limit_reset, rate_limit_status, rate_limit_record

from .forms import (
    PanelPasswordChangeForm,
    SetupForm,
    TOTPCodeForm,
    UserCreateForm,
    UserEditForm,
)
from .roles import (
    PERMISSION_CODENAMES,
    PERMISSIONS,
    ROLE_CHOICES,
    get_user_permission_codenames,
    permissions_for_role,
    set_user_permissions,
)

User = get_user_model()

MAX_FAILED_ATTEMPTS = 5
LOCK_MINUTES = 5
LOGIN_IP_LIMIT = 15
LOGIN_IP_WINDOW_SECONDS = 600


def _safe_next(request, candidate: str | None) -> str:
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return reverse("dashboard")


def _clear_pre_otp(request) -> None:
    for key in ("pre_otp_user_id", "pre_otp_next", "pre_otp_attempts"):
        request.session.pop(key, None)


def setup_view(request):
    if User.objects.exists():
        messages.info(request, "Панель уже настроена. Войдите в систему.")
        return redirect("login")
    if not django_settings.PANEL_SETUP_TOKEN:
        return render(request, "accounts/setup.html", {"disabled": True, "form": None, "error": None})

    token_from_url = request.GET.get("token", "")
    initial = {"token": token_from_url} if token_from_url else {}
    form = SetupForm(request.POST or None, initial=initial)
    error = None
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        if not hmac.compare_digest(cd["token"], django_settings.PANEL_SETUP_TOKEN):
            error = "Неверный токен установки."
        else:
            user = User(username=cd["username"], role="admin", is_staff=True, is_superuser=True)
            user.set_password(cd["password"])
            user.save()
            set_user_permissions(user, PERMISSION_CODENAMES)
            auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            log_action(request, "setup.complete", target=user.username, detail="Создан первый администратор")
            messages.success(request, "Панель настроена. Добро пожаловать!")
            return redirect("dashboard")
    return render(
        request,
        "accounts/setup.html",
        {"form": form, "error": error, "disabled": False, "token_from_url": token_from_url},
    )


def login_view(request):
    if not User.objects.exists() and django_settings.PANEL_SETUP_TOKEN:
        return redirect("setup")
    if request.user.is_authenticated:
        if request.user.must_change_password:
            return redirect("password_change")
        return redirect("dashboard")

    error = None
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    username = ""
    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        ip = client_ip(request)
        allowed, retry_after = rate_limit_status("login_fail", ip, LOGIN_IP_LIMIT, LOGIN_IP_WINDOW_SECONDS)
        if not allowed:
            minutes = max(1, (retry_after + 59) // 60)
            error = f"Слишком много неудачных попыток входа с этого IP. Попробуйте через {minutes} мин."
        else:
            candidate = User.objects.filter(username__iexact=username).first()
            now = timezone.now()
            if candidate and candidate.locked_until and candidate.locked_until > now:
                remaining = int((candidate.locked_until - now).total_seconds() // 60) + 1
                error = f"Слишком много попыток входа. Попробуйте через {remaining} мин."
            else:
                user = authenticate(
                    request,
                    username=candidate.username if candidate else username,
                    password=password,
                )
                if user is None:
                    rate_limit_record("login_fail", ip, LOGIN_IP_WINDOW_SECONDS)
                    if candidate:
                        candidate.failed_login_count += 1
                        if candidate.failed_login_count >= MAX_FAILED_ATTEMPTS:
                            candidate.failed_login_count = 0
                            candidate.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                            error = f"Слишком много попыток входа. Вход заблокирован на {LOCK_MINUTES} минут."
                        else:
                            error = "Неверный логин или пароль."
                        candidate.save(update_fields=["failed_login_count", "locked_until"])
                    else:
                        error = "Неверный логин или пароль."
                else:
                    rate_limit_reset("login_fail", ip)
                    user.failed_login_count = 0
                    user.locked_until = None
                    user.save(update_fields=["failed_login_count", "locked_until"])
                    if user.totp_active:
                        request.session["pre_otp_user_id"] = user.pk
                        request.session["pre_otp_next"] = next_url
                        request.session["pre_otp_attempts"] = 0
                        return redirect("otp_verify")
                    auth_login(request, user)
                    log_action(request, "auth.login", target=user.username, detail="Вход по паролю")
                    if user.must_change_password:
                        return redirect("password_change")
                    return redirect(_safe_next(request, next_url))

    return render(
        request,
        "accounts/login.html",
        {"error": error, "next": next_url, "username": username},
    )


def otp_verify_view(request):
    user_id = request.session.get("pre_otp_user_id")
    if not user_id:
        return redirect("login")
    user = User.objects.filter(pk=user_id, is_active=True).first()
    if user is None or not user.totp_active:
        _clear_pre_otp(request)
        return redirect("login")

    error = None
    if request.method == "POST":
        code = "".join((request.POST.get("code") or "").split())
        if code.isdigit() and pyotp.TOTP(user.totp_secret).verify(code, valid_window=1):
            next_url = request.session.get("pre_otp_next") or ""
            _clear_pre_otp(request)
            rate_limit_reset("login_fail", client_ip(request))
            user.failed_login_count = 0
            user.locked_until = None
            user.save(update_fields=["failed_login_count", "locked_until"])
            auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            log_action(request, "auth.login", target=user.username, detail="Вход с 2FA")
            if user.must_change_password:
                return redirect("password_change")
            return redirect(_safe_next(request, next_url))

        attempts = int(request.session.get("pre_otp_attempts") or 0) + 1
        request.session["pre_otp_attempts"] = attempts
        if attempts >= MAX_FAILED_ATTEMPTS:
            _clear_pre_otp(request)
            messages.error(request, "Слишком много неверных кодов. Войдите заново.")
            return redirect("login")
        error = "Неверный код. Попробуйте ещё раз."

    return render(
        request,
        "accounts/otp_verify.html",
        {"error": error, "username": user.username},
    )


@login_required
@require_POST
def logout_view(request):
    log_action(request, "auth.logout", target=request.user.username, detail="Выход из панели")
    auth_logout(request)
    messages.info(request, "Вы вышли из панели.")
    return redirect("login")


@login_required
def password_change_view(request):
    form = PanelPasswordChangeForm(user=request.user, data=request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        user.must_change_password = False
        user.save(update_fields=["must_change_password"])
        update_session_auth_hash(request, user)
        log_action(request, "auth.password_change", target=user.username, detail="Пароль изменён")
        messages.success(request, "Пароль изменён.")
        return redirect("dashboard")
    return render(
        request,
        "accounts/password_change.html",
        {"form": form, "forced": request.user.must_change_password},
    )


def _qr_svg(uri: str) -> str:
    qr = segno.make(uri)
    return qr.svg_inline(scale=4, border=3, dark="#0b0e13", light="#ffffff")


@login_required
def totp_view(request):
    user = request.user
    if request.method == "POST":
        action = request.POST.get("action")
        code = "".join((request.POST.get("code") or "").split())
        if action == "enable":
            form = TOTPCodeForm({"code": code})
            if not form.is_valid():
                messages.error(request, "Введите 6-значный код из приложения.")
            elif pyotp.TOTP(user.totp_secret).verify(form.cleaned_data["code"], valid_window=1):
                user.totp_enabled = True
                user.save(update_fields=["totp_enabled"])
                log_action(request, "auth.totp_enable", target=user.username, detail="2FA включена")
                messages.success(request, "Двухфакторная аутентификация включена.")
                return redirect("totp")
            else:
                messages.error(request, "Неверный код. Проверьте время на устройстве и попробуйте снова.")
        elif action == "disable":
            form = TOTPCodeForm({"code": code})
            if not form.is_valid():
                messages.error(request, "Введите 6-значный код из приложения.")
            elif pyotp.TOTP(user.totp_secret).verify(form.cleaned_data["code"], valid_window=1):
                user.totp_enabled = False
                user.totp_secret = ""
                user.save(update_fields=["totp_enabled", "totp_secret"])
                log_action(request, "auth.totp_disable", target=user.username, detail="2FA отключена")
                messages.success(request, "Двухфакторная аутентификация отключена.")
                return redirect("totp")
            else:
                messages.error(request, "Неверный код.")
        elif action == "reset" and not user.totp_enabled:
            user.totp_secret = pyotp.random_base32()
            user.save(update_fields=["totp_secret"])
            return redirect("totp")

    if not user.totp_enabled and not user.totp_secret:
        user.totp_secret = pyotp.random_base32()
        user.save(update_fields=["totp_secret"])

    qr_svg = ""
    provisioning_uri = ""
    if not user.totp_enabled and user.totp_secret:
        provisioning_uri = pyotp.TOTP(user.totp_secret).provisioning_uri(
            name=f"{user.username}@strongsrv", issuer_name="CS2 Panel"
        )
        qr_svg = _qr_svg(provisioning_uri)

    return render(
        request,
        "accounts/profile.html",
        {
            "qr_svg": qr_svg,
            "secret": user.totp_secret if not user.totp_enabled else "",
            "provisioning_uri": provisioning_uri,
            "totp_enabled": user.totp_enabled,
            "code_form": TOTPCodeForm(),
        },
    )


def _permission_options(form) -> list[dict]:
    if form.is_bound:
        selected = set(form.data.getlist("permissions"))
    else:
        selected = set(form.initial.get("permissions") or [])
    return [
        {
            "codename": codename,
            "label": label,
            "description": description,
            "checked": codename in selected,
        }
        for codename, label, description in PERMISSIONS
    ]


def _permission_context() -> dict:
    return {
        "role_choices": ROLE_CHOICES,
        "role_presets": {role: permissions_for_role(role) for role in ("admin", "operator", "viewer")},
    }


@login_required
@permission_required("server.manage_users", raise_exception=True)
def users_list(request):
    users = User.objects.order_by("-is_superuser", "username")
    return render(request, "accounts/users.html", {"users": users})


@login_required
@permission_required("server.manage_users", raise_exception=True)
def user_create(request):
    form = UserCreateForm(request.POST or None)
    if not form.is_bound:
        form.initial.setdefault("role", "viewer")
        form.initial.setdefault("permissions", permissions_for_role("viewer"))
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        role = cd["role"] if cd["role"] != "custom" else "custom"
        user = User(
            username=cd["username"],
            first_name=cd.get("first_name", ""),
            last_name=cd.get("last_name", ""),
            email=cd.get("email", ""),
            role=role,
            must_change_password=True,
        )
        user.set_password(cd["password"])
        user.save()
        set_user_permissions(user, cd["effective_permissions"])
        log_action(
            request,
            "users.create",
            target=user.username,
            detail=f"role={user.role}; perms={','.join(sorted(cd['effective_permissions']))}",
        )
        messages.success(
            request,
            f"Пользователь «{user.username}» создан. Временный пароль: {cd['password']}",
        )
        return redirect("users_list")

    context = {
        "form": form,
        "permission_items": _permission_options(form),
        "mode": "create",
        "title": "Новый пользователь",
    }
    context.update(_permission_context())
    return render(request, "accounts/user_form.html", context)


@login_required
@permission_required("server.manage_users", raise_exception=True)
def user_edit(request, pk: int):
    target = get_object_or_404(User, pk=pk)
    if target.is_superuser and not request.user.is_superuser:
        messages.error(request, "Только суперпользователь может редактировать суперпользователя.")
        return redirect("users_list")

    form = UserEditForm(request.POST or None, target_user=target, actor=request.user)
    if request.method == "POST" and form.is_valid():
        cd = form.cleaned_data
        target.first_name = cd.get("first_name", "")
        target.last_name = cd.get("last_name", "")
        target.email = cd.get("email", "")
        if target.is_superuser:
            target.role = "admin"
            target.is_active = True
        else:
            target.role = cd["effective_role"]
            target.is_active = cd["is_active"]
        password_changed = False
        if cd.get("new_password"):
            target.set_password(cd["new_password"])
            target.must_change_password = True
            password_changed = True
        if cd.get("reset_totp"):
            target.totp_enabled = False
            target.totp_secret = ""
        target.save()
        effective_permissions = (
            list(PERMISSION_CODENAMES) if target.is_superuser else cd["effective_permissions"]
        )
        set_user_permissions(target, effective_permissions)
        if target.pk == request.user.pk and password_changed:
            update_session_auth_hash(request, target)
        log_action(
            request,
            "users.update",
            target=target.username,
            detail=(
                f"role={target.role}; active={target.is_active}; "
                f"password_reset={password_changed}; totp_reset={bool(cd.get('reset_totp'))}; "
                f"perms={','.join(sorted(effective_permissions))}"
            ),
        )
        if password_changed and cd.get("new_password"):
            messages.success(
                request,
                f"Пользователь «{target.username}» обновлён. Новый временный пароль: {cd['new_password']}",
            )
        else:
            messages.success(request, "Пользователь обновлён.")
        return redirect("users_list")

    context = {
        "form": form,
        "permission_items": _permission_options(form),
        "target_user": target,
        "mode": "edit",
        "title": f"Пользователь: {target.username}",
    }
    context.update(_permission_context())
    return render(request, "accounts/user_form.html", context)
