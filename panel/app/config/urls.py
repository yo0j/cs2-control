from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "CS2 Panel Admin"
admin.site.site_title = "CS2 Panel"
admin.site.index_title = "Служебная админка Django"

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("server.urls")),
]
