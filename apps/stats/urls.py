from django.urls import path

from . import views

app_name = "stats"

urlpatterns = [
    path("leaderboard/", views.leaderboard, name="leaderboard"),
    path("history/", views.history, name="history"),
    path("players/<int:pk>/stats/", views.player_stats, name="player"),
]
