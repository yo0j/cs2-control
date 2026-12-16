from django.urls import include, path

urlpatterns = [
    path("", include("accounts.urls")),
    path("", include("competition.urls")),
    path("", include("server.urls")),
]
