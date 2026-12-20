"""
The live game engine.

Every host action is one function here. Each one:
  1. locks the session row (so two clicks can't race each other),
  2. checks the action is allowed right now,
  3. writes score events / board state,
  4. updates `session.live_state` and bumps `session.revision` so the TV refreshes.

Views never change game data directly; they call these functions. That keeps all
game rules in one tested place.

`live_state` shape (only the keys relevant to the current stage are present):

    "clue":   {"key", "dd", "phase": "wager"|"open", "dd_seat", "wager",
               "wrong": [seat ids], "show_response", "timer_started"}
    "final":  {"phase": "wagers"|"clue"|"responses"|"judging",
               "eligible": [seat ids], "shown": [seat ids], "revealed": [seat ids],
               "timer_started"}
               (shown = response on TV, wager still hidden; revealed = judged, wager shown)
    "intro":  {"index"}   contestant introductions in progress (seat order)
    "intros_done": int    how many times intros have finished (replays the TV round splash)

If nobody finishes Double Jeopardy above $0, nobody can wager, so the game ends
there: highest score wins (ties share the win), outcome "no_final".
(Older games may have ended in Sudden Death, which has since been removed; their
results still display and recalculate correctly.)
"""

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from .models import FinalEntry, GameSession, ScoreEvent, SessionClue, SessionPlayer

MAX_ADJUSTMENT = 100_000
Stage = GameSession.Stage
Status = GameSession.Status
Kind = ScoreEvent.Kind


class GameError(Exception):
    """An action that isn't allowed right now. The message is shown to the host."""


# --- Reading state (no locking) ---------------------------------------------


def rules(session: GameSession) -> dict:
    return session.rules


def round_data(session: GameSession, kind: str) -> dict | None:
    return next((r for r in session.content_snapshot["rounds"] if r["kind"] == kind), None)


def find_clue(session: GameSession, key: str) -> tuple[dict, dict, dict]:
    kind = key.split("-")[0]
    rnd = round_data(session, kind)
    if rnd:
        for cat in rnd["categories"]:
            for clue in cat["clues"]:
                if clue["key"] == key:
                    return rnd, cat, clue
    raise GameError("That clue doesn't exist in this game.")


def resolved_keys(session: GameSession) -> set[str]:
    return set(session.played_clues.values_list("clue_key", flat=True))


def scores(session: GameSession) -> dict[int, int]:
    totals = {seat_id: 0 for seat_id in session.seats.values_list("pk", flat=True)}
    for row in session.score_events.values("seat_id").annotate(total=Sum("delta")):
        totals[row["seat_id"]] = row["total"]
    return totals


def remaining_clues(session: GameSession, kind: str) -> int:
    rnd = round_data(session, kind)
    if not rnd:
        return 0
    done = resolved_keys(session)
    return sum(1 for cat in rnd["categories"] for c in cat["clues"] if c["key"] not in done)


def daily_double_limits(session: GameSession, seat_id: int) -> tuple[int, int]:
    """(minimum, maximum) wager for a Daily Double in the current round."""
    rnd = round_data(session, session.stage)
    top = max((c["value"] or 0 for cat in rnd["categories"] for c in cat["clues"]), default=0)
    score = scores(session).get(seat_id, 0)
    if rules(session)["daily_double_wager_rule"] == "traditional":
        maximum = max(score, top)
    else:
        maximum = max(score, 0)
    return (5 if maximum >= 5 else 0), maximum


# --- Internal helpers -------------------------------------------------------


def _lock(session: GameSession) -> GameSession:
    return GameSession.objects.select_for_update().get(pk=session.pk)


def _require_active(s: GameSession) -> None:
    if s.status == Status.PAUSED:
        raise GameError("The game is paused. Resume it first.")
    if s.status != Status.ACTIVE:
        raise GameError("This game isn't in progress.")


def _seat(s: GameSession, seat_id) -> SessionPlayer:
    try:
        return s.seats.select_related("player").get(pk=int(seat_id))
    except (SessionPlayer.DoesNotExist, TypeError, ValueError):
        raise GameError("That player isn't in this game.")


