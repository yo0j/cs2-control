from django.conf import settings


def panel(request):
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
    }
