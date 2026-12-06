"""
Generates realistic finished games for the demo database by playing them
through the real game engine with random (but repeatable) outcomes.
Used by `python manage.py seed_demo --history N`. Never run against family data.
"""

import random
from datetime import timedelta

from django.utils import timezone

from apps.games.models import GameVersion
from apps.play import engine
from apps.play.models import GameSession
from apps.play.services import create_session, start_session
from apps.players.models import Player


def _play_board(session, rng, seats):
    rnd = engine.round_data(session, session.stage)
    for cat in rnd["categories"]:
        for clue in cat["clues"]:
            engine.open_clue(session, clue["key"])
            session.refresh_from_db()
            if clue["daily_double"]:
                seat = rng.choice(seats)
                low, high = engine.daily_double_limits(session, seat.pk)
                engine.set_daily_double_wager(session, seat.pk, rng.randint(low, max(low, high)))
                engine.judge(session, seat.pk, rng.random() < 0.65)
                continue
            roll = rng.random()
            if roll < 0.15:
                engine.close_clue(session)
                continue
            order = rng.sample(seats, len(seats))
            if roll < 0.35:
                engine.judge(session, order[0].pk, False)
                if len(order) > 1 and rng.random() < 0.6:
                    engine.judge(session, order[1].pk, True)
                else:
                    engine.close_clue(session)
            else:
                engine.judge(session, order[0].pk, True)


def play_random_game(version: GameVersion, players: list[Player], rng: random.Random, when) -> GameSession:
    session = start_session(create_session(version, players, {"timer_seconds": None}))
    seats = list(session.seats.order_by("seat"))
    for _ in range(2):
        _play_board(session, rng, seats)
        engine.next_round(session)
        session.refresh_from_db()

    if session.stage == GameSession.Stage.FINAL:
        eligible = session.live_state["final"]["eligible"]
        scores = engine.scores(session)
        for seat_id in eligible:
            engine.submit_final_wager(session, seat_id, rng.randint(0, scores[seat_id]))
        engine.show_final_clue(session)
        engine.collect_final_responses(session)
        for seat_id in eligible:
            engine.submit_final_response(session, seat_id, "What is my best guess?")
        engine.start_final_judging(session)
        for seat_id in eligible:
            engine.judge_final(session, seat_id, rng.random() < 0.55)
        engine.finish_final(session)
    else:
        engine.sudden_death_winner(session, rng.choice(seats).pk)

    GameSession.objects.filter(pk=session.pk).update(
        created_at=when - timedelta(minutes=50), started_at=when - timedelta(minutes=45), ended_at=when
    )
    return session


def generate(count: int, players: list[Player], versions: list[GameVersion], seed: int = 2026) -> int:
    rng = random.Random(seed)
    start = timezone.now() - timedelta(days=7 * count)
    for i in range(count):
        table = rng.sample(players, rng.randint(2, min(4, len(players))))
        when = start + timedelta(days=7 * i, hours=rng.randint(0, 3))
        play_random_game(rng.choice(versions), table, rng, when)
    return count
