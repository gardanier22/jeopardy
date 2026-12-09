from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

from apps.core.validators import validate_avatar_file

hex_color = RegexValidator(r"^#[0-9A-Fa-f]{6}$", "Use a hex color like #F5C518.")


class Player(models.Model):
    """A saved person who can be added to games. Persists across sessions."""

    display_name = models.CharField(max_length=40)
    avatar = models.ImageField(
        upload_to="avatars/", blank=True, validators=[validate_avatar_file]
    )
    color = models.CharField(max_length=7, default="#F5C518", validators=[hex_color])
    bio = models.TextField(
        max_length=500,
        blank=True,
        help_text="Host-only contestant intro, read aloud at the start of a game. Never shown on the TV.",
    )
    is_archived = models.BooleanField(
        default=False,
        help_text="Archived players are hidden from setup but keep their history.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [Lower("display_name")]
        constraints = [
            # "Mom" and "mom" are the same player.
            models.UniqueConstraint(Lower("display_name"), name="player_name_unique_ci"),
        ]

    def __str__(self) -> str:
        return self.display_name

    @property
    def initials(self) -> str:
        parts = self.display_name.split()
        return "".join(p[0] for p in parts[:2]).upper() or "?"
