from __future__ import annotations

import re

SECRET_RE = re.compile(r"(?i)\b(sv_password|rcon_password)\s+\S+")


def mask_secrets(text: str) -> str:
    return SECRET_RE.sub(r"\1 ***", text or "")


def client_ip(request) -> str:
    if request is None:
        return ""
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.META.get("REMOTE_ADDR") or "")[:64]


def log_action(request, action: str, target: str = "", detail: str = "", success: bool = True) -> None:
    from .models import AuditLog

    try:
        user = getattr(request, "user", None)
        if user is not None and not getattr(user, "is_authenticated", False):
            user = None
        AuditLog.objects.create(
            user=user,
            action=action[:64],
            target=(target or "")[:160],
            detail=(detail or "")[:4000],
            success=bool(success),
            ip=client_ip(request),
        )
    except Exception:
        # Auditing must never break the user action.
        pass
