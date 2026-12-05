"""
Load a game from a JSON document (the format used in demo_data/games/).

Format (abbreviated):
{
  "title": "...", "description": "...", "tags": ["Christmas"],
  "rules": {"allow_negative_scores": true, "timer_seconds": null, ...},
  "rounds": {
    "J":  {"values": [100, ...], "daily_double_count": 1,
           "categories": [{"title": "...", "clues": [{"clue": "...", "response": "...",
                                                       "daily_double": false, "value": 100}]}]},
    "DJ": {...same shape...},
    "FJ": {"category": "...", "clue": "...", "response": "..."},
    "SD": [{"clue": "...", "response": "..."}]          # optional
  }
}
A clue's "value" is optional and defaults to the round's value for that row.
"""

from django.core.exceptions import ValidationError
from django.db import transaction

from .models import GameTemplate, Round, Tag
from .rules import PlayRules
from .services import BoardShape, ValidationReport, create_template, publish_version


@transaction.atomic
def import_game(data: dict, publish: bool = True) -> tuple[GameTemplate, ValidationReport | None]:
    rounds = data["rounds"]
    shapes = {
        kind: BoardShape(
            category_count=len(rounds[kind]["categories"]),
            values=list(rounds[kind]["values"]),
            daily_double_count=rounds[kind].get("daily_double_count", 0),
        )
        for kind in (Round.Kind.JEOPARDY, Round.Kind.DOUBLE)
    }
    sd = rounds.get("SD", [])
    template = create_template(
        data["title"], data.get("description", ""), shapes=shapes, sudden_death_clues=len(sd)
    )
    for name in data.get("tags", []):
        tag, _ = Tag.objects.get_or_create(name=name)
        template.tags.add(tag)

    version = template.versions.get()
    rules = PlayRules.from_dict(data.get("rules"))
    for field, value in rules.to_dict().items():
        setattr(version, field, value)
    version.save()

    by_kind = {r.kind: r for r in version.rounds.all()}
    for kind in (Round.Kind.JEOPARDY, Round.Kind.DOUBLE):
        rnd = by_kind[kind]
        for cat, cat_data in zip(rnd.categories.all(), rounds[kind]["categories"]):
            cat.title = cat_data["title"]
            cat.save()
            clue_rows = cat_data["clues"]
            if len(clue_rows) != len(rnd.values):
                raise ValidationError(f"'{cat.title}' needs {len(rnd.values)} clues.")
            for clue, row in zip(cat.clues.all(), clue_rows):
                clue.clue_text = row["clue"]
                clue.response_text = row["response"]
                clue.is_daily_double = bool(row.get("daily_double"))
                clue.value = row.get("value", clue.value)
                clue.save()

    final_cat = by_kind[Round.Kind.FINAL].categories.get()
    final_cat.title = rounds["FJ"]["category"]
    final_cat.save()
    final_clue = final_cat.clues.get()
    final_clue.clue_text = rounds["FJ"]["clue"]
    final_clue.response_text = rounds["FJ"]["response"]
    final_clue.save()

    if sd:
        for clue, row in zip(by_kind[Round.Kind.SUDDEN_DEATH].categories.get().clues.all(), sd):
            clue.clue_text, clue.response_text = row["clue"], row["response"]
            clue.save()

    report = None
    if publish:
        report = publish_version(version)
        if not report.ok:
            raise ValidationError(report.errors)
    return template, report
