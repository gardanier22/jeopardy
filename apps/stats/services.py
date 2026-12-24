"""
All statistics are calculated on demand from completed games (`SessionPlayer`
results). Nothing here is stored, so corrections and new games are reflected
immediately and nobody ever types a total in by hand.

Definitions (see docs/ARCHITECTURE.md §7):
  games played  – completed games the player sat in
  wins          – games where they were a winner (ties for first all count as wins)
  win %         – wins ÷ games played
  total points  – sum of their FINAL score in each game (not every scoring event)
  longest streak– most consecutive wins in games they played (missed games don't break it)
  head-to-head  – for two players, games both played: who finished with the better rank
"""

from collections import defaultdict
from dataclasses import dataclass, field

from apps.play.models import FinalEntry, GameSession, ScoreEvent, SessionPlayer
from apps.players.models import Player


@dataclass
class PlayerStats:
    player: Player
    games: int = 0
    wins: int = 0
    points: int = 0
    high: int | None = None
    longest_streak: int = 0
    current_streak: int = 0
    last_played: object = None
    results: list = field(default_factory=list)  # SessionPlayer rows, oldest first
    rank: int | None = None

    @property
    def losses(self) -> int:
        return self.games - self.wins

    @property
    def win_pct(self) -> float:
        return self.wins / self.games if self.games else 0.0

    @property
    def average(self) -> float:
        return self.points / self.games if self.games else 0.0


SORTS = {
    # key: (label, function returning a sort tuple – bigger is better)
    # Default: average points per game, so a player isn't ahead just for playing more games.
    "average": ("Average score", lambda s: (round(s.average, 6), s.games, s.wins)),
    "wins": ("Wins", lambda s: (s.wins, s.win_pct, s.points)),
    "win_pct": ("Win %", lambda s: (round(s.win_pct, 6), s.games, s.wins)),
    "points": ("Total points", lambda s: (s.points, s.wins)),
    "games": ("Games played", lambda s: (s.games, s.wins)),
    "high": ("Best game", lambda s: (s.high if s.high is not None else -10**9, s.wins)),
    "streak": ("Longest streak", lambda s: (s.longest_streak, s.wins)),
}
DEFAULT_SORT = "average"


def completed_results():
    """Every seat in every completed game, oldest game first."""
    return (
        SessionPlayer.objects.filter(session__status=GameSession.Status.COMPLETED)
        .select_related("player", "session")
        .order_by("session__ended_at", "session_id", "seat")
    )


def compute_player_stats(include_archived: bool = False) -> list[PlayerStats]:
    stats: dict[int, PlayerStats] = {}
    for row in completed_results():
        if row.player.is_archived and not include_archived:
            continue
        s = stats.setdefault(row.player_id, PlayerStats(player=row.player))
        s.games += 1
        s.points += row.final_score or 0
        s.high = row.final_score if s.high is None else max(s.high, row.final_score or 0)
        s.last_played = row.session.ended_at
        s.results.append(row)
        if row.is_winner:
            s.wins += 1
            s.current_streak += 1
            s.longest_streak = max(s.longest_streak, s.current_streak)
        else:
            s.current_streak = 0
    return list(stats.values())


def leaderboard(sort: str = DEFAULT_SORT, include_archived: bool = False) -> list[PlayerStats]:
    """Players with at least one completed game, ranked (1, 1, 3 style) by the chosen stat."""
    if sort not in SORTS:
        sort = DEFAULT_SORT
    key = SORTS[sort][1]
    rows = sorted(compute_player_stats(include_archived), key=lambda s: (key(s), -s.player.pk), reverse=True)
    prev, prev_rank = None, 0
    for i, s in enumerate(rows, start=1):
        value = key(s)[0]
        s.rank = prev_rank if value == prev else i
        prev, prev_rank = value, s.rank
    return rows


def score_records(include_archived: bool = False) -> dict:
    """The best and worst single-game final scores ever (first to set a record keeps it on a tie)."""
    high = low = None
    for row in completed_results().filter(final_score__isnull=False):
        if row.player.is_archived and not include_archived:
            continue
        if high is None or row.final_score > high.final_score:
            high = row
        if low is None or row.final_score < low.final_score:
            low = row
    if low is not None and low.pk == high.pk:
        low = None  # only one result so far – nothing to compare against
    return {"high": high, "low": low}


