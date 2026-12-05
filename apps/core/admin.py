from django.contrib import admin

from .models import SoundClip


@admin.register(SoundClip)
class SoundClipAdmin(admin.ModelAdmin):
    list_display = ["name", "is_active", "uploaded_at"]
