from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import RateLimitBucket


def _client_key(scope: str, ip: str) -> str:
    return f"{scope}:{(ip or 'unknown')[:120]}"


def rate_limit_status(scope: str, ip: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Return (allowed, retry_after_seconds) without changing the counter."""
    now = timezone.now()
    key = _client_key(scope, ip)
    bucket = RateLimitBucket.objects.filter(pk=key).first()
    if bucket is None:
        return True, 0
    if bucket.window_start + timedelta(seconds=window_seconds) <= now:
        return True, 0
    if bucket.count < limit:
        return True, 0
    retry = int((bucket.window_start + timedelta(seconds=window_seconds) - now).total_seconds())
    return False, max(1, retry)


def rate_limit_record(scope: str, ip: str, window_seconds: int) -> int:
    """Increment the counter for the current window and return the new count."""
    now = timezone.now()
    key = _client_key(scope, ip)
    with transaction.atomic():
        bucket, created = RateLimitBucket.objects.select_for_update().get_or_create(
            pk=key,
            defaults={"window_start": now, "count": 0},
        )
        if created:
            bucket.count = 1
        elif bucket.window_start + timedelta(seconds=window_seconds) <= now:
            bucket.window_start = now
            bucket.count = 1
        else:
            bucket.count += 1
        bucket.save(update_fields=["window_start", "count"])
        return bucket.count


def rate_limit_consume(scope: str, ip: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Check and consume one attempt atomically. Returns (allowed, retry_after_seconds)."""
    now = timezone.now()
    key = _client_key(scope, ip)
    with transaction.atomic():
        bucket, created = RateLimitBucket.objects.select_for_update().get_or_create(
            pk=key,
            defaults={"window_start": now, "count": 0},
        )
        expired = bucket.window_start + timedelta(seconds=window_seconds) <= now
        if created or expired:
            bucket.window_start = now
            bucket.count = 0
        if bucket.count >= limit:
            retry = int((bucket.window_start + timedelta(seconds=window_seconds) - now).total_seconds())
            return False, max(1, retry)
        bucket.count += 1
        bucket.save(update_fields=["window_start", "count"])
        return True, 0


def rate_limit_reset(scope: str, ip: str) -> None:
    RateLimitBucket.objects.filter(pk=_client_key(scope, ip)).delete()
