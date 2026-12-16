from django.conf import settings


def panel(request):
    site = None
    try:
        from .models import SiteSettings

        site = SiteSettings.load()
    except Exception:
        site = None
    pending_teams = 0
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and user.has_perm("server.manage_competition"):
        try:
            from competition.models import Team

            pending_teams = Team.objects.filter(status=Team.Status.PENDING).count()
        except Exception:
            pending_teams = 0
    return {
        "panel_name": settings.CS2_PANEL_NAME,
        "panel_version": settings.PANEL_VERSION,
        "server_hostname": settings.CS2_SERVER_NAME,
        "server_ip": settings.CS2_SERVER_HOST,
        "server_port": settings.CS2_SERVER_PORT,
        "tv_port": settings.CS2_TV_PORT,
        "server_maxplayers": settings.CS2_MAXPLAYERS,
        "connect_password": settings.CS2_CONNECT_PASSWORD,
        "server_public_ip": settings.CS2_PUBLIC_IP,
        "site_settings": site,
        "registration_open": bool(site.registration_open) if site else True,
        "require_2fa_admins": bool(site.require_2fa_admins) if site else False,
        "pending_teams_count": pending_teams,
    }
