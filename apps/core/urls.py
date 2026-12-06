from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("settings/", views.settings_page, name="settings"),
    path("settings/sounds/<int:pk>/menu/", views.sound_toggle_menu, name="sound_toggle_menu"),
    path("settings/sounds/<int:pk>/rename/", views.sound_rename, name="sound_rename"),
    path("settings/sounds/<int:pk>/delete/", views.sound_delete, name="sound_delete"),
]
