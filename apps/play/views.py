from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import F, Max, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.games.models import GameTemplate, GameVersion
from apps.games.rules import MAX_PLAYERS, MIN_PLAYERS, WagerRule
from apps.players.forms import QuickPlayerForm
from apps.players.models import Player

from apps.core.network import lan_ip

from . import engine, presenters
from .models import GameSession, ScoreEvent
from .services import create_session, delete_session, start_session

# --- Setup ------------------------------------------------------------------


def _playable_games():
    games = []
    templates = (
        GameTemplate.objects.filter(is_archived=False)
        .annotate(
            latest=Max("versions__number", filter=Q(versions__status="published")),
            last_played=Max("versions__sessions__ended_at", filter=Q(versions__sessions__status="completed")),
        )
        .filter(latest__isnull=False)
        .prefetch_related("tags")
        # Games nobody has played yet come first; played ones after, most recent first.
        .order_by(F("last_played").desc(nulls_first=True), "-updated_at")
    )
    for t in templates:
        version = t.versions.get(number=t.latest)
        games.append({
            "template": t, "version": version, "rules": version.default_play_rules().to_dict(),
            "last_played": t.last_played,
        })
    return games


def setup(request):
    games = _playable_games()
    players = Player.objects.filter(is_archived=False)
    in_progress = GameSession.objects.filter(
        status__in=[GameSession.Status.ACTIVE, GameSession.Status.PAUSED, GameSession.Status.SETUP]
    ).prefetch_related("seats__player")

    if request.method == "POST":
        version = GameVersion.objects.filter(
            pk=request.POST.get("version"), status=GameVersion.Status.PUBLISHED
        ).first()
        ids = [i for i in request.POST.getlist("players") if i.isdigit()]
        chosen = {p.pk: p for p in Player.objects.filter(pk__in=ids)}
        ordered = [chosen[int(i)] for i in dict.fromkeys(ids) if int(i) in chosen]
        duplicates = len(ids) != len(set(ids))
        timer_raw = request.POST.get("timer_seconds", "").strip()
        overrides = {
            "allow_negative_scores": request.POST.get("allow_negative_scores") == "1",
            "allow_skip": request.POST.get("allow_skip") == "on",
            "daily_double_wager_rule": request.POST.get("daily_double_wager_rule", WagerRule.TRADITIONAL),
        }
        try:
            overrides["timer_seconds"] = int(timer_raw) if timer_raw else None
            if version is None:
                raise ValidationError("Choose a game to play.")
            if duplicates:
                raise ValidationError("A player can only be added to a game once.")
            session = start_session(create_session(version, ordered, overrides))
        except (ValueError, ValidationError) as exc:
            msgs = exc.messages if isinstance(exc, ValidationError) else ["Timer must be a number of seconds."]
            for m in msgs:
                messages.error(request, m)
        else:
            return redirect("play:host", pk=session.pk)

    return render(
        request,
        "play/setup.html",
        {
            "games": games,
            "game_rules": {str(g["version"].pk): g["rules"] for g in games},
            "game_counts": {
                "new": sum(1 for g in games if not g["last_played"]),
                "played": sum(1 for g in games if g["last_played"]),
                "all": len(games),
            },
            "players": players,
            "in_progress": in_progress,
            "quick_form": QuickPlayerForm(),
            "wager_choices": WagerRule.CHOICES,
            "min_players": MIN_PLAYERS,
            "max_players": MAX_PLAYERS,
            "initial": _initial(request),
        },
    )


def _initial(request) -> dict:
    """Re-fill the setup screen after a failed submit."""
    if request.method != "POST":
        return {"version": "", "players": [], "rules": None}
    p = request.POST
    timer = p.get("timer_seconds", "").strip()
    return {
        "version": p.get("version", ""),
        "players": [int(i) for i in dict.fromkeys(p.getlist("players")) if i.isdigit()],
        "rules": {
            "allow_negative_scores": p.get("allow_negative_scores") == "1",
            "allow_skip": p.get("allow_skip") == "on",
            "timer_seconds": int(timer) if timer.isdigit() else None,
            "daily_double_wager_rule": p.get("daily_double_wager_rule", WagerRule.TRADITIONAL),
        },
    }


@require_POST
def quick_add_player(request):
    """HTMX: create a player from the setup screen and return a pre-selected card."""
    form = QuickPlayerForm(request.POST)
    if form.is_valid():
        player = form.save()
        return render(request, "play/_player_option.html", {"p": player, "auto_select": True})
    response = render(request, "play/_quick_add_error.html", {"form": form})
    response["HX-Retarget"] = "#quick-add-error"
    response["HX-Reswap"] = "innerHTML"
    return response


# --- Host -------------------------------------------------------------------


def _session(pk) -> GameSession:
    return get_object_or_404(GameSession, pk=pk)


def host(request, pk):
    session = _session(pk)
    if session.status == GameSession.Status.COMPLETED:
        return redirect("play:results", pk=pk)
    if session.status == GameSession.Status.ABANDONED:
        messages.info(request, "That game was abandoned.")
        return redirect("play:setup")
    return render(request, "play/host.html", _host_context(session, request))


def _host_context(session: GameSession, request=None) -> dict:
    ctx = presenters.context(session)
    if request is not None:
        path = reverse("play:display", args=[session.pk])
        host = request.get_host()
        ctx["display_url"] = request.build_absolute_uri(path)
        ip = lan_ip()
        if ip and host.split(":")[0] in ("localhost", "127.0.0.1"):
            port = host.split(":")[1] if ":" in host else "80"
            ctx["display_lan_url"] = f"http://{ip}:{port}{path}"
    ctx["recent_events"] = (
        session.score_events.select_related("seat__player").order_by("-created_at", "-id")[:8]
    )
    ctx["undo_target"] = (
        session.score_events.filter(reversed_by__isnull=True)
        .exclude(kind=ScoreEvent.Kind.CORRECTION)
        .select_related("seat__player")
        .order_by("-created_at", "-id")
        .first()
    )
    clue = ctx["clue"]
    if clue and clue["phase"] == "wager":
        ctx["dd_limits"] = {s.pk: engine.daily_double_limits(session, s.pk) for s in ctx["seats"]}
    return ctx


