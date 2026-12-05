"""
Game content models.

    GameTemplate  1 ── * GameVersion  1 ── * Round  1 ── * Category  1 ── * Clue

A *template* is what you see in the library ("Christmas 2026"). Its content
lives in numbered *versions*. A version starts as a DRAFT (editable) and becomes
PUBLISHED (locked forever) when it is ready to play. Editing a published game
creates a new draft version, so games that were already played are never
changed. Each played session also stores its own JSON snapshot of the content.
"""

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils.text import slugify

from .rules import (
    MAX_CATEGORIES,
    MAX_CLUE_VALUE,
    MIN_CATEGORIES,
    PlayRules,
    WagerRule,
)


class LockedContentError(Exception):
    """Raised when code tries to change a published (locked) game version."""


class Tag(models.Model):
    name = models.CharField(max_length=40, unique=True)
    slug = models.SlugField(max_length=50, unique=True)

    class Meta:
        ordering = ["name"]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.name


class GameTemplate(models.Model):
    title = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    tags = models.ManyToManyField(Tag, blank=True, related_name="templates")
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return self.title

    @property
    def latest_published(self) -> "GameVersion | None":
        return (
            self.versions.filter(status=GameVersion.Status.PUBLISHED)
            .order_by("-number")
            .first()
        )

    @property
    def draft(self) -> "GameVersion | None":
        return self.versions.filter(status=GameVersion.Status.DRAFT).first()


class GameVersion(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    template = models.ForeignKey(GameTemplate, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    based_on = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.SET_NULL, related_name="derived_versions"
    )
    change_note = models.CharField(max_length=200, blank=True)

    # Default play rules (the host can override them at launch).
    allow_negative_scores = models.BooleanField(default=True)
    allow_skip = models.BooleanField(default=True)
    timer_seconds = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(3), MaxValueValidator(120)]
    )
    daily_double_wager_rule = models.CharField(
        max_length=20, choices=WagerRule.CHOICES, default=WagerRule.TRADITIONAL
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["template", "-number"]
        constraints = [
            models.UniqueConstraint(fields=["template", "number"], name="version_number_unique"),
            # Only one work-in-progress draft per game at a time.
            models.UniqueConstraint(
                fields=["template"],
                condition=Q(status="draft"),
                name="one_draft_per_template",
            ),
            models.CheckConstraint(
                condition=Q(status="draft") | Q(published_at__isnull=False),
                name="published_version_has_timestamp",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.template.title} v{self.number} ({self.get_status_display()})"

    @property
    def is_locked(self) -> bool:
        return self.status == self.Status.PUBLISHED

    def default_play_rules(self) -> PlayRules:
        return PlayRules(
            allow_negative_scores=self.allow_negative_scores,
            allow_skip=self.allow_skip,
            timer_seconds=self.timer_seconds,
            daily_double_wager_rule=self.daily_double_wager_rule,
        )

    def save(self, *args, **kwargs):
        if self.pk:
            stored_status = (
                GameVersion.objects.filter(pk=self.pk).values_list("status", flat=True).first()
            )
            if stored_status == self.Status.PUBLISHED:
                raise LockedContentError(
                    "Published versions cannot be changed. Create a new version instead."
                )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.is_locked:
            raise LockedContentError("Published versions cannot be deleted.")
        return super().delete(*args, **kwargs)


class _LockedByVersion(models.Model):
    """Blocks saves/deletes of content that belongs to a published version."""

    class Meta:
        abstract = True

    def _version(self) -> GameVersion:  # pragma: no cover - overridden
        raise NotImplementedError

    def _assert_editable(self):
        version = self._version()
        # Re-read status from the database so a stale in-memory object can't slip through.
        if GameVersion.objects.filter(pk=version.pk, status=GameVersion.Status.PUBLISHED).exists():
            raise LockedContentError(
                "This game version is published and locked. Create a new version to edit it."
            )

    def save(self, *args, **kwargs):
        self._assert_editable()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        self._assert_editable()
        return super().delete(*args, **kwargs)


class Round(_LockedByVersion):
    class Kind(models.TextChoices):
        JEOPARDY = "J", "Jeopardy!"
        DOUBLE = "DJ", "Double Jeopardy!"
        FINAL = "FJ", "Final Jeopardy!"
        SUDDEN_DEATH = "SD", "Sudden Death"

    BOARD_KINDS = {Kind.JEOPARDY, Kind.DOUBLE}
    ORDER = [Kind.JEOPARDY, Kind.DOUBLE, Kind.FINAL, Kind.SUDDEN_DEATH]

    version = models.ForeignKey(GameVersion, on_delete=models.CASCADE, related_name="rounds")
    kind = models.CharField(max_length=2, choices=Kind.choices)
    category_count = models.PositiveSmallIntegerField(
        default=6, validators=[MinValueValidator(MIN_CATEGORIES), MaxValueValidator(MAX_CATEGORIES)]
    )
    # Default point value for each row, top to bottom, e.g. [100, 200, 300, 400, 500].
    # Its length is the number of clues per category. Empty for Final / Sudden Death.
    values = models.JSONField(default=list, blank=True)
    daily_double_count = models.PositiveSmallIntegerField(default=0)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["version", "kind"], name="one_round_per_kind"),
        ]

    def __str__(self) -> str:
        return f"{self.version} – {self.get_kind_display()}"

    def _version(self) -> GameVersion:
        return self.version

    @property
    def is_board(self) -> bool:
        return self.kind in self.BOARD_KINDS

    @property
    def clue_count(self) -> int:
        return len(self.values) if self.is_board else 1

    @property
    def sort_index(self) -> int:
        return self.ORDER.index(self.kind)


class Category(_LockedByVersion):
    round = models.ForeignKey(Round, on_delete=models.CASCADE, related_name="categories")
    position = models.PositiveSmallIntegerField()  # 0 = leftmost column
    title = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["round", "position"]
        verbose_name_plural = "categories"
        constraints = [
            models.UniqueConstraint(fields=["round", "position"], name="category_position_unique"),
        ]

    def __str__(self) -> str:
        return self.title or f"Category {self.position + 1}"

    def _version(self) -> GameVersion:
        return self.round.version


class Clue(_LockedByVersion):
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name="clues")
    position = models.PositiveSmallIntegerField()  # 0 = top row
    value = models.PositiveIntegerField(
        null=True, blank=True, validators=[MaxValueValidator(MAX_CLUE_VALUE)]
    )  # null for Final Jeopardy / Sudden Death
    clue_text = models.TextField(blank=True)  # what's read aloud ("This planet...")
    response_text = models.CharField(max_length=300, blank=True)  # "What is Mars?"
    is_daily_double = models.BooleanField(default=False)

    class Meta:
        ordering = ["category", "position"]
        constraints = [
            models.UniqueConstraint(fields=["category", "position"], name="clue_position_unique"),
        ]

    def __str__(self) -> str:
        return f"{self.category} – {self.value or ''} #{self.position + 1}"

    def _version(self) -> GameVersion:
        return self.category.round.version

    @property
    def key(self) -> str:
        """Stable identifier used in session snapshots, e.g. 'DJ-3-1'."""
        return f"{self.category.round.kind}-{self.category.position}-{self.position}"
