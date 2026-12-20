from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST
from django.views.static import serve

from .forms import SoundClipForm
from .models import SoundClip

from apps.games.models import GameTemplate, GameVersion
from apps.play.models import GameSession
from apps.players.models import Player
from apps.stats.services import leaderboard, score_records


def dashboard(request):
    sessions = GameSession.objects.select_related("version__template")
    context = {
        "resume_sessions": sessions.filter(
            status__in=[GameSession.Status.ACTIVE, GameSession.Status.PAUSED]
        )[:3],
        "recent_sessions": list(
            sessions.filter(status=GameSession.Status.COMPLETED)
            .order_by("-ended_at")
            .prefetch_related("seats__player")[:6]
        ),
        "player_count": Player.objects.filter(is_archived=False).count(),
        "playable_game_count": GameTemplate.objects.filter(
            is_archived=False, versions__status=GameVersion.Status.PUBLISHED
        )
        .distinct()
        .count(),
        "completed_count": sessions.filter(status=GameSession.Status.COMPLETED).count(),
        "top_players": leaderboard()[:5],
        "records": score_records(),
    }
    for game in context["recent_sessions"]:
        seats = list(game.seats.all())
        game.winners = [seat for seat in seats if seat.is_winner]
        game.player_total = len(seats)
    return render(request, "core/dashboard.html", context)


def serve_media(request, path):
    """Serve uploaded files. In the private app this sits behind the host login."""
    return serve(request, path, document_root=settings.MEDIA_ROOT)


def settings_page(request):
    form = SoundClipForm()
    if request.method == "POST":
        form = SoundClipForm(request.POST, request.FILES)
        if form.is_valid():
            clip = form.save()
            messages.success(request, f"Uploaded “{clip.name}”.")
            return redirect("core:settings")
    return render(
        request,
        "core/settings.html",
        {"form": form, "clips": SoundClip.objects.all()},
    )


@require_POST
def sound_toggle_menu(request, pk):
    clip = get_object_or_404(SoundClip, pk=pk)
    clip.in_menu = not clip.in_menu
    clip.save(update_fields=["in_menu"])
    where = "added to" if clip.in_menu else "removed from"
    messages.success(request, f"“{clip.name}” {where} the speaker menu.")
    return redirect("core:settings")


@require_POST
def sound_rename(request, pk):
    clip = get_object_or_404(SoundClip, pk=pk)
    name = " ".join(request.POST.get("name", "").split())[:80]
    if name:
        clip.name = name
        clip.save(update_fields=["name"])
        messages.success(request, f"Renamed to “{name}”.")
    return redirect("core:settings")


@require_POST
def sound_delete(request, pk):
    clip = get_object_or_404(SoundClip, pk=pk)
    name = clip.name
    clip.delete()
    messages.success(request, f"Deleted “{name}”.")
    return redirect("core:settings")
