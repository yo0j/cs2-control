from django.db import migrations


NEW_PERMS = {
    "view_stats": "Can view competitive stats in the panel",
    "start_scrim": "Can launch scrims from the panel",
    "manage_competition": "Can moderate teams, seasons and matches",
}

ROLE_GRANTS = {
    "admin": ["view_stats", "start_scrim", "manage_competition"],
    "operator": ["view_stats", "start_scrim"],
    "viewer": ["view_stats"],
}


def grant_permissions(apps, schema_editor):
    ContentType = apps.get_model("contenttypes", "ContentType")
    Permission = apps.get_model("auth", "Permission")
    User = apps.get_model("accounts", "User")
    AuditLog = apps.get_model("server", "AuditLog")
    content_type, _ = ContentType.objects.get_or_create(app_label="server", model="auditlog")
    perms = {}
    for codename, name in NEW_PERMS.items():
        perm, _ = Permission.objects.get_or_create(
            content_type=content_type,
            codename=codename,
            defaults={"name": name},
        )
        perms[codename] = perm
    for user in User.objects.all():
        if user.is_superuser:
            continue
        codenames = ROLE_GRANTS.get(user.role, [])
        if not codenames:
            continue
        for codename in codenames:
            user.user_permissions.add(perms[codename])


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("server", "0003_ratelimitbucket_sitesettings_alter_auditlog_options"),
        ("accounts", "0001_initial"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("auth", "0012_alter_user_first_name_max_length"),
    ]

    operations = [
        migrations.RunPython(grant_permissions, noop),
    ]
