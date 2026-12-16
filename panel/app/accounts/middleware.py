from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse


class ForcePasswordChangeMiddleware:
    """Force users with a temporary password to change it before using the panel."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.allowed_prefixes = (
            "/account/password/",
            "/logout/",
            "/static/",
        )

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            user is not None
            and user.is_authenticated
            and getattr(user, "must_change_password", False)
            and not any(request.path.startswith(p) for p in self.allowed_prefixes)
        ):
            return redirect(reverse("password_change"))
        return self.get_response(request)


class TwoFactorEnforcementMiddleware:
    """When enabled in settings, admins/operators must enable TOTP before continuing."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.allowed_prefixes = (
            "/account/totp/",
            "/logout/",
            "/static/",
        )

    def _requires_2fa(self, user) -> bool:
        if user is None or not user.is_authenticated:
            return False
        if getattr(user, "must_change_password", False):
            return False
        if getattr(user, "totp_active", False):
            return False
        if getattr(user, "is_superuser", False) or getattr(user, "role", "") in ("admin", "operator"):
            from server.models import SiteSettings

            try:
                return bool(SiteSettings.load().require_2fa_admins)
            except Exception:
                return False
        return False

    def __call__(self, request):
        user = getattr(request, "user", None)
        if (
            self._requires_2fa(user)
            and not any(request.path.startswith(p) for p in self.allowed_prefixes)
        ):
            messages.warning(
                request,
                "Включено обязательное требование 2FA для администраторов и операторов. "
                "Подключите приложение-аутентификатор, чтобы продолжить.",
            )
            return redirect(reverse("totp"))
        return self.get_response(request)
