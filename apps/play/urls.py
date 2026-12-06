from django.urls import path

from . import views

app_name = "play"

urlpatterns = [
    path("", views.setup, name="setup"),
    path("quick-add-player/", views.quick_add_player, name="quick_add_player"),
    path("<int:pk>/host/", views.host, name="host"),
    path("<int:pk>/action/", views.action, name="action"),
    path("<int:pk>/display/", views.display, name="display"),
    path("<int:pk>/display/stage/", views.display_fragment, name="display_fragment"),
    path("<int:pk>/results/", views.results, name="results"),
    path("<int:pk>/results/correct/", views.correct_results, name="correct"),
    path("<int:pk>/delete/", views.delete_game, name="delete"),
]