def all_time_leaders(rows: list[PlayerStats]) -> list[PlayerStats]:
    """Player(s) with the best average score per game (ties share the title)."""
    if not rows:
        return []
    top = max(round(s.average, 6) for s in rows)
    return [s for s in rows if round(s.average, 6) == top]


@dataclass
class HeadToHead:
    wins: int = 0
    losses: int = 0
    ties: int = 0

    @property
    def games(self) -> int:
        return self.wins + self.losses + self.ties


def head_to_head(include_archived: bool = False) -> dict[tuple[int, int], HeadToHead]:
    """{(player_a, player_b): record of a against b} for every pair that has met."""
    by_session: dict[int, list[SessionPlayer]] = defaultdict(list)
    for row in completed_results():
        if row.player.is_archived and not include_archived:
            continue
        by_session[row.session_id].append(row)

    records: dict[tuple[int, int], HeadToHead] = defaultdict(HeadToHead)
    for seats in by_session.values():
        for a in seats:
            for b in seats:
                if a.player_id == b.player_id:
                    continue
                rec = records[(a.player_id, b.player_id)]
                if a.rank < b.rank:
                    rec.wins += 1
                elif a.rank > b.rank:
                    rec.losses += 1
                else:
                    rec.ties += 1
    return dict(records)


def head_to_head_matrix(players: list[Player], records=None) -> list[dict]:
    """Rows for a grid: one row per player, one cell per opponent."""
    records = head_to_head() if records is None else records
    return [
        {
            "player": a,
            "cells": [
                None if a.pk == b.pk else records.get((a.pk, b.pk), HeadToHead())
                for b in players
            ],
        }
        for a in players
    ]


@dataclass
class AnswerRecord:
    correct: int = 0
    wrong: int = 0

    @property
    def total(self) -> int:
        return self.correct + self.wrong

    @property
    def pct(self) -> float:
        return self.correct / self.total if self.total else 0.0


def answer_record(player: Player) -> AnswerRecord:
    """Right and wrong answers across completed games: clues, Daily Doubles and Final Jeopardy.

    Built from the score ledger, so it covers every game ever played. Undone answers are skipped
    (both the original and its reversal), as are manual adjustments and post-game corrections.
    """
    record = AnswerRecord()
    Kind = ScoreEvent.Kind
    events = ScoreEvent.objects.filter(
        seat__player=player,
        session__status=GameSession.Status.COMPLETED,
        kind__in=[Kind.CORRECT, Kind.INCORRECT, Kind.DAILY_DOUBLE],
        reverses__isnull=True,
        reversed_by__isnull=True,
    )
    for event in events:
        if event.kind == Kind.CORRECT:
            record.correct += 1
        elif event.kind == Kind.INCORRECT:
            record.wrong += 1
        else:  # Daily Double: the sign of the wager tells us (a $0 wager can't, so it's skipped)
            change = event.requested_delta if event.requested_delta is not None else event.delta
            if change > 0:
                record.correct += 1
            elif change < 0:
                record.wrong += 1
    finals = FinalEntry.objects.filter(
        seat__player=player, seat__session__status=GameSession.Status.COMPLETED, is_correct__isnull=False
    )
    for entry in finals:
        if entry.is_correct:
            record.correct += 1
        else:
            record.wrong += 1
    return record


def player_report(player: Player) -> dict:
    """Everything for one player's stats page."""
    mine = next((s for s in compute_player_stats(include_archived=True) if s.player.pk == player.pk), None)
    records = head_to_head(include_archived=True)
    opponents = []
    for (a, b), rec in records.items():
        if a == player.pk:
            opponents.append({"player": Player.objects.get(pk=b), "record": rec})
    opponents.sort(key=lambda o: (-o["record"].games, o["player"].display_name.lower()))
    return {
        "stats": mine or PlayerStats(player=player),
        "opponents": opponents,
        "answers": answer_record(player),
        "recent": list(reversed(mine.results))[:15] if mine else [],
    }
