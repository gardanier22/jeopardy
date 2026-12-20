import pytest
from django.urls import reverse

from apps.play.models import GameSession
from apps.play.services import create_session, start_session
from apps.players.models import Player

pytestmark = pytest.mark.django_db


@pytest.fixture
def host_client(client, host):
    client.force_login(host)
    return client


@pytest.fixture
def live(published_version, make_players):
    return start_session(create_session(published_version, make_players(3), {"timer_seconds": None}))


def _setup_post(version, players, **extra):
    data = {
        "version": version.pk, "players": [p.pk for p in players],
        "allow_negative_scores": "1", "allow_skip": "on", "timer_seconds": "",
        "daily_double_wager_rule": "traditional",
    }
    data.update(extra)
    return data


# --- Setup ------------------------------------------------------------------


def test_setup_page_lists_published_games_and_active_players(host_client, published_version, make_players):
    make_players(2)
    Player.objects.create(display_name="Hidden", is_archived=True)
    html = host_client.get(reverse("play:setup")).content.decode()
    assert "Demo: Quick Winter Game" in html and "Player 1" in html and "Hidden" not in html


def test_start_game_in_seating_order_with_rules(host_client, published_version, make_players):
    a, b, c = make_players(3)
    response = host_client.post(reverse("play:setup"), _setup_post(published_version, [c, a, b], timer_seconds="20"))
    session = GameSession.objects.get()
    assert response["Location"] == reverse("play:host", args=[session.pk])
    assert session.status == "active"
    assert [s.player for s in session.seats.order_by("seat")] == [c, a, b]
    assert session.rules["allow_negative_scores"] is True and session.rules["timer_seconds"] == 20


@pytest.mark.parametrize("count", [1, 8])
def test_setup_rejects_wrong_player_count(host_client, published_version, make_players, count):
    response = host_client.post(reverse("play:setup"), _setup_post(published_version, make_players(count)))
    assert response.status_code == 200 and not GameSession.objects.exists()
    assert "between 2 and 7 players" in response.content.decode()


def test_setup_rejects_duplicate_player_ids(host_client, published_version, make_players):
    a, b = make_players(2)
    data = _setup_post(published_version, [a, b])
    data["players"] = [a.pk, a.pk, b.pk]
    host_client.post(reverse("play:setup"), data)
    assert not GameSession.objects.exists()


def test_setup_rejects_drafts(host_client, published_version, make_players):
    from apps.games.services import start_new_version

    draft = start_new_version(published_version)
    host_client.post(reverse("play:setup"), _setup_post(draft, make_players(2)))
    assert not GameSession.objects.exists()


def test_quick_add_player_from_setup(host_client):
    response = host_client.post(reverse("play:quick_add_player"), {"display_name": "Aunt May", "color": "#FF6B6B"})
    assert response.status_code == 200 and "Aunt May" in response.content.decode()
    duplicate = host_client.post(reverse("play:quick_add_player"), {"display_name": "aunt may", "color": "#FF6B6B"})
    assert duplicate["HX-Retarget"] == "#quick-add-error"
    assert Player.objects.count() == 1


# --- Host actions -----------------------------------------------------------


def test_host_action_returns_panel_and_reports_errors(host_client, live):
    url = reverse("play:action", args=[live.pk])
    html = host_client.post(url, {"action": "open_clue", "key": "J-1-0"}, HTTP_HX_REQUEST="true").content.decode()
    assert "Six-sided ice crystals" in html and "What are snowflakes?" in html
    html = host_client.post(url, {"action": "open_clue", "key": "J-1-1"}, HTTP_HX_REQUEST="true").content.decode()
    assert "Finish the open clue first" in html
    html = host_client.post(url, {"action": "bogus"}, HTTP_HX_REQUEST="true").content.decode()
    assert "Unknown action" in html


def test_host_action_without_javascript_redirects(host_client, live):
    response = host_client.post(reverse("play:action", args=[live.pk]), {"action": "pause"})
    assert response["Location"] == reverse("play:host", args=[live.pk])
    live.refresh_from_db()
    assert live.status == "paused"


