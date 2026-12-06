from django.core.paginator import Paginator
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404, render

from apps.play.models import GameSession, SessionPlayer
from apps.players.models import Player

from . import services


def leaderboard(request):
    sort = request.GET.get("sort", services.DEFAULT_SORT)
    if sort not in services.SORTS:
        sort = services.DEFAULT_SORT
    include_archived = request.GET.get("archived") == "1"
    rows = services.leaderboard(sort, include_archived)

    # Head-to-head grid, ordered like the main (wins) leaderboard.
    grid_players = [s.player for s in services.leaderboard(services.DEFAULT_SORT, include_archived)]
    records = services.head_to_head(include_archived)

    return render(
        request,
        "stats/leaderboard.html",
        {
            "rows": rows,
            "sort": sort,
            "sorts": [(key, label) for key, (label, _) in services.SORTS.items()],
            "sort_label": services.SORTS[sort][0],
            "leaders": {s.player.pk for s in services.all_time_leaders(rows)},
            "include_archived": include_archived,
            "matrix": services.head_to_head_matrix(grid_players, records) if len(grid_players) > 1 else [],
            "grid_players": grid_players,
            "total_games": GameSession.objects.filter(status=GameSession.Status.COMPLETED).count(),
        },
    )


def history(request):
    sessions = (
        GameSession.objects.filter(status=GameSession.Status.COMPLETED)
        .prefetch_related(
            Prefetch("seats", queryset=SessionPlayer.objects.select_related("player").order_by("rank", "seat"))
        )
        .order_by("-ended_at")
    )
    player_id = request.GET.get("player", "")
    q = request.GET.get("q", "").strip()
    if player_id.isdigit():
        sessions = sessions.filter(seats__player_id=int(player_id))
    if q:
        sessions = sessions.filter(Q(content_snapshot__title__icontains=q))
    page = Paginator(sessions, 20).get_page(request.GET.get("page"))
    return render(
        request,
        "stats/history.html",
        {
            "page": page,
            "players": Player.objects.filter(seats__session__status=GameSession.Status.COMPLETED).distinct(),
            "player_id": player_id,
            "q": q,
        },
    )


def player_stats(request, pk):
    player = get_object_or_404(Player, pk=pk)
    return render(request, "stats/player.html", {"player": player, **services.player_report(player)})
