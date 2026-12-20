"""
Engine tests use the demo "Quick Winter Game":
  Jeopardy:  3 categories × [100, 200, 300]; Daily Double at J-0-2
  Double:    3 categories × [200, 400, 600]; Daily Double at DJ-1-2
  Final:     one clue
"""

import pytest

from apps.play import engine
from apps.play.engine import GameError
from apps.play.models import FinalEntry, GameSession, ScoreEvent, SessionClue
from apps.play.services import create_session, start_session

pytestmark = pytest.mark.django_db
Outcome = GameSession.Outcome


@pytest.fixture
def game(published_version, make_players):
    """Start a 3-player game. Call game(**rule_overrides)."""

    def _start(**rules):
        session = create_session(published_version, make_players(3), {"timer_seconds": None, **rules})
        session = start_session(session)
        return session, list(session.seats.order_by("seat"))

    return _start


def refresh(session):
    session.refresh_from_db()
    return session


def score(session, seat):
    return engine.scores(session)[seat.pk]


def play(session, key, seat, correct=True):
    engine.open_clue(session, key)
    engine.judge(session, seat.pk, correct)
    if not correct:
        engine.close_clue(session)


# --- Board play -------------------------------------------------------------


def test_correct_answer_scores_and_closes_clue(game):
    s, (a, b, c) = game()
    engine.open_clue(s, "J-1-1")
    assert refresh(s).live_state["clue"]["key"] == "J-1-1"
    engine.judge(s, a.pk, True)
    s = refresh(s)
    assert score(s, a) == 200 and "clue" not in s.live_state
    assert SessionClue.objects.get(session=s, clue_key="J-1-1").resolution == "answered"
    with pytest.raises(GameError, match="already been played"):
        engine.open_clue(s, "J-1-1")


def test_wrong_answers_deduct_and_clue_stays_open(game):
    s, (a, b, c) = game(allow_negative_scores=True)
    engine.open_clue(s, "J-1-1")
    engine.judge(s, a.pk, False)
    with pytest.raises(GameError, match="already answered"):
        engine.judge(s, a.pk, True)
    engine.judge(s, b.pk, True)
    s = refresh(s)
    assert (score(s, a), score(s, b)) == (-200, 200)


def test_zero_floor_when_negative_scores_off(game):
    s, (a, b, c) = game(allow_negative_scores=False)
    play(s, "J-1-0", a)                      # a: 100
    play(s, "J-1-2", a, correct=False)       # would be -200, floors at 0
    event = ScoreEvent.objects.filter(kind="incorrect").get()
    assert score(s, a) == 0 and (event.delta, event.requested_delta) == (-100, -300)


def test_nobody_gets_it_and_skip(game):
    s, (a, b, c) = game()
    engine.open_clue(s, "J-2-0")
    engine.close_clue(s)
    engine.open_clue(s, "J-2-1")
    engine.close_clue(s, skipped=True)
    resolutions = dict(SessionClue.objects.values_list("clue_key", "resolution"))
    assert resolutions == {"J-2-0": "unanswered", "J-2-1": "skipped"}
    assert all(v == 0 for v in engine.scores(s).values())


def test_skip_can_be_disabled(game):
    s, _ = game(allow_skip=False)
    engine.open_clue(s, "J-2-0")
    with pytest.raises(GameError, match="Skipping is turned off"):
        engine.close_clue(s, skipped=True)


def test_only_one_clue_open_and_round_must_match(game):
    s, _ = game()
    engine.open_clue(s, "J-0-0")
    with pytest.raises(GameError, match="Finish the open clue"):
        engine.open_clue(s, "J-0-1")
    engine.close_clue(s)
    with pytest.raises(GameError, match="different round"):
        engine.open_clue(s, "DJ-0-0")
    with pytest.raises(GameError, match="doesn't exist"):
        engine.open_clue(s, "J-9-9")


def test_revision_increments_for_the_display(game):
    s, (a, _, _) = game()
    before = refresh(s).revision
    play(s, "J-0-0", a)
    assert refresh(s).revision == before + 2


# --- Daily Doubles ----------------------------------------------------------


