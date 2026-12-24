from datetime import timedelta

import pytest
from django.utils import timezone

from apps.play.models import GameSession, SessionPlayer
from apps.play.services import create_session
from apps.players.models import Player
from apps.stats import services

pytestmark = pytest.mark.django_db
_clock = [timezone.now() - timedelta(days=100)]


@pytest.fixture
def players(db):
    return {n: Player.objects.create(display_name=n) for n in ["Andrew", "Elise", "Jeff", "Sam"]}


@pytest.fixture
def record(published_version):
    """record({"Andrew": (score, rank, winner), ...}, status="completed") -> session"""

    def _record(results: dict, players, status="completed", outcome="final"):
        seated = [players[name] for name in results]
        session = create_session(published_version, seated)
        _clock[0] += timedelta(days=1)
        GameSession.objects.filter(pk=session.pk).update(
            status=status, outcome=outcome if status == "completed" else "",
            ended_at=_clock[0] if status == "completed" else None,
        )
        for name, (score, rank, winner) in results.items():
            SessionPlayer.objects.filter(session=session, player=players[name]).update(
                final_score=score, rank=rank, is_winner=winner
            )
        return session

    return _record


def _by_name(rows):
    return {s.player.display_name: s for s in rows}


def test_basic_totals(players, record):
    record({"Andrew": (1200, 1, True), "Elise": (800, 2, False)}, players)
    record({"Andrew": (-200, 2, False), "Elise": (400, 1, True), "Jeff": (-500, 3, False)}, players)
    stats = _by_name(services.compute_player_stats())
    a, e, j = stats["Andrew"], stats["Elise"], stats["Jeff"]
    assert (a.games, a.wins, a.losses, a.points, a.high) == (2, 1, 1, 1000, 1200)
    assert a.win_pct == 0.5 and a.average == 500
    assert (e.games, e.wins, e.points) == (2, 1, 1200)
    assert (j.games, j.wins, j.points, j.high) == (1, 0, -500, -500)  # negative scores count
    assert "Sam" not in stats  # never played


def test_only_completed_games_count(players, record):
    record({"Andrew": (500, 1, True), "Elise": (100, 2, False)}, players)
    record({"Andrew": (900, 1, True), "Elise": (0, 2, False)}, players, status="abandoned")
    record({"Andrew": (900, 1, True), "Elise": (0, 2, False)}, players, status="paused")
    assert _by_name(services.compute_player_stats())["Andrew"].games == 1


def test_ties_give_every_tied_player_a_win(players, record):
    record({"Andrew": (600, 1, True), "Elise": (600, 1, True), "Jeff": (100, 3, False)}, players)
    stats = _by_name(services.compute_player_stats())
    assert stats["Andrew"].wins == stats["Elise"].wins == 1


def test_no_winner_game_counts_as_played_and_lost(players, record):
    record({"Andrew": (0, 1, False), "Elise": (-100, 2, False)}, players, outcome="no_winner")
    stats = _by_name(services.compute_player_stats())
    assert (stats["Andrew"].games, stats["Andrew"].wins) == (1, 0)


def test_streaks_skip_games_not_played_and_include_ties(players, record):
    p = players
    record({"Andrew": (1, 1, True), "Elise": (0, 2, False)}, p)           # A win (1)
    record({"Elise": (5, 1, True), "Jeff": (0, 2, False)}, p)             # A absent – streak survives
    record({"Andrew": (3, 1, True), "Jeff": (3, 1, True)}, p)             # A tie win (2)
    record({"Andrew": (5, 1, True), "Elise": (1, 2, False)}, p)           # A win (3)
    record({"Andrew": (0, 2, False), "Elise": (9, 1, True)}, p)           # A loss – reset
    record({"Andrew": (7, 1, True), "Sam": (1, 2, False)}, p)             # A win (1)
    a = _by_name(services.compute_player_stats())["Andrew"]
    assert (a.longest_streak, a.current_streak) == (3, 1)


def test_leaderboard_ranks_by_wins_then_win_pct(players, record):
    p = players
    record({"Andrew": (1, 1, True), "Elise": (0, 2, False)}, p)
    record({"Andrew": (1, 1, True), "Elise": (0, 2, False)}, p)
    record({"Andrew": (0, 2, False), "Elise": (1, 1, True)}, p)
    record({"Jeff": (1, 1, True), "Sam": (0, 2, False)}, p)
    record({"Jeff": (1, 1, True), "Sam": (0, 2, False)}, p)
    rows = services.leaderboard("wins")
    # Andrew 2/3 and Jeff 2/2 both have 2 wins; Jeff ranks first on win %, both share rank 1 by wins.
    assert [s.player.display_name for s in rows] == ["Jeff", "Andrew", "Elise", "Sam"]
    assert [s.rank for s in rows] == [1, 1, 3, 4]