def _save(s: GameSession, *fields: str) -> GameSession:
    s.revision += 1
    s.save(update_fields=["live_state", "revision", *fields])
    return s


def _now() -> str:
    return timezone.now().isoformat()


def _timer_start(s: GameSession) -> str | None:
    return _now() if rules(s).get("timer_seconds") else None


def _score_event(s, seat, kind, delta, *, clue_key="", wager=None, note="", floor=True) -> ScoreEvent:
    """Record a score change, applying the $0 floor when negative scores are off."""
    applied = delta
    if floor and delta < 0 and not rules(s)["allow_negative_scores"]:
        current = scores(s).get(seat.pk, 0)
        applied = max(delta, -max(current, 0))
    return ScoreEvent.objects.create(
        session=s, seat=seat, kind=kind, delta=applied,
        requested_delta=delta if applied != delta else None,
        wager=wager, clue_key=clue_key, note=note[:200],
    )


def _resolve_clue(s: GameSession, key: str, resolution: str) -> None:
    SessionClue.objects.create(session=s, clue_key=key, resolution=resolution)
    s.live_state.pop("clue", None)


def _open_clue_state(s: GameSession) -> dict:
    clue = s.live_state.get("clue")
    if not clue:
        raise GameError("No clue is open.")
    return clue


# --- Board play -------------------------------------------------------------


@transaction.atomic
def open_clue(session: GameSession, key: str) -> GameSession:
    s = _lock(session)
    _require_active(s)
    if s.stage not in (Stage.JEOPARDY, Stage.DOUBLE):
        raise GameError("The board isn't in play right now.")
    if s.live_state.get("intro"):
        raise GameError("Finish the introductions first.")
    if s.live_state.get("clue"):
        raise GameError("Finish the open clue first.")
    rnd, _, clue = find_clue(s, key)
    if rnd["kind"] != s.stage:
        raise GameError("That clue belongs to a different round.")
    if s.played_clues.filter(clue_key=key).exists():
        raise GameError("That clue has already been played.")

    dd = bool(clue["daily_double"])
    s.live_state["clue"] = {
        "key": key, "dd": dd, "phase": "wager" if dd else "open",
        "dd_seat": None, "wager": None, "wrong": [], "show_response": False,
        "timer_started": None if dd else _timer_start(s),
    }
    return _save(s)


@transaction.atomic
def set_daily_double_wager(session: GameSession, seat_id, wager) -> GameSession:
    s = _lock(session)
    _require_active(s)
    state = _open_clue_state(s)
    if state["phase"] != "wager":
        raise GameError("This isn't a Daily Double waiting for a wager.")
    seat = _seat(s, seat_id)
    try:
        wager = int(wager)
    except (TypeError, ValueError):
        raise GameError("Enter the wager as a whole number.")
    low, high = daily_double_limits(s, seat.pk)
    if not low <= wager <= high:
        raise GameError(f"{seat.player} can wager between ${low:,} and ${high:,}.")
    state.update(phase="open", dd_seat=seat.pk, wager=wager, timer_started=_timer_start(s))
    return _save(s)


@transaction.atomic
def judge(session: GameSession, seat_id, correct: bool) -> GameSession:
    """Host marks a player's answer right or wrong on the open board clue."""
    s = _lock(session)
    _require_active(s)
    state = _open_clue_state(s)
    if state["phase"] != "open":
        raise GameError("Enter the Daily Double wager first.")
    seat = _seat(s, seat_id)
    key = state["key"]
    _, _, clue = find_clue(s, key)

    if state["dd"]:
        if seat.pk != state["dd_seat"]:
            raise GameError("Only the player who found the Daily Double can answer it.")
        wager = state["wager"]
        _score_event(s, seat, Kind.DAILY_DOUBLE, wager if correct else -wager, clue_key=key, wager=wager)
        _resolve_clue(s, key, SessionClue.Resolution.ANSWERED if correct else SessionClue.Resolution.UNANSWERED)
        return _save(s)

    if seat.pk in state["wrong"]:
        raise GameError(f"{seat.player} already answered this clue.")
    value = clue["value"]
    if correct:
        _score_event(s, seat, Kind.CORRECT, value, clue_key=key)
        _resolve_clue(s, key, SessionClue.Resolution.ANSWERED)
    else:
        _score_event(s, seat, Kind.INCORRECT, -value, clue_key=key)
        state["wrong"].append(seat.pk)
    return _save(s)