def test_finishing_redirects_to_results(host_client, live):
    response = host_client.post(reverse("play:action", args=[live.pk]), {"action": "end"}, HTTP_HX_REQUEST="true")
    assert response["HX-Redirect"] == reverse("play:results", args=[live.pk])
    page = host_client.get(reverse("play:results", args=[live.pk])).content.decode()
    assert "Final standings" in page
    assert host_client.get(reverse("play:host", args=[live.pk]))["Location"] == reverse("play:results", args=[live.pk])


def test_get_cannot_trigger_actions(host_client, live):
    assert host_client.get(reverse("play:action", args=[live.pk]) + "?action=end").status_code == 405


# --- Display ----------------------------------------------------------------


def test_display_fragment_only_sends_changes(host_client, live):
    url = reverse("play:display_fragment", args=[live.pk])
    live.refresh_from_db()
    assert host_client.get(url, {"rev": live.revision}).status_code == 204
    host_client.post(reverse("play:action", args=[live.pk]), {"action": "open_clue", "key": "J-1-0"})
    response = host_client.get(url, {"rev": live.revision})
    assert response.status_code == 200 and "SIX-SIDED" not in response.content.decode()  # CSS uppercases
    assert "Six-sided ice crystals" in response.content.decode()


def test_display_hides_daily_double_location_and_responses(host_client, live):
    html = host_client.get(reverse("play:display", args=[live.pk])).content.decode()
    assert "dd-dot" not in html and "What is" not in html


def test_display_requires_login(client, live):
    assert client.get(reverse("play:display", args=[live.pk])).status_code == 302


# --- Phase 5 polish ---------------------------------------------------------


def test_scoring_action_returns_toast(host_client, live):
    url = reverse("play:action", args=[live.pk])
    host_client.post(url, {"action": "open_clue", "key": "J-1-1"}, HTTP_HX_REQUEST="true")
    seat = live.seats.order_by("seat").first()
    html = host_client.post(url, {"action": "judge", "seat": seat.pk, "correct": "1"}, HTTP_HX_REQUEST="true").content.decode()
    assert 'class="toast is-up"' in html and "+$200" in html


def test_clue_zooms_from_its_board_square(live):
    from apps.play import engine, presenters

    engine.open_clue(live, "J-2-0")  # third column, top row of a 3x3 board
    live.refresh_from_db()
    clue = presenters.context(live)["clue"]
    assert (clue["origin_x"], clue["origin_y"]) == (83.3, 37.5)


def test_display_marks_animated_parts(host_client, live):
    html = host_client.get(reverse("play:display", args=[live.pk])).content.decode()
    assert 'data-anim="round"' in html and 'data-anim="screen"' in html and "data-anim-num" in html


def test_host_shows_display_link(host_client, live):
    html = host_client.get(reverse("play:host", args=[live.pk])).content.decode()
    assert f"/play/{live.pk}/display/" in html and "other device?" in html


# --- Deleting past games ----------------------------------------------------


def test_delete_finished_game_removes_it_from_history_and_stats(host_client, live):
    from apps.play import engine
    from apps.play.models import FinalEntry, ScoreEvent, SessionPlayer
    from apps.stats.services import leaderboard

    seats = list(live.seats.order_by("seat"))
    engine.open_clue(live, "J-1-1")
    engine.judge(live, seats[0].pk, True)
    engine.undo_last(live)                      # correction that points at another event
    engine.adjust_score(live, seats[1].pk, 300)
    engine.end_early(live)
    engine.correct_completed_game(live, seats[2].pk, 500, "practice")
    assert leaderboard()

    response = host_client.post(reverse("play:delete", args=[live.pk]), follow=True)
    assert "no longer counts" in response.content.decode()
    assert not GameSession.objects.exists()
    assert not SessionPlayer.objects.exists() and not ScoreEvent.objects.exists()
    assert not FinalEntry.objects.exists()
    assert leaderboard() == []
    assert Player.objects.count() == 3  # players themselves are kept


