from django.urls import path

from . import views

app_name = "players"

urlpatterns = [
    path("", views.player_list, name="list"),
    path("<int:pk>/", views.player_edit, name="edit"),
    path("<int:pk>/archive/", views.player_archive, name="archive"),
    path("<int:pk>/delete/", views.player_delete, name="delete"),
]
