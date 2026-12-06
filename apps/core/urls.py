from django.urls import path

from . import views

app_name = "core"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("settings/", views.settings_page, name="settings"),
    path("settings/sounds/<int:pk>/activate/", views.sound_activate, name="sound_activate"),
    path("settings/sounds/<int:pk>/delete/", views.sound_delete, name="sound_delete"),
]
