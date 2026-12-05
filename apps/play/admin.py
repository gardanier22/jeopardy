from django.contrib import admin

from .models import GameSession, ScoreEvent, SessionPlayer


class SeatInline(admin.TabularInline):
    model = SessionPlayer
    fields = ["seat", "player", "final_score", "rank", "is_winner"]
    readonly_fields = fields
    extra = 0
    can_delete = False


class ScoreEventInline(admin.TabularInline):
    model = ScoreEvent
    fields = ["created_at", "seat", "kind", "delta", "wager", "clue_key", "note"]
    readonly_fields = fields
    extra = 0
    can_delete = False


@admin.register(GameSession)
class GameSessionAdmin(admin.ModelAdmin):
    """Read-only view. Sessions are changed only through the game engine so the ledger stays intact."""

    list_display = ["__str__", "status", "stage", "outcome", "started_at", "ended_at"]
    list_filter = ["status", "outcome"]
    inlines = [SeatInline, ScoreEventInline]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
