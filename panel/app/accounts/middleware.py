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
