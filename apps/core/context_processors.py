from django.conf import settings

from .models import SoundClip


def site(request):
    return {
        "DEMO_MODE": settings.DEMO_MODE,
        "menu_sounds": list(SoundClip.objects.filter(in_menu=True)),
    }