@transaction.atomic
def close_clue(session: GameSession, skipped: bool = False) -> GameSession:
    """Close the open clue with no (further) points: nobody got it, or the host skips it."""
    s = _lock(session)
    _require_active(s)
    state = _open_clue_state(s)
    if skipped and not rules(s)["allow_skip"]:
        raise GameError("Skipping is turned off for this game.")
    resolution = SessionClue.Resolution.SKIPPED if skipped else SessionClue.Resolution.UNANSWERED
    _resolve_clue(s, state["key"], resolution)
    return _save(s)


@transaction.atomic
def toggle_response(session: GameSession) -> GameSession:
    """Show or hide the correct response on the TV."""
    s = _lock(session)
    _require_active(s)
    target = s.live_state.get("clue")
    if s.stage == Stage.FINAL:
        raise GameError("Final Jeopardy responses are revealed player by player.")
    if not target:
        raise GameError("No clue is open.")
    target["show_response"] = not target.get("show_response")
    return _save(s)


@transaction.atomic
def restart_timer(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    if not rules(s).get("timer_seconds"):
        raise GameError("The timer is off for this game.")
    target = s.live_state.get("clue") or s.live_state.get("final")
    if not target:
        raise GameError("Nothing is on screen to time.")
    target["timer_started"] = _now()
    return _save(s)


# --- Score corrections ------------------------------------------------------


@transaction.atomic
def adjust_score(session: GameSession, seat_id, delta, note: str = "") -> GameSession:
    s = _lock(session)
    if s.status not in (Status.ACTIVE, Status.PAUSED):
        raise GameError("Scores can only be adjusted during a game.")
    seat = _seat(s, seat_id)
    try:
        delta = int(delta)
    except (TypeError, ValueError):
        raise GameError("Enter the adjustment as a whole number.")
    if delta == 0 or abs(delta) > MAX_ADJUSTMENT:
        raise GameError(f"Adjustments must be between 1 and {MAX_ADJUSTMENT:,} points.")
    _score_event(s, seat, Kind.MANUAL, delta, note=note or "Manual adjustment", floor=False)
    return _save(s)


@transaction.atomic
def undo_last(session: GameSession) -> ScoreEvent:
    """
    Reverse the most recent score change with a correction entry (history is kept).
    If it awarded a board clue, that clue is reopened so the host can judge it again.
    """
    s = _lock(session)
    if s.status not in (Status.ACTIVE, Status.PAUSED):
        raise GameError("Nothing to undo – the game isn't in progress.")
    last = (
        s.score_events.filter(reversed_by__isnull=True)
        .exclude(kind=Kind.CORRECTION)
        .select_related("seat__player")
        .order_by("-created_at", "-id")
        .first()
    )
    if last is None:
        raise GameError("There's nothing to undo.")

    ScoreEvent.objects.create(
        session=s, seat=last.seat, kind=Kind.CORRECTION, delta=-last.delta,
        clue_key=last.clue_key, reverses=last,
        note=f"Undo {last.get_kind_display().lower()} for {last.seat.player}",
    )

    clue = s.live_state.get("clue")
    if last.kind == Kind.INCORRECT and clue and clue["key"] == last.clue_key:
        # Give that player another chance at the still-open clue.
        clue["wrong"] = [i for i in clue["wrong"] if i != last.seat_id]
    elif last.kind in (Kind.CORRECT, Kind.DAILY_DOUBLE) and not clue and s.stage in (Stage.JEOPARDY, Stage.DOUBLE):
        if s.played_clues.filter(clue_key=last.clue_key).delete()[0]:
            still_wrong = list(
                s.score_events.filter(clue_key=last.clue_key, kind=Kind.INCORRECT, reversed_by__isnull=True)
                .values_list("seat_id", flat=True)
            )
            s.live_state["clue"] = {
                "key": last.clue_key, "dd": last.kind == Kind.DAILY_DOUBLE, "phase": "open",
                "dd_seat": last.seat_id if last.kind == Kind.DAILY_DOUBLE else None,
                "wager": last.wager, "wrong": still_wrong, "show_response": False, "timer_started": None,
            }
    elif last.kind == Kind.FINAL:
        FinalEntry.objects.filter(seat=last.seat).update(is_correct=None, judged_at=None)
        final = s.live_state.get("final") or {}
        final["revealed"] = [i for i in final.get("revealed", []) if i != last.seat_id]
    _save(s)
    return last


# --- Moving between rounds --------------------------------------------------


@transaction.atomic
def next_round(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    if s.live_state.get("clue"):
        raise GameError("Close the open clue first.")
    if s.live_state.get("intro"):
        raise GameError("Finish the introductions first.")
    if s.stage == Stage.JEOPARDY:
        s.stage = Stage.DOUBLE
    elif s.stage == Stage.DOUBLE:
        current = scores(s)
        eligible = [seat_id for seat_id, score in current.items() if score > 0]
        if not eligible:
            # Nobody can wager, so there's no Final Jeopardy: highest score wins.
            return _complete(s, GameSession.Outcome.NO_FINAL)
        s.stage = Stage.FINAL
        s.live_state = {"final": {
            "phase": "wagers", "eligible": eligible, "revealed": [], "timer_started": None,
            # Scores going into Final, so reveals can run lowest to highest like the show.
            "start_scores": {str(seat_id): current[seat_id] for seat_id in eligible},
        }}
    else:
        raise GameError("There's no next round from here.")
    return _save(s, "stage")


# --- Final Jeopardy ---------------------------------------------------------


def _final_state(s: GameSession, phase: str | None = None) -> dict:
    if s.stage != Stage.FINAL:
        raise GameError("Final Jeopardy hasn't started.")
    state = s.live_state["final"]
    if phase and state["phase"] != phase:
        raise GameError("That step isn't available right now.")
    return state


def _eligible_seat(s: GameSession, state: dict, seat_id) -> SessionPlayer:
    seat = _seat(s, seat_id)
    if seat.pk not in state["eligible"]:
        raise GameError(f"{seat.player} finished Double Jeopardy at $0 or below and sits out.")
    return seat


@transaction.atomic
def submit_final_wager(session: GameSession, seat_id, wager) -> GameSession:
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "wagers")
    seat = _eligible_seat(s, state, seat_id)
    if FinalEntry.objects.filter(seat=seat).exists():
        raise GameError(f"{seat.player} has already wagered.")
    try:
        wager = int(wager)
    except (TypeError, ValueError):
        raise GameError("Enter the wager as a whole number.")
    score = scores(s)[seat.pk]
    if not 0 <= wager <= score:
        raise GameError(f"Wager must be between $0 and ${score:,}.")
    FinalEntry.objects.create(seat=seat, wager=wager)
    return _save(s)


@transaction.atomic
def show_final_clue(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "wagers")
    waiting = SessionPlayer.objects.filter(pk__in=state["eligible"], final_entry__isnull=True)
    if waiting.exists():
        names = ", ".join(str(seat.player) for seat in waiting.select_related("player"))
        raise GameError(f"Still waiting for wagers from: {names}.")
    state.update(phase="clue", timer_started=_timer_start(s))
    return _save(s)


@transaction.atomic
def collect_final_responses(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    _final_state(s, "clue")["phase"] = "responses"
    return _save(s)


@transaction.atomic
def submit_final_response(session: GameSession, seat_id, response: str) -> GameSession:
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "responses")
    seat = _eligible_seat(s, state, seat_id)
    entry = FinalEntry.objects.get(seat=seat)
    if entry.response:
        raise GameError(f"{seat.player} has already answered.")
    entry.response = (response or "").strip()[:300] or "(no response)"
    entry.save(update_fields=["response"])
    return _save(s)


@transaction.atomic
def start_final_judging(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "responses")
    FinalEntry.objects.filter(seat_id__in=state["eligible"], response="").update(response="(no response)")
    state["phase"] = "judging"
    return _save(s)


@transaction.atomic
def show_final_response(session: GameSession, seat_id) -> GameSession:
    """Step 1 of a dramatic reveal: put a player's written response on the TV, wager still hidden."""
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "judging")
    seat = _eligible_seat(s, state, seat_id)
    shown = state.setdefault("shown", [])
    if seat.pk not in shown:
        shown.append(seat.pk)
    return _save(s)