def test_daily_double_traditional_limits_and_scoring(game):
    s, (a, b, c) = game(allow_negative_scores=True)
    engine.open_clue(s, "J-0-2")
    assert refresh(s).live_state["clue"]["phase"] == "wager"
    with pytest.raises(GameError, match="wager first"):
        engine.judge(s, a.pk, True)
    # Score is 0, so the max is the round's top value (300).
    assert engine.daily_double_limits(s, a.pk) == (5, 300)
    with pytest.raises(GameError, match=r"between \$5 and \$300"):
        engine.set_daily_double_wager(s, a.pk, 301)
    engine.set_daily_double_wager(s, a.pk, 300)
    with pytest.raises(GameError, match="Only the player who found"):
        engine.judge(s, b.pk, True)
    engine.judge(s, a.pk, False)
    s = refresh(s)
    assert score(s, a) == -300 and "clue" not in s.live_state
    assert ScoreEvent.objects.get(kind="daily_double").wager == 300


def test_daily_double_wager_can_exceed_top_value_with_big_score(game):
    s, (a, _, _) = game()
    engine.adjust_score(s, a.pk, 2000)
    assert engine.daily_double_limits(s, a.pk) == (5, 2000)


def test_daily_double_score_only_rule(game):
    s, (a, _, _) = game(daily_double_wager_rule="score_only")
    assert engine.daily_double_limits(s, a.pk) == (0, 0)
    engine.adjust_score(s, a.pk, 150)
    assert engine.daily_double_limits(s, a.pk) == (5, 150)


# --- Undo and adjustments ---------------------------------------------------


def test_undo_correct_reopens_clue(game):
    s, (a, b, _) = game(allow_negative_scores=True)
    engine.open_clue(s, "J-1-1")
    engine.judge(s, b.pk, False)
    engine.judge(s, a.pk, True)  # oops, meant to be wrong
    engine.undo_last(s)
    s = refresh(s)
    assert score(s, a) == 0 and score(s, b) == -200
    assert s.live_state["clue"]["key"] == "J-1-1"
    assert s.live_state["clue"]["wrong"] == [b.pk]  # b's miss still stands
    assert not SessionClue.objects.filter(clue_key="J-1-1").exists()
    correction = ScoreEvent.objects.get(kind="correction")
    assert correction.reverses.kind == "correct"


def test_undo_wrong_gives_another_chance(game):
    s, (a, _, _) = game()
    engine.open_clue(s, "J-1-1")
    engine.judge(s, a.pk, False)
    engine.undo_last(s)
    engine.judge(s, a.pk, True)  # allowed again
    assert score(s, a) == 200


def test_undo_skips_already_reversed_events(game):
    s, (a, b, _) = game()
    play(s, "J-0-0", a)
    play(s, "J-0-1", b)
    engine.undo_last(s)
    engine.undo_last(s)
    assert engine.scores(s)[a.pk] == 0 and engine.scores(s)[b.pk] == 0
    with pytest.raises(GameError, match="nothing to undo"):
        engine.undo_last(s)


def test_manual_adjustments(game):
    s, (a, _, _) = game(allow_negative_scores=False)
    engine.adjust_score(s, a.pk, -500, "penalty")
    assert score(s, a) == -500  # manual changes ignore the $0 floor – host's call
    with pytest.raises(GameError):
        engine.adjust_score(s, a.pk, 0)
    with pytest.raises(GameError):
        engine.adjust_score(s, a.pk, "lots")


# --- Rounds, pause, end -----------------------------------------------------


def test_next_round_requires_closed_clue(game):
    s, _ = game()
    engine.open_clue(s, "J-0-0")
    with pytest.raises(GameError, match="Close the open clue"):
        engine.next_round(s)
    engine.close_clue(s)
    engine.next_round(s)
    assert refresh(s).stage == "DJ"


def test_pause_blocks_play_until_resumed(game):
    s, (a, _, _) = game()
    engine.pause(s)
    with pytest.raises(GameError, match="paused"):
        engine.open_clue(s, "J-0-0")
    engine.adjust_score(s, a.pk, 100)  # corrections still allowed while paused
    engine.resume(s)
    engine.open_clue(s, "J-0-0")


def test_end_early_saves_results_with_tied_winners(game):
    s, (a, b, c) = game()
    engine.adjust_score(s, a.pk, 500)
    engine.adjust_score(s, b.pk, 500)
    engine.adjust_score(s, c.pk, 100)
    engine.end_early(s)
    s = refresh(s)
    assert (s.status, s.outcome) == ("completed", Outcome.ENDED_EARLY)
    results = {seat.pk: (seat.final_score, seat.rank, seat.is_winner) for seat in s.seats.all()}
    assert results == {a.pk: (500, 1, True), b.pk: (500, 1, True), c.pk: (100, 3, False)}


def test_abandon(game):
    s, _ = game()
    engine.abandon(s)
    s = refresh(s)
    assert s.status == "abandoned" and not s.seats.filter(final_score__isnull=False).exists()
    with pytest.raises(GameError):
        engine.open_clue(s, "J-0-0")


