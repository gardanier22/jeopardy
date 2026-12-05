from django.urls import path

from apps.core.views import coming_soon

app_name = "players"

urlpatterns = [
    path("", coming_soon, {"section": "Players", "phase": 3}, name="list"),
]