ACTIONS = {
    "open_clue": lambda s, p: engine.open_clue(s, p.get("key", "")),
    "dd_wager": lambda s, p: engine.set_daily_double_wager(s, p.get("seat"), p.get("wager")),
    "judge": lambda s, p: engine.judge(s, p.get("seat"), p.get("correct") == "1"),
    "close": lambda s, p: engine.close_clue(s, skipped=p.get("skip") == "1"),
    "toggle_response": lambda s, p: engine.toggle_response(s),
    "restart_timer": lambda s, p: engine.restart_timer(s),
    "adjust": lambda s, p: engine.adjust_score(s, p.get("seat"), p.get("delta"), p.get("note", "")),
    "undo": lambda s, p: engine.undo_last(s),
    "next_round": lambda s, p: engine.next_round(s),
    "final_wager": lambda s, p: engine.submit_final_wager(s, p.get("seat"), p.get("wager")),
    "final_show_clue": lambda s, p: engine.show_final_clue(s),
    "final_collect": lambda s, p: engine.collect_final_responses(s),
    "final_response": lambda s, p: engine.submit_final_response(s, p.get("seat"), p.get("response", "")),
    "final_judging": lambda s, p: engine.start_final_judging(s),
    "final_show": lambda s, p: engine.show_final_response(s, p.get("seat")),
    "final_judge": lambda s, p: engine.judge_final(s, p.get("seat"), p.get("correct") == "1"),
    "intro_start": lambda s, p: engine.start_intros(s),
    "intro_next": lambda s, p: engine.intro_step(s, +1),
    "intro_back": lambda s, p: engine.intro_step(s, -1),
    "intro_finish": lambda s, p: engine.finish_intros(s),
    "final_finish": lambda s, p: engine.finish_final(s),
    "pause": lambda s, p: engine.pause(s),
    "resume": lambda s, p: engine.resume(s),
    "end": lambda s, p: engine.end_early(s),
    "abandon": lambda s, p: engine.abandon(s),
}


@require_POST
def action(request, pk):
    session = _session(pk)
    name = request.POST.get("action", "")
    handler = ACTIONS.get(name)
    error = None
    last_event_id = session.score_events.order_by("-id").values_list("id", flat=True).first() or 0
    if handler is None:
        error = "Unknown action."
    else:
        try:
            handler(session, request.POST)
        except engine.GameError as exc:
            error = str(exc)
    session.refresh_from_db()

    finished = session.status in (GameSession.Status.COMPLETED, GameSession.Status.ABANDONED)
    if request.headers.get("HX-Request"):
        if finished:
            response = HttpResponse(status=204)
            target = "play:results" if session.status == GameSession.Status.COMPLETED else "play:setup"
            response["HX-Redirect"] = reverse(target, args=[pk] if target == "play:results" else [])
            return response
        ctx = _host_context(session, request)
        ctx["error"] = error
        # Brief confirmation of what just changed, e.g. "+$400 Grandma".
        ctx["toasts"] = list(
            session.score_events.filter(id__gt=last_event_id).select_related("seat__player").order_by("id")
        )
        return render(request, "play/_host_panel.html", ctx)

    # Plain form fallback (no JavaScript)
    if error:
        messages.error(request, error)
    if finished:
        return redirect("play:results", pk=pk) if session.status == GameSession.Status.COMPLETED else redirect("play:setup")
    return redirect("play:host", pk=pk)


# --- TV display -------------------------------------------------------------


def display(request, pk):
    session = _session(pk)
    return render(request, "play/display.html", presenters.context(session))


def display_fragment(request, pk):
    """Polled every second by the TV. Returns 204 (no change) unless the game changed."""
    session = _session(pk)
    try:
        known = int(request.GET.get("rev", -1))
    except ValueError:
        known = -1
    if known == session.revision:
        return HttpResponse(status=204)
    return render(request, "play/_display_stage.html", presenters.context(session))


# --- Results ----------------------------------------------------------------


def results(request, pk):
    session = _session(pk)
    if session.status != GameSession.Status.COMPLETED:
        return redirect("play:host", pk=pk)
    seats = list(session.seats.select_related("player").order_by("rank", "seat"))
    return render(
        request,
        "play/results.html",
        {
            "session": session,
            "seats": seats,
            "winners": [s for s in seats if s.is_winner],
            "events": session.score_events.select_related("seat__player").order_by("created_at", "id"),
            "corrected": session.score_events.filter(note__startswith="After game").exists(),
        },
    )


@require_POST
def correct_results(request, pk):
    """Fix a finished game's score; results and all stats recalculate."""
    session = _session(pk)
    try:
        engine.correct_completed_game(session, request.POST.get("seat"), request.POST.get("delta"), request.POST.get("note", ""))
    except engine.GameError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Correction saved. Standings and stats have been recalculated.")
    return redirect("play:results", pk=pk)


@require_POST
def delete_game(request, pk):
    """Permanently delete a finished/abandoned game. The page asks 'Are you sure?' first."""
    session = _session(pk)
    try:
        title = delete_session(session)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("play:host", pk=pk)
    messages.success(request, f"Deleted “{title}”. It no longer counts toward any stats.")
    return redirect("stats:history")