# --- Final Jeopardy ---------------------------------------------------------


def _to_final(s, seats, points):
    for seat, pts in zip(seats, points):
        if pts:
            engine.adjust_score(s, seat.pk, pts)
    engine.next_round(s)
    engine.next_round(s)
    return refresh(s)


def test_final_jeopardy_full_flow(game):
    s, (a, b, c) = game()
    s = _to_final(s, (a, b, c), (1000, 600, -200))
    assert s.stage == "FJ" and s.live_state["final"]["eligible"] == [a.pk, b.pk]

    with pytest.raises(GameError, match="sits out"):
        engine.submit_final_wager(s, c.pk, 0)
    with pytest.raises(GameError, match=r"between \$0 and \$600"):
        engine.submit_final_wager(s, b.pk, 601)
    engine.submit_final_wager(s, a.pk, 300)
    with pytest.raises(GameError, match="Still waiting for wagers"):
        engine.show_final_clue(s)
    with pytest.raises(GameError, match="already wagered"):
        engine.submit_final_wager(s, a.pk, 1)
    engine.submit_final_wager(s, b.pk, 600)

    engine.show_final_clue(s)
    engine.collect_final_responses(s)
    engine.submit_final_response(s, a.pk, "What is Hanukkah?")
    engine.start_final_judging(s)  # b never answered
    assert FinalEntry.objects.get(seat=b).response == "(no response)"

    engine.judge_final(s, a.pk, False)
    with pytest.raises(GameError, match="Judge every"):
        engine.finish_final(s)
    engine.judge_final(s, b.pk, True)
    engine.finish_final(s)

    s = refresh(s)
    assert (s.status, s.outcome) == ("completed", Outcome.FINAL_JEOPARDY)
    results = {seat.pk: (seat.final_score, seat.rank, seat.is_winner) for seat in s.seats.all()}
    assert results == {a.pk: (700, 2, False), b.pk: (1200, 1, True), c.pk: (-200, 3, False)}


def test_zero_wager_allowed(game):
    s, (a, b, _) = game()
    s = _to_final(s, (a, b), (400, 400))
    engine.submit_final_wager(s, a.pk, 0)
    assert FinalEntry.objects.get(seat=a).wager == 0


def test_undo_final_judgement(game):
    s, (a, b, _) = game()
    s = _to_final(s, (a, b), (400, 300))
    engine.submit_final_wager(s, a.pk, 100)
    engine.submit_final_wager(s, b.pk, 100)
    engine.show_final_clue(s)
    engine.collect_final_responses(s)
    engine.start_final_judging(s)
    engine.judge_final(s, a.pk, True)
    engine.undo_last(s)
    assert FinalEntry.objects.get(seat=a).is_correct is None
    assert score(s, a) == 400
    engine.judge_final(s, a.pk, False)
    assert score(s, a) == 300


# --- Nobody above $0 after Double Jeopardy -----------------------------------


def test_no_final_when_nobody_is_above_zero(game):
    s, (a, b, c) = game()
    engine.adjust_score(s, b.pk, -100)
    engine.next_round(s)
    engine.next_round(s)
    s = refresh(s)
    assert (s.status, s.stage, s.outcome) == ("completed", "END", Outcome.NO_FINAL)
    results = {seat.pk: (seat.final_score, seat.rank, seat.is_winner) for seat in s.seats.all()}
    # Highest score wins; the two players tied at $0 share the win.
    assert results == {a.pk: (0, 1, True), c.pk: (0, 1, True), b.pk: (-100, 3, False)}


def test_one_player_above_zero_still_plays_final(game):
    s, (a, b, c) = game()
    s = _to_final(s, (a, b, c), (100, 0, -50))
    assert s.stage == "FJ" and s.live_state["final"]["eligible"] == [a.pk]


def test_results_can_be_recomputed(game):
    s, (a, b, _) = game()
    engine.adjust_score(s, a.pk, 300)
    engine.end_early(s)
    s = refresh(s)
    ScoreEvent.objects.create(session=s, seat=b, kind="correction", delta=500, note="late fix")
    engine.compute_results(s)
    assert s.seats.get(pk=b.pk).is_winner and not s.seats.get(pk=a.pk).is_winner


# --- Post-game corrections --------------------------------------------------


