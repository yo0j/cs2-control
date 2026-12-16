from __future__ import annotations

from pathlib import Path

from django.conf import settings
from django.http import Http404

from .models import Season


def season_context(request, allow_all: bool = False) -> dict:
    seasons = list(Season.objects.all())
    active = next((s for s in seasons if s.is_active), None)
    default = active or (seasons[0] if seasons else None)
    param = (request.GET.get("season") or "").strip()
    selected = default
    all_mode = False
    if param == "all" and allow_all:
        selected = None
        all_mode = True
    elif param.isdigit():
        found = next((s for s in seasons if str(s.pk) == param), None)
        if found is not None:
            selected = found
            all_mode = False
    elif allow_all and selected is None:
        all_mode = True
    return {
        "seasons": seasons,
        "current_season": selected,
        "active_season": active,
        "has_active_season": active is not None,
        "season_all": all_mode,
        "season_param": "all" if all_mode else (str(selected.pk) if selected else ""),
        "allow_all": allow_all,
    }


def public_get_or_404(queryset, **lookup):
    try:
        return queryset.get(**lookup)
    except queryset.model.DoesNotExist as exc:
        raise Http404("Не найдено") from exc


def demo_files_for_match(match) -> list[str]:
    base = Path(settings.CS2_DEMOS_DIR)
    try:
        entries = list(base.iterdir())
    except OSError:
        return []
    needle = f"_{match.matchzy_match_id}_"
    names = []
    for path in entries:
        try:
            if not path.is_file():
                continue
        except OSError:
            continue
        lower = path.name.lower()
        if lower.endswith(".dem") and needle in path.name:
            names.append(path.name)
    names.sort()
    return names


def query_without(request, *keys_to_remove) -> str:
    params = request.GET.copy()
    for key in keys_to_remove:
        params.pop(key, None)
    return params.urlencode()