def test_default_ranking_is_average_points_per_game(players, record):
    p = players
    # Andrew: 3 games, 3,000 total (1,000 avg). Jeff: 1 game, 1,500 (1,500 avg). Elise: 1,000 total over 4.
    record({"Andrew": (1000, 1, True), "Elise": (400, 2, False)}, p)
    record({"Andrew": (1000, 1, True), "Elise": (200, 2, False)}, p)
    record({"Andrew": (1000, 2, False), "Elise": (1200, 1, True)}, p)
    record({"Jeff": (1500, 1, True), "Elise": (-800, 2, False)}, p)
    rows = services.leaderboard()
    assert [s.player.display_name for s in rows] == ["Jeff", "Andrew", "Elise"]
    assert [s.rank for s in rows] == [1, 2, 3]
    assert [s.player.display_name for s in services.all_time_leaders(rows)] == ["Jeff"]


def test_leaderboard_other_sorts(players, record):
    p = players
    record({"Andrew": (2000, 1, True), "Elise": (100, 2, False)}, p)
    record({"Elise": (900, 1, True), "Jeff": (800, 2, False)}, p)
    record({"Elise": (900, 1, True), "Jeff": (100, 2, False)}, p)
    by_points = [s.player.display_name for s in services.leaderboard("points")]
    assert by_points == ["Andrew", "Elise", "Jeff"]
    by_games = [s.player.display_name for s in services.leaderboard("games")]
    assert by_games[0] == "Elise"
    # Unknown sort falls back to average: Andrew 2,000, Elise 633, Jeff 450.
    assert [s.player.display_name for s in services.leaderboard("bogus")] == ["Andrew", "Elise", "Jeff"]


def test_archived_players_hidden_unless_requested(players, record):
    record({"Andrew": (1, 1, True), "Elise": (0, 2, False)}, players)
    players["Elise"].is_archived = True
    players["Elise"].save()
    assert [s.player.display_name for s in services.leaderboard()] == ["Andrew"]
    assert len(services.leaderboard(include_archived=True)) == 2


def test_head_to_head(players, record):
    p = players
    record({"Andrew": (9, 1, True), "Elise": (5, 2, False), "Jeff": (1, 3, False)}, p)
    record({"Andrew": (2, 2, False), "Elise": (8, 1, True)}, p)
    record({"Andrew": (4, 1, True), "Elise": (4, 1, True)}, p)
    h2h = services.head_to_head()
    ae, ea = h2h[(p["Andrew"].pk, p["Elise"].pk)], h2h[(p["Elise"].pk, p["Andrew"].pk)]
    assert (ae.wins, ae.losses, ae.ties, ae.games) == (1, 1, 1, 3)
    assert (ea.wins, ea.losses, ea.ties) == (1, 1, 1)
    ej = h2h[(p["Elise"].pk, p["Jeff"].pk)]
    assert (ej.wins, ej.losses) == (1, 0)
    assert (p["Sam"].pk, p["Andrew"].pk) not in h2h


def test_head_to_head_uses_rank_so_sudden_death_wins_count(players, record):
    # Sudden Death winner had the lower score but rank 1.
    record({"Andrew": (-100, 1, True), "Elise": (0, 2, False)}, players, outcome="sudden_death")
    rec = services.head_to_head()[(players["Andrew"].pk, players["Elise"].pk)]
    assert rec.wins == 1


def test_matrix_and_player_report(players, record):
    p = players
    record({"Andrew": (9, 1, True), "Elise": (5, 2, False)}, p)
    matrix = services.head_to_head_matrix([p["Andrew"], p["Elise"]])
    assert matrix[0]["cells"][0] is None and matrix[0]["cells"][1].wins == 1
    report = services.player_report(p["Elise"])
    assert report["stats"].games == 1 and report["opponents"][0]["record"].losses == 1
    assert services.player_report(p["Sam"])["stats"].games == 0


def test_score_records_find_best_and_worst_single_game(players, record):
    assert services.score_records() == {"high": None, "low": None}
    first = record({"Andrew": (1200, 1, True), "Elise": (800, 2, False)}, players)
    record({"Jeff": (1200, 1, True), "Sam": (-700, 2, False)}, players)  # ties the high, sets a new low
    records = services.score_records()
    assert records["high"].player.display_name == "Andrew" and records["high"].session == first
    assert (records["low"].player.display_name, records["low"].final_score) == ("Sam", -700)