def test_post_game_correction_recalculates_winner(game):
    s, (a, b, c) = game()
    engine.adjust_score(s, a.pk, 500)
    engine.adjust_score(s, b.pk, 400)
    engine.end_early(s)
    with pytest.raises(GameError, match="short note"):
        engine.correct_completed_game(s, b.pk, 200, "")
    engine.correct_completed_game(s, b.pk, 200, "Missed a correct answer")
    s = refresh(s)
    results = {seat.pk: (seat.final_score, seat.rank, seat.is_winner) for seat in s.seats.all()}
    assert results == {a.pk: (500, 2, False), b.pk: (600, 1, True), c.pk: (0, 3, False)}
    assert ScoreEvent.objects.filter(kind="correction", note__startswith="After game").count() == 1


def test_older_sudden_death_games_keep_their_winner_after_a_correction(game):
    s, (a, b, c) = game()
    engine.end_early(s)
    # Simulate a game finished before Sudden Death was removed: c won it.
    GameSession.objects.filter(pk=s.pk).update(outcome=Outcome.SUDDEN_DEATH)
    s.seats.update(is_winner=False)
    s.seats.filter(pk=c.pk).update(is_winner=True)
    engine.correct_completed_game(refresh(s), a.pk, 1000, "Typo")
    s = refresh(s)
    assert s.seats.get(pk=c.pk).is_winner and not s.seats.get(pk=a.pk).is_winner
    assert s.seats.get(pk=a.pk).rank == 2


def test_post_game_correction_only_for_finished_games(game):
    s, (a, _, _) = game()
    with pytest.raises(GameError, match="Only finished games"):
        engine.correct_completed_game(s, a.pk, 100, "x")



# --- Introductions ----------------------------------------------------------


def test_intro_steps_back_and_forward_and_blocks_play(game):
    s, seats = game()
    engine.start_intros(s)
    engine.intro_step(s, -1)  # can't go before the first
    assert refresh(s).live_state["intro"]["index"] == 0
    engine.intro_step(s, +1)
    engine.intro_step(s, -1)
    assert refresh(s).live_state["intro"]["index"] == 0
    with pytest.raises(GameError, match="introductions"):
        engine.next_round(s)
    engine.finish_intros(s)
    s = refresh(s)
    assert "intro" not in s.live_state and s.live_state["intros_done"] == 1
    engine.open_clue(s, "J-0-0")  # board usable again
    with pytest.raises(GameError, match="board is showing"):
        engine.start_intros(s)


def test_undo_final_judgement_keeps_answer_on_tv(game):
    s, (a, b, _) = game()
    s = _to_final(s, (a, b), (400, 300))
    engine.submit_final_wager(s, a.pk, 100)
    engine.submit_final_wager(s, b.pk, 100)
    engine.show_final_clue(s)
    engine.collect_final_responses(s)
    engine.start_final_judging(s)
    engine.show_final_response(s, a.pk)
    engine.judge_final(s, a.pk, True)
    engine.undo_last(s)
    final = refresh(s).live_state["final"]
    assert a.pk in final["shown"] and a.pk not in final["revealed"]


def test_answer_record_counts_clues_daily_doubles_and_final_but_not_undos(game):
    from apps.stats.services import answer_record

    s, (a, b, c) = game()
    play(s, "J-1-0", a)                  # ✓
    play(s, "J-1-1", a, correct=False)   # ✗
    play(s, "J-2-0", a)                  # ✓ …
    engine.undo_last(s)                  # … then undone: doesn't count
    engine.close_clue(s)
    engine.open_clue(s, "J-0-2")         # Daily Double, answered wrong
    engine.set_daily_double_wager(s, a.pk, 100)
    engine.judge(s, a.pk, False)
    engine.adjust_score(s, a.pk, 1000)   # manual adjustments aren't answers
    play(s, "J-2-1", b)                  # someone else's answer
    assert answer_record(a.player).total == 0  # game not finished yet

    engine.next_round(s)
    engine.next_round(s)                 # Final: a and b are above $0
    for seat in (a, b):
        engine.submit_final_wager(s, seat.pk, 0)
    engine.show_final_clue(s)
    engine.collect_final_responses(s)
    for seat in (a, b):
        engine.submit_final_response(s, seat.pk, "Who knows?")
    engine.start_final_judging(s)
    engine.judge_final(s, a.pk, True)    # a $0 wager still counts – judged by the host
    engine.judge_final(s, b.pk, False)
    engine.finish_final(s)

    rec = answer_record(a.player)
    assert (rec.correct, rec.wrong) == (2, 2) and rec.pct == 0.5
    assert (answer_record(b.player).correct, answer_record(b.player).wrong) == (1, 1)
