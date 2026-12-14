"""
Live and historical game sessions.

A `GameSession` is one game night's play of a specific published `GameVersion`.
It stores a JSON snapshot of the content and the play rules in effect, so it is
fully self-describing even if the library game is edited later.

Scores are never stored as a running total. Every change is a `ScoreEvent` in an
append-only ledger; a player's score is the sum of their events. Mistakes are
fixed by adding a reversing event, never by editing or deleting history.
"""

from django.db import models
from django.db.models import Q, Sum

from apps.games.models import GameVersion
from apps.games.rules import MAX_PLAYERS
from apps.players.models import Player


class GameSession(models.Model):
    class Status(models.TextChoices):
        SETUP = "setup", "Setting up"
        ACTIVE = "active", "In progress"
        PAUSED = "paused", "Paused"
        COMPLETED = "completed", "Completed"
        ABANDONED = "abandoned", "Abandoned"

    class Stage(models.TextChoices):
        JEOPARDY = "J", "Jeopardy!"
        DOUBLE = "DJ", "Double Jeopardy!"
        FINAL = "FJ", "Final Jeopardy!"
        SUDDEN_DEATH = "SD", "Sudden Death"  # older games only
        FINISHED = "END", "Finished"

    class Outcome(models.TextChoices):
        FINAL_JEOPARDY = "final", "Decided by Final Jeopardy"
        NO_FINAL = "no_final", "Decided after Double Jeopardy (nobody above $0)"
        ENDED_EARLY = "ended_early", "Ended early by host"
        # Sudden Death was removed in a later version; kept so older games still display.
        SUDDEN_DEATH = "sudden_death", "Decided by Sudden Death"
        NO_WINNER = "no_winner", "No winner (everyone missed Sudden Death)"

    # Only completed sessions count toward statistics.
    STATS_STATUSES = {Status.COMPLETED}

    version = models.ForeignKey(GameVersion, on_delete=models.PROTECT, related_name="sessions")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SETUP)
    stage = models.CharField(max_length=3, choices=Stage.choices, default=Stage.JEOPARDY)
    outcome = models.CharField(max_length=20, choices=Outcome.choices, blank=True)

    content_snapshot = models.JSONField()
    rules = models.JSONField()  # PlayRules.to_dict() at launch

    # What's on screen right now (open clue, wager step, Final Jeopardy step...).
    # Shared by the host and display views; see apps/play/engine.py for its shape.
    live_state = models.JSONField(default=dict, blank=True)

    # Incremented on every change so the display screen knows when to refresh.
    revision = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(status="completed") | (~Q(outcome="") & Q(ended_at__isnull=False)),
                name="completed_session_has_outcome",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} – {self.created_at:%Y-%m-%d}"

    @property
    def title(self) -> str:
        return self.content_snapshot.get("title", "Untitled game")


class SessionPlayer(models.Model):
    """A player's seat in one session, plus their result once the game is completed."""

    session = models.ForeignKey(GameSession, on_delete=models.CASCADE, related_name="seats")
    player = models.ForeignKey(Player, on_delete=models.PROTECT, related_name="seats")
    seat = models.PositiveSmallIntegerField()  # 1..6, left to right on the scoreboard

    # Results: derived from the score ledger when the game ends (and recalculated after
    # any correction). Statistics read these; nobody types them in.
    final_score = models.IntegerField(null=True, blank=True)
    rank = models.PositiveSmallIntegerField(null=True, blank=True)
    is_winner = models.BooleanField(default=False)

    class Meta:
        ordering = ["session", "seat"]
        constraints = [
            models.UniqueConstraint(fields=["session", "player"], name="player_once_per_session"),
            # Unique seats numbered 1..6 means the database itself refuses a 7th player.
            models.UniqueConstraint(fields=["session", "seat"], name="seat_unique_per_session"),
            models.CheckConstraint(
                condition=Q(seat__gte=1) & Q(seat__lte=MAX_PLAYERS), name="seat_in_range"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.player} @ {self.session}"

    def current_score(self) -> int:
        return self.score_events.aggregate(total=Sum("delta"))["total"] or 0


class SessionClue(models.Model):
    """Board state: one row per clue that has been resolved in a session."""

    class Resolution(models.TextChoices):
        ANSWERED = "answered", "Answered correctly"
        UNANSWERED = "unanswered", "No correct answer"
        SKIPPED = "skipped", "Skipped by host"

    session = models.ForeignKey(GameSession, on_delete=models.CASCADE, related_name="played_clues")
    clue_key = models.CharField(max_length=20)  # matches snapshot clue "key", e.g. "J-2-4"
    resolution = models.CharField(max_length=12, choices=Resolution.choices)
    resolved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["session", "clue_key"], name="clue_once_per_session"),
        ]


class ScoreEvent(models.Model):
    """Append-only score ledger. Score = sum of `delta` for a seat."""

    class Kind(models.TextChoices):
        CORRECT = "correct", "Correct answer"
        INCORRECT = "incorrect", "Incorrect answer"
        DAILY_DOUBLE = "daily_double", "Daily Double"
        FINAL = "final", "Final Jeopardy"
        MANUAL = "manual", "Manual adjustment"
        CORRECTION = "correction", "Correction"

    session = models.ForeignKey(GameSession, on_delete=models.CASCADE, related_name="score_events")
    seat = models.ForeignKey(SessionPlayer, on_delete=models.CASCADE, related_name="score_events")
    kind = models.CharField(max_length=15, choices=Kind.choices)
    delta = models.IntegerField()  # the change actually applied (after any $0 floor)
    requested_delta = models.IntegerField(null=True, blank=True)  # before the floor, if different
    wager = models.PositiveIntegerField(null=True, blank=True)
    clue_key = models.CharField(max_length=20, blank=True)
    note = models.CharField(max_length=200, blank=True)
    reverses = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["session", "seat"])]

    def __str__(self) -> str:
        return f"{self.seat.player} {self.delta:+} ({self.get_kind_display()})"


class FinalEntry(models.Model):
    """A player's private Final Jeopardy wager and written response."""

    seat = models.OneToOneField(SessionPlayer, on_delete=models.CASCADE, related_name="final_entry")
    wager = models.PositiveIntegerField()
    response = models.CharField(max_length=300, blank=True)
    is_correct = models.BooleanField(null=True, blank=True)  # null until the host judges it
    submitted_at = models.DateTimeField(auto_now_add=True)
    judged_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"Final entry for {self.seat.player}"