def test_delete_abandoned_game(host_client, live):
    from apps.play import engine

    engine.abandon(live)
    host_client.post(reverse("play:delete", args=[live.pk]))
    assert not GameSession.objects.exists()


def test_cannot_delete_game_in_progress(host_client, live):
    host_client.post(reverse("play:delete", args=[live.pk]))
    assert GameSession.objects.filter(pk=live.pk).exists()


def test_delete_requires_post_and_login(host_client, live):
    from django.test import Client

    from apps.play import engine

    engine.end_early(live)
    assert host_client.get(reverse("play:delete", args=[live.pk])).status_code == 405
    assert Client().post(reverse("play:delete", args=[live.pk])).status_code == 302  # not signed in
    assert GameSession.objects.filter(pk=live.pk).exists()


def test_delete_buttons_ask_for_confirmation(host_client, live):
    from apps.play import engine

    engine.end_early(live)
    for url in (reverse("stats:history"), reverse("play:results", args=[live.pk])):
        html = host_client.get(url).content.decode()
        assert "Delete game" in html and "confirm(" in html and "cannot be undone" in html


# --- Contestant bios (host only) --------------------------------------------


def test_bios_show_on_host_screen_only_for_seated_players(host_client, live):
    seated = [s.player for s in live.seats.order_by("seat")]
    seated[0].bio = "Our returning champion is a software engineer from Chicago, Illinois."
    seated[0].save()
    outsider = Player.objects.create(display_name="Not Playing", bio="Should never appear tonight.")

    html = host_client.get(reverse("play:host", args=[live.pk])).content.decode()
    assert "software engineer from Chicago" in html and "Start intros" in html
    assert "Should never appear tonight" not in html and outsider.display_name not in html
    assert html.count("No bio yet.") >= 2  # the other seated players

    # Still there after a host action re-renders the panel.
    panel = host_client.post(
        reverse("play:action", args=[live.pk]), {"action": "open_clue", "key": "J-0-0"}, HTTP_HX_REQUEST="true"
    ).content.decode()
    assert "software engineer from Chicago" in panel


def test_bios_never_reach_the_tv(host_client, live):
    seat = live.seats.first()
    seat.player.bio = "Secret host notes"
    seat.player.save()
    assert "Secret host notes" not in host_client.get(reverse("play:display", args=[live.pk])).content.decode()
    live.refresh_from_db()
    frag = host_client.get(reverse("play:display_fragment", args=[live.pk]), {"rev": -1}).content.decode()
    assert "Secret host notes" not in frag


def test_tv_tells_players_to_make_their_wagers(host_client, live):
    from apps.play import engine

    seat = live.seats.first()
    engine.adjust_score(live, seat.pk, 500)
    engine.next_round(live)
    engine.next_round(live)
    html = host_client.get(reverse("play:display", args=[live.pk])).content.decode()
    assert "Players, make your wagers!" in html and "making their wagers" not in html



# --- TV introductions and Final Jeopardy two-step reveal --------------------


def test_intros_walk_through_contestants_on_tv_in_picking_order(host_client, live):
    seats = list(live.seats.order_by("seat"))
    seats[1].player.bio = "Second contestant bio"
    seats[1].player.save()
    act = reverse("play:action", args=[live.pk])
    tv = reverse("play:display", args=[live.pk])

    host_client.post(act, {"action": "intro_start"})
    assert seats[0].player.display_name in host_client.get(tv).content.decode()
    assert "Introducing" in host_client.get(tv).content.decode()

    host_client.post(act, {"action": "intro_next"})
    tv_html = host_client.get(tv).content.decode()
    host_html = host_client.get(reverse("play:host", args=[live.pk])).content.decode()
    assert "contestant 2 of 3" in tv_html and "Second contestant bio" not in tv_html  # bio stays on host
    assert "Second contestant bio" in host_html and "2 of 3" in host_html

    # The board can't be used mid-intro.
    html = host_client.post(act, {"action": "open_clue", "key": "J-0-0"}, HTTP_HX_REQUEST="true").content.decode()
    assert "Finish the introductions first" in html

    host_client.post(act, {"action": "intro_next"})
    host_client.post(act, {"action": "intro_next"})  # past the last one -> back to the board
    live.refresh_from_db()
    assert "intro" not in live.live_state and live.live_state["intros_done"] == 1
    assert "Introducing" not in host_client.get(tv).content.decode()