@transaction.atomic
def judge_final(session: GameSession, seat_id, correct: bool) -> GameSession:
    """Step 2 (or both steps at once): judge the response, which reveals the wager and score change."""
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "judging")
    seat = _eligible_seat(s, state, seat_id)
    entry = FinalEntry.objects.get(seat=seat)
    if entry.is_correct is not None:
        raise GameError(f"{seat.player} has already been judged.")
    entry.is_correct = correct
    entry.judged_at = timezone.now()
    entry.save(update_fields=["is_correct", "judged_at"])
    _score_event(s, seat, Kind.FINAL, entry.wager if correct else -entry.wager, wager=entry.wager)
    for key in ("shown", "revealed"):
        if seat.pk not in state.setdefault(key, []):
            state[key].append(seat.pk)
    return _save(s)


@transaction.atomic
def finish_final(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    state = _final_state(s, "judging")
    if FinalEntry.objects.filter(seat_id__in=state["eligible"], is_correct__isnull=True).exists():
        raise GameError("Judge every Final Jeopardy response first.")
    return _complete(s, GameSession.Outcome.FINAL_JEOPARDY)


# --- Contestant introductions -----------------------------------------------


def intro_seats(session: GameSession) -> list[SessionPlayer]:
    """Contestants in the order they were picked on the setup screen."""
    return list(session.seats.select_related("player").order_by("seat"))


@transaction.atomic
def start_intros(session: GameSession) -> GameSession:
    """Show each contestant on the TV, one at a time, while the host reads their bio."""
    s = _lock(session)
    _require_active(s)
    if s.stage not in (Stage.JEOPARDY, Stage.DOUBLE) or s.live_state.get("clue"):
        raise GameError("Introductions can only start while the board is showing.")
    s.live_state["intro"] = {"index": 0}
    return _save(s)


@transaction.atomic
def intro_step(session: GameSession, direction: int) -> GameSession:
    """Next (+1) or Back (-1). Next on the last contestant finishes the introductions."""
    s = _lock(session)
    _require_active(s)
    intro = s.live_state.get("intro")
    if intro is None:
        raise GameError("Introductions aren't running.")
    index = intro["index"] + (1 if direction > 0 else -1)
    if index >= s.seats.count():
        return _end_intros(s)
    intro["index"] = max(0, index)
    return _save(s)


@transaction.atomic
def finish_intros(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    if "intro" not in s.live_state:
        raise GameError("Introductions aren't running.")
    return _end_intros(s)


def _end_intros(s: GameSession) -> GameSession:
    s.live_state.pop("intro", None)
    # Bumping this makes the TV replay the "JEOPARDY!" round splash as the board comes back.
    s.live_state["intros_done"] = s.live_state.get("intros_done", 0) + 1
    return _save(s)


# --- Pause / end / abandon --------------------------------------------------


@transaction.atomic
def pause(session: GameSession) -> GameSession:
    s = _lock(session)
    _require_active(s)
    s.status = Status.PAUSED
    return _save(s, "status")


@transaction.atomic
def resume(session: GameSession) -> GameSession:
    s = _lock(session)
    if s.status != Status.PAUSED:
        raise GameError("This game isn't paused.")
    s.status = Status.ACTIVE
    return _save(s, "status")


@transaction.atomic
def end_early(session: GameSession) -> GameSession:
    """End now and save results: highest score wins (ties share the win)."""
    s = _lock(session)
    if s.status not in (Status.ACTIVE, Status.PAUSED):
        raise GameError("This game isn't in progress.")
    return _complete(s, GameSession.Outcome.ENDED_EARLY)


@transaction.atomic
def abandon(session: GameSession) -> GameSession:
    s = _lock(session)
    if s.status not in (Status.SETUP, Status.ACTIVE, Status.PAUSED):
        raise GameError("Only unfinished games can be abandoned.")
    s.status = Status.ABANDONED
    s.ended_at = timezone.now()
    s.live_state = {}
    return _save(s, "status", "ended_at")


# --- Results ----------------------------------------------------------------


def _competition_ranks(ordered: list[tuple[int, int]], start: int = 1) -> dict[int, int]:
    """[(seat_id, score), ...] sorted high→low -> {seat_id: rank} using 1, 1, 3 style ranks."""
    ranks, prev_score, prev_rank = {}, None, start
    for i, (seat_id, score) in enumerate(ordered):
        rank = prev_rank if score == prev_score else start + i
        ranks[seat_id], prev_score, prev_rank = rank, score, rank
    return ranks


def compute_results(s: GameSession) -> None:
    """
    Write final_score / rank / is_winner on every seat from the score ledger.
    Safe to call again after a correction – results are always derived.
    Highest score wins; ties for first all win.
    """
    seats = list(s.seats.all())
    totals = scores(s)
    if s.outcome == GameSession.Outcome.SUDDEN_DEATH:
        # Older games decided by Sudden Death (since removed) keep their recorded winner.
        winner_id = next((seat.pk for seat in seats if seat.is_winner), None)
        others = sorted(((i, t) for i, t in totals.items() if i != winner_id), key=lambda x: -x[1])
        ranks = {winner_id: 1, **_competition_ranks(others, start=2)}
        winners = {winner_id}
    else:
        ordered = sorted(totals.items(), key=lambda x: -x[1])
        ranks = _competition_ranks(ordered)
        winners = set() if s.outcome == GameSession.Outcome.NO_WINNER else {i for i, r in ranks.items() if r == 1}
    for seat in seats:
        seat.final_score = totals[seat.pk]
        seat.rank = ranks[seat.pk]
        seat.is_winner = seat.pk in winners
    SessionPlayer.objects.bulk_update(seats, ["final_score", "rank", "is_winner"])


def _complete(s: GameSession, outcome: str) -> GameSession:
    s.status = Status.COMPLETED
    s.stage = Stage.FINISHED
    s.outcome = outcome
    s.ended_at = timezone.now()
    s.live_state = {}
    _save(s, "status", "stage", "outcome", "ended_at")
    compute_results(s)
    return s


# --- After the game ---------------------------------------------------------


@transaction.atomic
def correct_completed_game(session: GameSession, seat_id, delta, note: str = "") -> GameSession:
    """
    Fix a finished game's score. Adds a correction entry (nothing is overwritten)
    and recalculates final scores, ranks and winners – stats update automatically.
    (An older game decided by Sudden Death keeps its winner.)
    """
    s = _lock(session)
    if s.status != Status.COMPLETED:
        raise GameError("Only finished games can be corrected here.")
    seat = _seat(s, seat_id)
    try:
        delta = int(delta)
    except (TypeError, ValueError):
        raise GameError("Enter the correction as a whole number.")
    if delta == 0 or abs(delta) > MAX_ADJUSTMENT:
        raise GameError(f"Corrections must be between 1 and {MAX_ADJUSTMENT:,} points.")
    note = (note or "").strip()
    if not note:
        raise GameError("Add a short note explaining the correction.")
    ScoreEvent.objects.create(session=s, seat=seat, kind=Kind.CORRECTION, delta=delta, note=f"After game: {note}"[:200])
    compute_results(s)
    return _save(s)
