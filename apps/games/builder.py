"""
Saves the game builder page in one go.

The builder posts every editable field of a draft at once, named by database id:
    cat-<id>-title
    clue-<id>-value / clue-<id>-clue / clue-<id>-response / clue-<id>-dd
    round-<id>-dd                    (number of Daily Doubles required)
    rule-<name>                      (default play rules)
Only ids that belong to this draft are touched, so a tampered form can't edit
other games.
"""

from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import Category, Clue, GameVersion, LockedContentError, Round
from .rules import MAX_CLUE_VALUE, PlayRules


@dataclass
class SaveResult:
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _int(value: str, label: str, errors: list[str], *, minimum: int = 0, maximum: int = MAX_CLUE_VALUE):
    try:
        number = int(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        errors.append(f"{label}: “{value}” isn't a whole number.")
        return None
    if not minimum <= number <= maximum:
        errors.append(f"{label}: must be between {minimum:,} and {maximum:,}.")
        return None
    return number


@transaction.atomic
def save_builder(version: GameVersion, data) -> SaveResult:
    version = GameVersion.objects.select_for_update().get(pk=version.pk)
    if version.is_locked:
        raise LockedContentError("Published versions can't be edited.")
    result = SaveResult()

    rounds = {r.pk: r for r in Round.objects.filter(version=version)}
    categories = {c.pk: c for c in Category.objects.filter(round__version=version)}
    clues = {c.pk: c for c in Clue.objects.filter(category__round__version=version).select_related("category__round")}

    # Rounds: required Daily Double count
    changed_rounds = []
    for pk, rnd in rounds.items():
        key = f"round-{pk}-dd"
        if key in data and rnd.is_board:
            total = rnd.categories.count() * len(rnd.values)
            n = _int(data[key], f"{rnd.get_kind_display()} Daily Doubles", result.errors, maximum=total)
            if n is not None and n != rnd.daily_double_count:
                rnd.daily_double_count = n
                changed_rounds.append(rnd)
    for rnd in changed_rounds:
        rnd.save()

    # Category titles
    changed_cats = []
    for pk, cat in categories.items():
        key = f"cat-{pk}-title"
        if key in data:
            title = " ".join(data[key].split())[:80]
            if title != cat.title:
                cat.title = title
                changed_cats.append(cat)
    Category.objects.bulk_update(changed_cats, ["title"])

    # Clues
    changed_clues = []
    for pk, clue in clues.items():
        prefix = f"clue-{pk}-"
        if f"{prefix}clue" not in data:
            continue
        is_board = clue.category.round.is_board
        new_text = data[f"{prefix}clue"].strip()
        new_response = data.get(f"{prefix}response", "").strip()[:300]
        new_dd = is_board and data.get(f"{prefix}dd") == "on"
        new_value = clue.value
        if is_board and f"{prefix}value" in data:
            where = f"{clue.category.round.get_kind_display()} – {clue.category.title or 'column ' + str(clue.category.position + 1)} – row {clue.position + 1}"
            parsed = _int(data[f"{prefix}value"], where, result.errors, minimum=1)
            new_value = parsed if parsed is not None else clue.value
        if (new_text, new_response, new_dd, new_value) != (
            clue.clue_text, clue.response_text, clue.is_daily_double, clue.value
        ):
            clue.clue_text, clue.response_text = new_text, new_response
            clue.is_daily_double, clue.value = new_dd, new_value
            changed_clues.append(clue)
    Clue.objects.bulk_update(changed_clues, ["clue_text", "response_text", "is_daily_double", "value"])

    # Default play rules
    if "rule-daily_double_wager_rule" in data:
        timer_raw = (data.get("rule-timer_seconds") or "").strip()
        try:
            rules = PlayRules(
                allow_negative_scores=data.get("rule-allow_negative_scores") == "on",
                allow_skip=data.get("rule-allow_skip") == "on",
                timer_seconds=int(timer_raw) if timer_raw else None,
                daily_double_wager_rule=data["rule-daily_double_wager_rule"],
            )
        except (ValueError, ValidationError) as exc:
            messages = exc.messages if isinstance(exc, ValidationError) else ["Timer must be a number of seconds."]
            result.errors.extend(f"Rules: {m}" for m in messages)
        else:
            for name, value in rules.to_dict().items():
                setattr(version, name, value)
            version.save()
    else:
        version.save()  # bump updated_at

    version.template.save(update_fields=["updated_at"])
    return result
