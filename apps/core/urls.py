from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("leaderboard/", views.coming_soon, {"section": "Leaderboard", "phase": 4}, name="leaderboard"),
    path("history/", views.coming_soon, {"section": "Game History", "phase": 4}, name="history"),
    path("settings/", views.coming_soon, {"section": "Settings & Sounds", "phase": 3}, name="settings"),
]
