from django.contrib import admin

from .models import SoundClip


@admin.register(SoundClip)
class SoundClipAdmin(admin.ModelAdmin):
    list_display = ["name", "in_menu", "uploaded_at"]
