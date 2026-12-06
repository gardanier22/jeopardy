"""
Session lifecycle services. Phase 2 covers creating and starting a session with
all of its safety checks; scoring and round flow arrive in Phase 3.

Every rule here is enforced on the server, so a game can't be created with an
invalid setup even if someone bypasses the setup screen.
"""

from collections.abc import Sequence

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.games.models import GameVersion
from apps.games.rules import MAX_PLAYERS, MIN_PLAYERS, PlayRules
from apps.games.services import build_snapshot
from apps.players.models import Player

from .models import GameSession, SessionPlayer


def _validate_players(players: Sequence[Player]) -> None:
    ids = [p.pk for p in players]
    if len(ids) != len(set(ids)):
        raise ValidationError("A player can only be added to a game once.")
    if not MIN_PLAYERS <= len(ids) <= MAX_PLAYERS:
        raise ValidationError(f"A game needs between {MIN_PLAYERS} and {MAX_PLAYERS} players.")
    archived = [p.display_name for p in players if p.is_archived]
    if archived:
        raise ValidationError(f"Archived players can't join a game: {', '.join(archived)}.")


@transaction.atomic
def create_session(
    version: GameVersion,
    players: Sequence[Player],
    rule_overrides: dict | None = None,
) -> GameSession:
    """Set up a new game: lock in the content snapshot, the rules, and the seating order."""
    version = GameVersion.objects.select_related("template").get(pk=version.pk)
    if not version.is_locked:
        raise ValidationError("Only published games can be played. Publish this draft first.")
    _validate_players(players)
    rules = version.default_play_rules().merged(rule_overrides)

    session = GameSession.objects.create(
        version=version,
        content_snapshot=build_snapshot(version),
        rules=rules.to_dict(),
    )
    SessionPlayer.objects.bulk_create(
        SessionPlayer(session=session, player=p, seat=i) for i, p in enumerate(players, start=1)
    )
    return session


@transaction.atomic
def start_session(session: GameSession) -> GameSession:
    session = GameSession.objects.select_for_update().get(pk=session.pk)
    if session.status != GameSession.Status.SETUP:
        raise ValidationError("This game has already started.")
    seat_count = session.seats.count()
    if not MIN_PLAYERS <= seat_count <= MAX_PLAYERS:
        raise ValidationError(f"A game needs between {MIN_PLAYERS} and {MAX_PLAYERS} players.")
    session.status = GameSession.Status.ACTIVE
    session.started_at = timezone.now()
    session.revision += 1
    session.save(update_fields=["status", "started_at", "revision"])
    return session


def play_rules(session: GameSession) -> PlayRules:
    return PlayRules.from_dict(session.rules)


@transaction.atomic
def delete_session(session: GameSession) -> str:
    """
    Permanently remove a finished or abandoned game (e.g. a practice round).
    Its seats, score history and Final Jeopardy entries go with it, so it no
    longer counts toward any statistic. Games in progress must be ended first.
    """
    session = GameSession.objects.select_for_update().get(pk=session.pk)
    if session.status not in (GameSession.Status.COMPLETED, GameSession.Status.ABANDONED):
        raise ValidationError("End or abandon this game before deleting it.")
    title = session.title
    # Undo/correction entries point at the entry they reverse (a protected link),
    # so remove those first, then everything else goes with the session.
    session.score_events.filter(reverses__isnull=False).delete()
    session.delete()
    return title
