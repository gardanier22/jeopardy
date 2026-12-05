from django.contrib import admin

from .models import Player


@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin):
    list_display = ["display_name", "color", "is_archived", "created_at"]
    list_filter = ["is_archived"]
    search_fields = ["display_name"]
