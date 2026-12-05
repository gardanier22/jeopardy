from django.urls import path

from apps.core.views import coming_soon

app_name = "games"

urlpatterns = [
    path("", coming_soon, {"section": "Game Library", "phase": 3}, name="library"),
    path("new/", coming_soon, {"section": "Create a Game", "phase": 3}, name="create"),
]
