import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError

from apps.games.services import start_new_version
from apps.play.models import GameSession, ScoreEvent, SessionPlayer
from apps.play.services import create_session, play_rules, start_session
from apps.players.models import Player

pytestmark = pytest.mark.django_db


def test_create_session_snapshots_content_rules_and_seats(published_version, make_players):
    players = make_players(3)
    session = create_session(published_version, players)

    assert session.status == GameSession.Status.SETUP
    assert session.title == "Demo: Quick Winter Game"
    assert session.content_snapshot["version_id"] == published_version.pk
    assert [s.player for s in session.seats.all()] == players
    assert [s.seat for s in session.seats.all()] == [1, 2, 3]
    # Defaults come from the game version...
    assert play_rules(session).allow_negative_scores is False
    assert play_rules(session).timer_seconds == 15


def test_host_can_override_rules_at_launch(published_version, make_players):
    session = create_session(
        published_version, make_players(2), {"allow_negative_scores": True, "timer_seconds": None}
    )
    assert play_rules(session).allow_negative_scores is True
    assert play_rules(session).timer_seconds is None


def test_invalid_rule_override_is_rejected(published_version, make_players):
    with pytest.raises(ValidationError):
        create_session(published_version, make_players(2), {"timer_seconds": 999})
    assert not GameSession.objects.exists()


@pytest.mark.parametrize("count", [0, 1, 8])
def test_player_count_must_be_two_to_seven(published_version, make_players, count):
    with pytest.raises(ValidationError, match="between 2 and 7"):
        create_session(published_version, make_players(count))
    assert not GameSession.objects.exists()


def test_duplicate_player_rejected(published_version, make_players):
    a, b = make_players(2)
    with pytest.raises(ValidationError, match="only be added to a game once"):
        create_session(published_version, [a, b, a])


def test_archived_player_rejected(published_version, make_players):
    a, b = make_players(2)
    b.is_archived = True
    b.save()
    with pytest.raises(ValidationError, match="Archived"):
        create_session(published_version, [a, b])


def test_drafts_cannot_be_played(published_version, make_players):
    draft = start_new_version(published_version)
    with pytest.raises(ValidationError, match="Only published"):
        create_session(draft, make_players(2))


def test_seven_players_allowed(published_version, make_players):
    session = create_session(published_version, make_players(7))
    assert session.seats.count() == 7


def test_database_refuses_eighth_seat_and_duplicate_player(published_version, make_players):
    """Even code that skips the service layer can't break the 7-player / no-duplicate rules."""
    players = make_players(8)
    session = create_session(published_version, players[:7])
    with pytest.raises(IntegrityError), transaction.atomic():
        SessionPlayer.objects.create(session=session, player=players[7], seat=8)
    with pytest.raises(IntegrityError), transaction.atomic():
        SessionPlayer.objects.create(session=session, player=players[0], seat=7)


def test_history_survives_later_edits(published_version, make_players):
    session = create_session(published_version, make_players(2))
    draft = start_new_version(published_version)
    cat = draft.rounds.get(kind="J").categories.get(position=0)
    cat.title = "Edited later"
    cat.save()

    session.refresh_from_db()
    assert session.content_snapshot["rounds"][0]["categories"][0]["title"] == "Winter Treats"
    with pytest.raises(ProtectedError):
        published_version.template.delete()  # played content can't be deleted


def test_players_with_history_cannot_be_deleted(published_version, make_players):
    a, b = make_players(2)
    create_session(published_version, [a, b])
    with pytest.raises(ProtectedError):
        a.delete()


def test_start_session(published_version, make_players):
    session = start_session(create_session(published_version, make_players(2)))
    assert session.status == GameSession.Status.ACTIVE and session.started_at
    assert session.revision == 1
    with pytest.raises(ValidationError):
        start_session(session)


def test_completed_session_requires_outcome(published_version, make_players):
    session = create_session(published_version, make_players(2))
    session.status = GameSession.Status.COMPLETED
    with pytest.raises(IntegrityError), transaction.atomic():
        session.save()


def test_score_is_sum_of_ledger(published_version, make_players):
    session = create_session(published_version, make_players(2))
    seat = session.seats.first()
    first = ScoreEvent.objects.create(session=session, seat=seat, kind="correct", delta=300)
    ScoreEvent.objects.create(session=session, seat=seat, kind="incorrect", delta=-100)
    ScoreEvent.objects.create(
        session=session, seat=seat, kind="correction", delta=-300, reverses=first
    )
    assert seat.current_score() == -100


def test_player_names_are_unique_ignoring_case(db):
    Player.objects.create(display_name="Grandma")
    with pytest.raises(IntegrityError), transaction.atomic():
        Player.objects.create(display_name="grandma")
