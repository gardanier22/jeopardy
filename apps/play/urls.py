from django.urls import path

from apps.core.views import coming_soon

app_name = "play"

urlpatterns = [
    path("", coming_soon, {"section": "Play a Game", "phase": 3}, name="setup"),
]
