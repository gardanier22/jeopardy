from django.db import models

from .validators import validate_sound_file


class SoundClip(models.Model):
    """
    An audio file the host uploads (intro song, outro song, thinking music...).
    Every clip marked "in menu" appears in the speaker button's menu in the
    top-right corner, so the host can pick which one to play. No audio ships
    with the project; every clip is user-supplied.
    """

    name = models.CharField(max_length=80)
    file = models.FileField(upload_to="sounds/", validators=[validate_sound_file])
    in_menu = models.BooleanField(default=True, help_text="Show in the speaker button's menu.")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["uploaded_at", "pk"]

    def __str__(self) -> str:
        return self.name

    def delete(self, *args, **kwargs):
        storage, path = self.file.storage, self.file.name
        result = super().delete(*args, **kwargs)
        if path:
            storage.delete(path)  # remove the file from disk too
        return result
