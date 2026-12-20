"""
Turns a session into plain data for templates. Both the host view and the TV
display use this, so they always agree about what's on screen.
"""

from django.utils import timezone

from . import engine
from .models import FinalEntry, GameSession


def seats_with_scores(session: GameSession) -> list:
    totals = engine.scores(session)
    seats = list(session.seats.select_related("player").order_by("seat"))
    top = max(totals.values(), default=0)
    leaders = sum(1 for v in totals.values() if v == top)
    for seat in seats:
        seat.score = totals[seat.pk]
        # Highlight the leader only when someone is actually ahead of zero.
        seat.is_leader = top > 0 and seat.score == top
        seat.tied_lead = seat.is_leader and leaders > 1
    return seats


def board(session: GameSession, kind: str) -> dict | None:
    rnd = engine.round_data(session, kind)
    if not rnd:
        return None
    done = engine.resolved_keys(session)
    open_key = (session.live_state.get("clue") or {}).get("key")
    rows = max((len(c["clues"]) for c in rnd["categories"]), default=0)
    return {
        "kind": kind,
        "name": rnd["name"],
        "categories": [c["title"] for c in rnd["categories"]],
        "cols": len(rnd["categories"]),
        # Rows of cells, so templates can lay the board out left-to-right, top-to-bottom.
        "rows": [
            [
                {**cat["clues"][r], "played": cat["clues"][r]["key"] in done,
                 "is_open": cat["clues"][r]["key"] == open_key}
                if r < len(cat["clues"]) else None
                for cat in rnd["categories"]
            ]
            for r in range(rows)
        ],
        "remaining": sum(1 for cat in rnd["categories"] for c in cat["clues"] if c["key"] not in done),
    }


def open_clue(session: GameSession, seats: list) -> dict | None:
    state = session.live_state.get("clue")
    if not state:
        return None
    rnd, cat, clue = engine.find_clue(session, state["key"])
    by_id = {s.pk: s for s in seats}
    dd_seat = by_id.get(state.get("dd_seat"))
    # Where the clue sits on the board, so the TV can zoom it out of that square.
    cols = len(rnd["categories"])
    rows = max(len(c["clues"]) for c in rnd["categories"]) + 1  # + category row
    return {
        **state,
        "origin_x": round((cat["position"] + 0.5) / cols * 100, 1),
        "origin_y": round((clue["position"] + 1.5) / rows * 100, 1),
        "category": cat["title"],
        "value": clue["value"],
        "clue": clue["clue"],
        "response": clue["response"],
        "dd_player": dd_seat.player if dd_seat else None,
        "wrong_ids": set(state.get("wrong", [])),
    }


def final(session: GameSession, seats: list) -> dict | None:
    state = session.live_state.get("final")
    if session.stage != GameSession.Stage.FINAL or not state:
        return None
    rnd = engine.round_data(session, GameSession.Stage.FINAL)
    cat = rnd["categories"][0]
    entries = {e.seat_id: e for e in FinalEntry.objects.filter(seat__session=session)}
    eligible = []
    for seat in seats:
        if seat.pk in state["eligible"]:
            seat.entry = entries.get(seat.pk)
            seat.revealed = seat.pk in state["revealed"]
            # Response on the TV but wager not yet revealed.
            seat.shown = seat.pk in state.get("shown", []) and not seat.revealed
            seat.start_score = _final_start_score(seat, state)
            eligible.append(seat)
    # Reveal order, like the show: lowest score going into Final first, leader last.
    eligible.sort(key=lambda seat: (seat.start_score, seat.seat))
    return {
        **state,
        "category": cat["title"],
        "clue": cat["clues"][0]["clue"],
        "response": cat["clues"][0]["response"],
        "eligible_seats": eligible,
        "sitting_out": [s for s in seats if s.pk not in state["eligible"]],
        "all_wagered": all(s.entry for s in eligible),
        "all_answered": all(s.entry and s.entry.response for s in eligible),
        "all_judged": all(s.entry and s.entry.is_correct is not None for s in eligible),
        # The TV shows the correct response once someone gets it right (or when everyone's judged).
        "any_correct": any(s.entry and s.entry.is_correct and s.revealed for s in eligible),
    }


def _final_start_score(seat, state: dict) -> int:
    saved = state.get("start_scores", {}).get(str(seat.pk))
    if saved is not None:
        return saved
    # Games started before start_scores existed: undo this seat's revealed wager.
    entry = seat.entry
    if seat.revealed and entry and entry.is_correct is not None:
        return seat.score - entry.wager if entry.is_correct else seat.score + entry.wager
    return seat.score


def intro(session: GameSession, seats: list) -> dict | None:
    """The contestant being introduced right now (seats are already in picking order)."""
    state = session.live_state.get("intro")
    if state is None or not seats:
        return None
    index = min(state["index"], len(seats) - 1)
    return {
        "seat": seats[index],
        "number": index + 1,
        "total": len(seats),
        "is_first": index == 0,
        "is_last": index == len(seats) - 1,
    }


def timer(session: GameSession) -> dict | None:
    seconds = session.rules.get("timer_seconds")
    if not seconds:
        return None
    state = session.live_state.get("clue") or session.live_state.get("final") or {}
    if not state.get("timer_started"):
        return None
    return {"seconds": seconds, "started": state["timer_started"]}


def context(session: GameSession) -> dict:
    seats = seats_with_scores(session)
    stage = session.stage
    return {
        "session": session,
        "seats": seats,
        "stage": stage,
        "board": board(session, stage) if stage in ("J", "DJ") else None,
        "clue": open_clue(session, seats),
        "intro": intro(session, seats),
        "intros_done": session.live_state.get("intros_done", 0),
        "final": final(session, seats),
        "timer": timer(session),
        "server_now": timezone.now().isoformat(),
        "winners": [s for s in seats if s.is_winner],
        # A short key describing what's on screen, used to trigger TV animations.
        "screen_key": _screen_key(session),
    }


def _screen_key(session: GameSession) -> str:
    state = session.live_state
    if session.status in (GameSession.Status.COMPLETED, GameSession.Status.ABANDONED):
        return session.status
    if session.status == GameSession.Status.PAUSED:
        return "paused"
    if "intro" in state:
        return f"intro:{state['intro']['index']}"
    if "clue" in state:
        c = state["clue"]
        return f"clue:{c['key']}:{c['phase']}"
    if "final" in state:
        f = state["final"]
        return f"final:{f['phase']}:{len(f.get('revealed', []))}"
    return f"board:{session.stage}"
