from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError

AVATAR_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
SOUND_EXTENSIONS = {".mp3", ".ogg", ".wav", ".m4a"}


def _check(file, allowed: set[str], max_bytes: int, label: str) -> None:
    ext = Path(file.name).suffix.lower()
    if ext not in allowed:
        raise ValidationError(
            f"{label} must be one of: {', '.join(sorted(allowed))}."
        )
    if file.size and file.size > max_bytes:
        raise ValidationError(f"{label} must be smaller than {max_bytes // (1024 * 1024)} MB.")


def validate_avatar_file(file) -> None:
    _check(file, AVATAR_EXTENSIONS, settings.MAX_AVATAR_UPLOAD_BYTES, "Avatar")


def validate_sound_file(file) -> None:
    _check(file, SOUND_EXTENSIONS, settings.MAX_SOUND_UPLOAD_BYTES, "Sound file")
