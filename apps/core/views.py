from django.conf import settings
from django.shortcuts import render
from django.views.static import serve

from apps.games.models import GameTemplate, GameVersion
from apps.play.models import GameSession
from apps.players.models import Player


def dashboard(request):
    sessions = GameSession.objects.select_related("version__template")
    context = {
        "resume_sessions": sessions.filter(
            status__in=[GameSession.Status.ACTIVE, GameSession.Status.PAUSED]
        )[:3],
        "recent_sessions": sessions.filter(status=GameSession.Status.COMPLETED)
        .prefetch_related("seats__player")[:5],
        "player_count": Player.objects.filter(is_archived=False).count(),
        "playable_game_count": GameTemplate.objects.filter(
            is_archived=False, versions__status=GameVersion.Status.PUBLISHED
        )
        .distinct()
        .count(),
        "completed_count": sessions.filter(status=GameSession.Status.COMPLETED).count(),
    }
    return render(request, "core/dashboard.html", context)


def coming_soon(request, section: str, phase: int):
    return render(request, "core/coming_soon.html", {"section": section, "phase": phase})


def serve_media(request, path):
    """Serve uploaded files. In the private app this sits behind the host login."""
    return serve(request, path, document_root=settings.MEDIA_ROOT)
