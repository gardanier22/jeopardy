"""
Game rules.

Two kinds of rules exist:

* **Board structure** (number of categories, clues per category, point values,
  number of Daily Doubles). Stored on each `Round` of a `GameVersion`, because
  it defines the content itself.
* **Play rules** (negative scores, skipping, timer, Daily Double wager limit).
  Defaults are stored on the `GameVersion`; the host can override them when a
  game is launched, and the exact rules used are copied onto the `GameSession`.

`PlayRules` is the single definition of play rules. New rules can be added here
with a default value without breaking old sessions, because older saved rule
dictionaries simply fall back to the default for any missing key.
"""

from dataclasses import asdict, dataclass, fields

from django.core.exceptions import ValidationError

# --- Board structure defaults (traditional Jeopardy!) -----------------------

DEFAULT_CATEGORY_COUNT = 6
DEFAULT_JEOPARDY_VALUES = [100, 200, 300, 400, 500]
DEFAULT_DOUBLE_VALUES = [200, 400, 600, 800, 1000]
DEFAULT_JEOPARDY_DAILY_DOUBLES = 1
DEFAULT_DOUBLE_DAILY_DOUBLES = 2

MIN_CATEGORIES, MAX_CATEGORIES = 1, 8
MIN_CLUES, MAX_CLUES = 1, 8
MAX_CLUE_VALUE = 100_000

MIN_PLAYERS, MAX_PLAYERS = 2, 6


# --- Play rules -------------------------------------------------------------


class WagerRule:
    # Max wager = greater of player's score or the round's highest clue value.
    TRADITIONAL = "traditional"
    # Max wager = player's score only (minimum allowed is still 5, like the show,
    # handled by the game engine).
    SCORE_ONLY = "score_only"

    CHOICES = [
        (TRADITIONAL, "Traditional (score or top clue value, whichever is higher)"),
        (SCORE_ONLY, "Current score only"),
    ]
    VALUES = {TRADITIONAL, SCORE_ONLY}


@dataclass(frozen=True)
class PlayRules:
    allow_negative_scores: bool = True
    allow_skip: bool = True
    timer_seconds: int | None = None  # None = no countdown on the display
    daily_double_wager_rule: str = WagerRule.TRADITIONAL

    def __post_init__(self):
        if not isinstance(self.allow_negative_scores, bool):
            raise ValidationError("allow_negative_scores must be true or false.")
        if not isinstance(self.allow_skip, bool):
            raise ValidationError("allow_skip must be true or false.")
        if self.timer_seconds is not None and (
            not isinstance(self.timer_seconds, int) or not 3 <= self.timer_seconds <= 120
        ):
            raise ValidationError("Timer must be between 3 and 120 seconds, or off.")
        if self.daily_double_wager_rule not in WagerRule.VALUES:
            raise ValidationError("Unknown Daily Double wager rule.")

    @classmethod
    def from_dict(cls, data: dict | None) -> "PlayRules":
        data = data or {}
        known = {f.name for f in fields(cls)}
        unknown = set(data) - known
        if unknown:
            raise ValidationError(f"Unknown rule(s): {', '.join(sorted(unknown))}.")
        return cls(**data)

    def to_dict(self) -> dict:
        return asdict(self)

    def merged(self, overrides: dict | None) -> "PlayRules":
        return PlayRules.from_dict({**self.to_dict(), **(overrides or {})})
