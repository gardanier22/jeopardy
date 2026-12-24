import pytest
from django.urls import reverse

from apps.play import engine
from apps.play.services import create_session, start_session
from apps.stats.services import leaderboard

pytestmark = pytest.mark.django_db


@pytest.fixture
def host_client(client, host):
    client.force_login(host)
    return client


@pytest.fixture
def finished(published_version, make_players):
    """Two finished games: Player 1 wins both."""
    players = make_players(3)
    sessions = []
    for _ in range(2):
        s = start_session(create_session(published_version, players))
        seats = list(s.seats.order_by("seat"))
        engine.adjust_score(s, seats[0].pk, 500)
        engine.adjust_score(s, seats[1].pk, 200)
        engine.end_early(s)
        sessions.append(s)
    return players, sessions


def test_empty_pages(host_client):
    assert "No completed games yet" in host_client.get(reverse("stats:leaderboard")).content.decode()
    assert "No completed games yet" in host_client.get(reverse("stats:history")).content.decode()


def test_leaderboard_shows_champion_and_h2h(host_client, finished):
    players, _ = finished
    html = host_client.get(reverse("stats:leaderboard")).content.decode()
    assert "All-time leader" in html and "best average per game" in html and "Player 1" in html
    assert "Head-to-head" in html and "2–0" in html
    for sort in ("wins", "points", "win_pct", "games", "average", "high", "streak", "nonsense"):
        assert host_client.get(reverse("stats:leaderboard"), {"sort": sort}).status_code == 200


def test_history_filters(host_client, finished):
    players, sessions = finished
    html = host_client.get(reverse("stats:history")).content.decode()
    assert html.count('class="history-card"') == 2
    html = host_client.get(reverse("stats:history"), {"q": "nothing like this"}).content.decode()
    assert "No games match" in html
    html = host_client.get(reverse("stats:history"), {"player": players[2].pk}).content.decode()
    assert html.count('class="history-card"') == 2


def test_player_stats_page(host_client, finished):
    players, _ = finished
    html = host_client.get(reverse("stats:player", args=[players[0].pk])).content.decode()
    assert "Longest win streak" in html and "100%" in html and "$1,000" in html
    assert "Correct answers" in html and "Wrong answers" in html and "Answer accuracy" in html


def test_correction_from_results_page_updates_leaderboard(host_client, finished):
    players, sessions = finished
    url = reverse("play:correct", args=[sessions[1].pk])
    response = host_client.post(url, {"seat": sessions[1].seats.get(player=players[1]).pk, "delta": "800", "note": "Scoring mistake"}, follow=True)
    assert "recalculated" in response.content.decode() and "corrected after the game" in response.content.decode()
    rows = {r.player.pk: r for r in leaderboard()}
    assert rows[players[0].pk].wins == 1 and rows[players[1].pk].wins == 1


def test_correction_needs_note(host_client, finished):
    players, sessions = finished
    response = host_client.post(
        reverse("play:correct", args=[sessions[0].pk]),
        {"seat": sessions[0].seats.first().pk, "delta": "100", "note": ""}, follow=True,
    )
    assert "short note" in response.content.decode()


def test_dashboard_shows_top_players(host_client, finished):
    html = host_client.get(reverse("core:dashboard")).content.decode()
    assert "Full standings" in html and "Let's take a look at our categories today" in html
    assert "Highest score of all time" in html and "Lowest score of all time" in html
    assert "$500" in html and "🏆" in html
