from django.db import models, transaction
from django.db.models import Q

from .validators import validate_sound_file


class SoundClip(models.Model):
    """
    An audio file the host uploads (e.g. thinking music). The active clip plays
    from the small speaker button in the top-right corner of the game screens.
    No copyrighted audio ships with the project; every clip is user-supplied.
    """

    name = models.CharField(max_length=80)
    file = models.FileField(upload_to="sounds/", validators=[validate_sound_file])
    is_active = models.BooleanField(
        default=False, help_text="The clip played by the speaker button."
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_active", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["is_active"], condition=Q(is_active=True), name="one_active_sound"
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @classmethod
    @transaction.atomic
    def set_active(cls, clip: "SoundClip | None") -> None:
        """Make `clip` the speaker-button sound (or turn the button off with None)."""
        cls.objects.filter(is_active=True).update(is_active=False)
        if clip is not None:
            cls.objects.filter(pk=clip.pk).update(is_active=True)

    def delete(self, *args, **kwargs):
        storage, path = self.file.storage, self.file.name
        result = super().delete(*args, **kwargs)
        if path:
            storage.delete(path)  # remove the file from disk too
        return result
