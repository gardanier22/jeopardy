from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("leaderboard/", views.coming_soon, {"section": "Leaderboard", "phase": 4}, name="leaderboard"),
    path("history/", views.coming_soon, {"section": "Game History", "phase": 4}, name="history"),
    path("settings/", views.settings_page, name="settings"),
    path("settings/sounds/<int:pk>/activate/", views.sound_activate, name="sound_activate"),
    path("settings/sounds/<int:pk>/delete/", views.sound_delete, name="sound_delete"),
]