def test_final_answer_then_wager_reveal(host_client, live):
    from apps.play import engine
    from apps.play.models import FinalEntry

    a, b, c = live.seats.order_by("seat")
    engine.adjust_score(live, a.pk, 1000)
    engine.adjust_score(live, b.pk, 600)
    engine.next_round(live)
    engine.next_round(live)
    engine.submit_final_wager(live, a.pk, 400)
    engine.submit_final_wager(live, b.pk, 250)
    engine.show_final_clue(live)
    engine.collect_final_responses(live)
    engine.submit_final_response(live, a.pk, "What is Hanukkah?")
    engine.submit_final_response(live, b.pk, "What is Kwanzaa?")
    engine.start_final_judging(live)
    act = reverse("play:action", args=[live.pk])
    tv = reverse("play:display", args=[live.pk])

    host_client.post(act, {"action": "final_show", "seat": a.pk})
    html = host_client.get(tv).content.decode()
    assert "What is Hanukkah?" in html and "Wager: ?" in html and "$400" not in html

    host_client.post(act, {"action": "final_judge", "seat": a.pk, "correct": "1"})
    html = host_client.get(tv).content.decode()
    assert "+$400" in html and "Wager: ?" not in html

    # Judging without showing first reveals both at once.
    host_client.post(act, {"action": "final_judge", "seat": b.pk, "correct": "0"})
    html = host_client.get(tv).content.decode()
    assert "What is Kwanzaa?" in html and "$250" in html
    assert FinalEntry.objects.get(seat=b).is_correct is False


def test_final_reveals_lowest_first_and_shows_correct_response_after_first_correct(host_client, live):
    from apps.play import engine
    from apps.play.models import GameSession

    a, b, c = live.seats.order_by("seat")
    engine.adjust_score(live, a.pk, 1000)  # leader
    engine.adjust_score(live, b.pk, 300)
    engine.adjust_score(live, c.pk, 600)
    engine.next_round(live)
    engine.next_round(live)
    for seat, wager in ((a, 500), (b, 300), (c, 100)):
        engine.submit_final_wager(live, seat.pk, wager)
    engine.show_final_clue(live)
    engine.collect_final_responses(live)
    for seat in (a, b, c):
        engine.submit_final_response(live, seat.pk, f"Answer from {seat.player}")
    engine.start_final_judging(live)
    live.refresh_from_db()
    correct = engine.round_data(live, GameSession.Stage.FINAL)["categories"][0]["clues"][0]["response"]
    act = reverse("play:action", args=[live.pk])
    tv = reverse("play:display", args=[live.pk])

    host = host_client.get(reverse("play:host", args=[live.pk])).content.decode()
    order = [host.index(f"Answer from {seat.player}") for seat in (b, c, a)]
    assert order == sorted(order)  # $300, $600, then the $1,000 leader

    host_client.post(act, {"action": "final_judge", "seat": b.pk, "correct": "0"})
    assert correct not in host_client.get(tv).content.decode()  # nobody right yet

    host_client.post(act, {"action": "final_judge", "seat": c.pk, "correct": "1"})
    html = host_client.get(tv).content.decode()
    assert correct in html  # shown as soon as someone gets it right…
    tv_order = [html.index(f"Answer from {seat.player}") for seat in (b, c)]
    assert tv_order == sorted(tv_order)

    # …and the order stays put after scores change.
    host = host_client.get(reverse("play:host", args=[live.pk])).content.decode()
    order = [host.index(f"Answer from {seat.player}") for seat in (b, c, a)]
    assert order == sorted(order)
