from pathlib import Path

from django.conf import settings

from .models import SoundClip


def _asset_version():
    """Changes whenever our CSS/JS changes, so browsers (and the TV) never keep a stale copy."""
    static_dir = Path(settings.BASE_DIR) / "static"
    files = [*static_dir.glob("css/*.css"), *static_dir.glob("js/*.js")]
    return str(int(max((f.stat().st_mtime for f in files), default=0)))


def site(request):
    return {
        "DEMO_MODE": settings.DEMO_MODE,
        "ASSET_V": _asset_version(),
        "menu_sounds": list(SoundClip.objects.filter(in_menu=True)),
    }
