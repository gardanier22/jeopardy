from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.urls import include, path, re_path

from apps.core.views import serve_media

urlpatterns = [
    path("", include("apps.core.urls")),
    path("players/", include("apps.players.urls")),
    path("games/", include("apps.games.urls")),
    path("play/", include("apps.play.urls")),
    path("", include("apps.stats.urls")),
    # Uploaded files are served through a view so the login rule applies to them too.
    re_path(r"^media/(?P<path>.+)$", serve_media, name="media"),
]

if not settings.DEMO_MODE:
    urlpatterns += [
        path(
            "accounts/login/",
            login_not_required(auth_views.LoginView.as_view()),
            name="login",
        ),
        path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
        path("admin/", admin.site.urls),
    ]

admin.site.site_header = "Family Jeopardy admin"
admin.site.site_title = "Family Jeopardy admin"
