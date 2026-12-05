from django.conf import settings

from .models import SoundClip


def site(request):
    return {
        "DEMO_MODE": settings.DEMO_MODE,
        "active_sound": SoundClip.objects.filter(is_active=True).first(),
    }
