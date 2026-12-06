from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import PlayerForm, QuickPlayerForm
from .models import Player

PALETTE = ["#F5C518", "#5BE39B", "#FF6B6B", "#7FB2FF", "#C792EA", "#FFA94D", "#4DD4E6", "#F78FB3"]


def _next_color() -> str:
    return PALETTE[Player.objects.count() % len(PALETTE)]


def _with_games_played(qs):
    return qs.annotate(
        games_played=Count("seats", filter=Q(seats__session__status="completed"), distinct=True)
    )


def player_list(request):
    show_archived = request.GET.get("archived") == "1"
    players = _with_games_played(Player.objects.filter(is_archived=show_archived))

    form = QuickPlayerForm(initial={"color": _next_color()})
    if request.method == "POST":
        form = QuickPlayerForm(request.POST)
        if form.is_valid():
            player = form.save()
            messages.success(request, f"Added {player.display_name}.")
            return redirect("players:list")

    return render(
        request,
        "players/list.html",
        {
            "players": players,
            "form": form,
            "show_archived": show_archived,
            "archived_count": Player.objects.filter(is_archived=True).count(),
        },
    )


def player_edit(request, pk):
    player = get_object_or_404(_with_games_played(Player.objects.all()), pk=pk)
    old_avatar = player.avatar.name
    form = PlayerForm(instance=player)
    if request.method == "POST":
        form = PlayerForm(request.POST, request.FILES, instance=player)
        if form.is_valid():
            form.save()
            if old_avatar and old_avatar != player.avatar.name:
                player.avatar.storage.delete(old_avatar)  # don't leave orphaned photos
            messages.success(request, f"Saved {player.display_name}.")
            return redirect("players:list")
    return render(request, "players/edit.html", {"player": player, "form": form})


@require_POST
def player_archive(request, pk):
    player = get_object_or_404(Player, pk=pk)
    player.is_archived = not player.is_archived
    player.save(update_fields=["is_archived", "updated_at"])
    verb = "Archived" if player.is_archived else "Restored"
    messages.success(request, f"{verb} {player.display_name}.")
    return redirect("players:list")


@require_POST
def player_delete(request, pk):
    player = get_object_or_404(Player, pk=pk)
    if player.seats.exists():
        messages.error(
            request,
            f"{player.display_name} has game history, so they can't be deleted. Archive them instead.",
        )
        return redirect("players:edit", pk=pk)
    name = player.display_name
    if player.avatar:
        player.avatar.storage.delete(player.avatar.name)
    player.delete()
    messages.success(request, f"Deleted {name}.")
    return redirect("players:list")
