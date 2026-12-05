from django.contrib import admin

from .models import Category, Clue, GameTemplate, GameVersion, Round, Tag


class LockedAwareMixin:
    """Published versions are shown read-only in the admin."""

    def _locked(self, obj) -> bool:
        version = getattr(obj, "version", None) or obj
        if isinstance(obj, Category):
            version = obj.round.version
        return bool(obj and isinstance(version, GameVersion) and version.is_locked)

    def has_change_permission(self, request, obj=None):
        if obj is not None and self._locked(obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if obj is not None and self._locked(obj):
            return False
        return super().has_delete_permission(request, obj)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ["name", "slug"]
    prepopulated_fields = {"slug": ["name"]}


class VersionInline(admin.TabularInline):
    model = GameVersion
    fields = ["number", "status", "change_note", "published_at"]
    readonly_fields = fields
    extra = 0
    can_delete = False
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(GameTemplate)
class GameTemplateAdmin(admin.ModelAdmin):
    list_display = ["title", "is_archived", "created_at", "updated_at"]
    list_filter = ["is_archived", "tags"]
    search_fields = ["title", "description"]
    filter_horizontal = ["tags"]
    inlines = [VersionInline]


class RoundInline(admin.TabularInline):
    model = Round
    fields = ["kind", "category_count", "values", "daily_double_count"]
    extra = 0
    show_change_link = True


@admin.register(GameVersion)
class GameVersionAdmin(LockedAwareMixin, admin.ModelAdmin):
    list_display = ["template", "number", "status", "published_at"]
    list_filter = ["status"]
    inlines = [RoundInline]
    readonly_fields = ["status", "published_at", "based_on"]


class ClueInline(admin.TabularInline):
    model = Clue
    fields = ["position", "value", "clue_text", "response_text", "is_daily_double"]
    extra = 0


@admin.register(Category)
class CategoryAdmin(LockedAwareMixin, admin.ModelAdmin):
    list_display = ["title", "round", "position"]
    inlines = [ClueInline]
