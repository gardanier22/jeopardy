"""
Business logic for game content: creating, copying, validating, publishing and
snapshotting game versions. Views and management commands call these functions
instead of manipulating models directly, so the rules live in one place.
"""

from dataclasses import dataclass, field

from django.db import transaction
from django.db.models import Max, Prefetch, Q
from django.utils import timezone

from .models import Category, Clue, GameTemplate, GameVersion, LockedContentError, Round, Tag
from .rules import (
    DEFAULT_CATEGORY_COUNT,
    DEFAULT_DOUBLE_DAILY_DOUBLES,
    DEFAULT_DOUBLE_VALUES,
    DEFAULT_JEOPARDY_DAILY_DOUBLES,
    DEFAULT_JEOPARDY_VALUES,
    MAX_CATEGORIES,
    MAX_CLUES,
    MIN_CATEGORIES,
    MIN_CLUES,
)

SNAPSHOT_SCHEMA = 1


@dataclass
class BoardShape:
    category_count: int
    values: list[int]
    daily_double_count: int


def default_shapes() -> dict[str, BoardShape]:
    return {
        Round.Kind.JEOPARDY: BoardShape(
            DEFAULT_CATEGORY_COUNT, list(DEFAULT_JEOPARDY_VALUES), DEFAULT_JEOPARDY_DAILY_DOUBLES
        ),
        Round.Kind.DOUBLE: BoardShape(
            DEFAULT_CATEGORY_COUNT, list(DEFAULT_DOUBLE_VALUES), DEFAULT_DOUBLE_DAILY_DOUBLES
        ),
    }


# --- Creating and copying ---------------------------------------------------


@transaction.atomic
def create_template(
    title: str,
    description: str = "",
    shapes: dict[str, BoardShape] | None = None,
    sudden_death_clues: int = 1,
) -> GameTemplate:
    """Create a new game with an empty draft (v1) laid out in the given shape."""
    shapes = shapes or default_shapes()
    template = GameTemplate.objects.create(title=title, description=description)
    version = GameVersion.objects.create(template=template, number=1)

    for kind in (Round.Kind.JEOPARDY, Round.Kind.DOUBLE):
        shape = shapes[kind]
        rnd = Round.objects.create(
            version=version,
            kind=kind,
            category_count=shape.category_count,
            values=shape.values,
            daily_double_count=shape.daily_double_count,
        )
        for c in range(shape.category_count):
            cat = Category.objects.create(round=rnd, position=c)
            Clue.objects.bulk_create(
                Clue(category=cat, position=r, value=v) for r, v in enumerate(shape.values)
            )

    final = Round.objects.create(version=version, kind=Round.Kind.FINAL, category_count=1)
    Clue.objects.create(category=Category.objects.create(round=final, position=0), position=0)

    if sudden_death_clues:
        sd = Round.objects.create(version=version, kind=Round.Kind.SUDDEN_DEATH, category_count=1)
        sd_cat = Category.objects.create(round=sd, position=0, title="Sudden Death")
        Clue.objects.bulk_create(
            Clue(category=sd_cat, position=i) for i in range(sudden_death_clues)
        )
    return template


def _copy_version_content(source: GameVersion, target: GameVersion) -> None:
    for rnd in source.rounds.all():
        new_round = Round.objects.create(
            version=target,
            kind=rnd.kind,
            category_count=rnd.category_count,
            values=list(rnd.values),
            daily_double_count=rnd.daily_double_count,
        )
        for cat in rnd.categories.all():
            copy_category(cat, new_round, cat.position)


def copy_category(source: Category, into_round: Round, position: int) -> Category:
    """Copy a category and its clues into a draft round (used for reusing old content)."""
    new_cat = Category.objects.create(round=into_round, position=position, title=source.title)
    Clue.objects.bulk_create(
        Clue(
            category=new_cat,
            position=clue.position,
            value=clue.value,
            clue_text=clue.clue_text,
            response_text=clue.response_text,
            is_daily_double=clue.is_daily_double and into_round.is_board,
        )
        for clue in source.clues.all()
    )
    return new_cat


@transaction.atomic
def start_new_version(source: GameVersion, change_note: str = "") -> GameVersion:
    """Create an editable draft copied from `source`. The source is untouched."""
    template = GameTemplate.objects.select_for_update().get(pk=source.template_id)
    if template.versions.filter(status=GameVersion.Status.DRAFT).exists():
        raise LockedContentError("This game already has a draft. Finish or delete it first.")
    next_number = (template.versions.aggregate(n=Max("number"))["n"] or 0) + 1
    draft = GameVersion.objects.create(
        template=template,
        number=next_number,
        based_on=source,
        change_note=change_note,
        allow_negative_scores=source.allow_negative_scores,
        allow_skip=source.allow_skip,
        timer_seconds=source.timer_seconds,
        daily_double_wager_rule=source.daily_double_wager_rule,
    )
    _copy_version_content(source, draft)
    return draft


@transaction.atomic
def duplicate_template(template: GameTemplate, new_title: str | None = None) -> GameTemplate:
    """Create a brand-new library game from the newest version of another one."""
    source = template.versions.order_by("-number").first()
    copy = GameTemplate.objects.create(
        title=new_title or f"{template.title} (copy)", description=template.description
    )
    copy.tags.set(template.tags.all())
    version = GameVersion.objects.create(
        template=copy,
        number=1,
        based_on=source,
        change_note=f"Duplicated from {template.title} v{source.number}",
        allow_negative_scores=source.allow_negative_scores,
        allow_skip=source.allow_skip,
        timer_seconds=source.timer_seconds,
        daily_double_wager_rule=source.daily_double_wager_rule,
    )
    _copy_version_content(source, version)
    return copy


# --- Validation and publishing ----------------------------------------------


@dataclass
class ValidationReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _load(version: GameVersion) -> list[Round]:
    return list(
        version.rounds.prefetch_related(
            Prefetch("categories", queryset=Category.objects.prefetch_related("clues"))
        )
    )


def validate_version(version: GameVersion) -> ValidationReport:
    """Check that a version is complete enough to play. Errors block publishing."""
    report = ValidationReport()
    rounds = {r.kind: r for r in _load(version)}

    for kind in (Round.Kind.JEOPARDY, Round.Kind.DOUBLE, Round.Kind.FINAL):
        if kind not in rounds:
            report.errors.append(f"{Round.Kind(kind).label} round is missing.")

    for kind in (Round.Kind.JEOPARDY, Round.Kind.DOUBLE):
        rnd = rounds.get(kind)
        if not rnd:
            continue
        label = rnd.get_kind_display()
        if not MIN_CATEGORIES <= rnd.category_count <= MAX_CATEGORIES:
            report.errors.append(f"{label}: must have {MIN_CATEGORIES}–{MAX_CATEGORIES} categories.")
        if not MIN_CLUES <= len(rnd.values) <= MAX_CLUES:
            report.errors.append(f"{label}: must have {MIN_CLUES}–{MAX_CLUES} clues per category.")
        if any((not isinstance(v, int)) or v <= 0 for v in rnd.values):
            report.errors.append(f"{label}: default point values must be positive whole numbers.")

        cats = list(rnd.categories.all())
        if len(cats) != rnd.category_count:
            report.errors.append(f"{label}: expected {rnd.category_count} categories, found {len(cats)}.")

        dd_total = 0
        for cat in cats:
            col = f"{label}, column {cat.position + 1}"
            if not cat.title.strip():
                report.errors.append(f"{col}: category title is blank.")
            clues = list(cat.clues.all())
            if len(clues) != len(rnd.values):
                report.errors.append(f"{col}: expected {len(rnd.values)} clues, found {len(clues)}.")
            for clue in clues:
                where = f"{label} – {cat.title or col} – row {clue.position + 1}"
                if not clue.clue_text.strip():
                    report.errors.append(f"{where}: clue text is blank.")
                if not clue.response_text.strip():
                    report.errors.append(f"{where}: correct response is blank.")
                if not clue.value:
                    report.errors.append(f"{where}: point value is missing.")
                dd_total += clue.is_daily_double

        if dd_total != rnd.daily_double_count:
            report.errors.append(
                f"{label}: {rnd.daily_double_count} Daily Double(s) required, {dd_total} marked."
            )

    for kind in (Round.Kind.FINAL, Round.Kind.SUDDEN_DEATH):
        rnd = rounds.get(kind)
        if not rnd:
            continue
        label = rnd.get_kind_display()
        clues = [c for cat in rnd.categories.all() for c in cat.clues.all()]
        if kind == Round.Kind.FINAL:
            cats = list(rnd.categories.all())
            if len(cats) != 1 or len(clues) != 1:
                report.errors.append(f"{label}: must have exactly one category and one clue.")
            elif not cats[0].title.strip():
                report.errors.append(f"{label}: category title is blank.")
        for clue in clues:
            if clue.is_daily_double:
                report.errors.append(f"{label}: Daily Doubles are only allowed on the boards.")
            has_clue, has_response = bool(clue.clue_text.strip()), bool(clue.response_text.strip())
            # Sudden Death slots are optional: blank is fine, half-filled is not.
            optional_blank = kind == Round.Kind.SUDDEN_DEATH and not has_clue and not has_response
            if not optional_blank and not (has_clue and has_response):
                report.errors.append(f"{label}: question {clue.position + 1} needs a clue and a response.")

    if Round.Kind.SUDDEN_DEATH not in rounds or not any(
        c.clue_text.strip()
        for cat in rounds[Round.Kind.SUDDEN_DEATH].categories.all()
        for c in cat.clues.all()
    ):
        report.warnings.append(
            "No Sudden Death question. If every player finishes Double Jeopardy at $0 or below, "
            "the host will need to type one in during the game."
        )
    return report


@transaction.atomic
def publish_version(version: GameVersion) -> ValidationReport:
    """Lock a draft so it can be played. Returns the report; publishes only if it has no errors."""
    version = GameVersion.objects.select_for_update().get(pk=version.pk)
    if version.is_locked:
        raise LockedContentError("This version is already published.")
    report = validate_version(version)
    if report.ok:
        version.status = GameVersion.Status.PUBLISHED
        version.published_at = timezone.now()
        version.save()
        GameTemplate.objects.filter(pk=version.template_id).update(updated_at=timezone.now())
    return report


# --- Snapshots --------------------------------------------------------------


def build_snapshot(version: GameVersion) -> dict:
    """
    A self-contained JSON copy of a version's content. Stored on each game
    session so history shows exactly what was played, even if templates change.
    """
    rounds = sorted(_load(version), key=lambda r: r.sort_index)
    return {
        "schema": SNAPSHOT_SCHEMA,
        "template_id": version.template_id,
        "version_id": version.pk,
        "version_number": version.number,
        "title": version.template.title,
        "description": version.template.description,
        "rounds": [
            {
                "kind": rnd.kind,
                "name": rnd.get_kind_display(),
                "values": list(rnd.values),
                "daily_double_count": rnd.daily_double_count,
                "categories": [
                    {
                        "position": cat.position,
                        "title": cat.title,
                        "clues": [
                            {
                                "key": f"{rnd.kind}-{cat.position}-{clue.position}",
                                "position": clue.position,
                                "value": clue.value,
                                "clue": clue.clue_text,
                                "response": clue.response_text,
                                "daily_double": clue.is_daily_double,
                            }
                            for clue in cat.clues.all()
                        ],
                    }
                    for cat in rnd.categories.all()
                ],
            }
            for rnd in rounds
        ],
    }


# --- Tags -------------------------------------------------------------------


def parse_tags(text: str) -> list[Tag]:
    """'Christmas, family trivia' -> [Tag(Christmas), Tag(Family Trivia)] (created if new)."""
    tags, seen = [], set()
    for raw in (text or "").split(","):
        name = " ".join(raw.split())[:40]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        tag = Tag.objects.filter(name__iexact=name).first() or Tag.objects.create(
            name=name if not name.islower() else name.title()
        )
        tags.append(tag)
    return tags


def tags_as_text(template: GameTemplate) -> str:
    return ", ".join(t.name for t in template.tags.all())


# --- Draft editing helpers --------------------------------------------------


def _assert_draft(version: GameVersion) -> None:
    if GameVersion.objects.filter(pk=version.pk, status=GameVersion.Status.PUBLISHED).exists():
        raise LockedContentError("Published versions can't be edited. Create a new version instead.")


@transaction.atomic
def add_category(rnd: Round) -> Category:
    _assert_draft(rnd.version)
    if not rnd.is_board:
        raise ValueError("Categories can only be added to Jeopardy and Double Jeopardy rounds.")
    count = rnd.categories.count()
    if count >= MAX_CATEGORIES:
        raise ValueError(f"A round can have at most {MAX_CATEGORIES} categories.")
    cat = Category.objects.create(round=rnd, position=count)
    Clue.objects.bulk_create(Clue(category=cat, position=r, value=v) for r, v in enumerate(rnd.values))
    rnd.category_count = count + 1
    rnd.save()
    return cat


@transaction.atomic
def remove_category(category: Category) -> None:
    rnd = category.round
    _assert_draft(rnd.version)
    if not rnd.is_board:
        raise ValueError("Final Jeopardy and Sudden Death categories can't be removed.")
    if rnd.categories.count() <= MIN_CATEGORIES:
        raise ValueError("A round needs at least one category.")
    removed_position = category.position
    category.delete()
    # Close the gap so columns stay numbered 0..n-1 (ascending avoids unique clashes).
    for cat in rnd.categories.filter(position__gt=removed_position).order_by("position"):
        cat.position -= 1
        cat.save()
    rnd.category_count = rnd.categories.count()
    rnd.save()


@transaction.atomic
def reuse_category(target: Category, source: Category) -> None:
    """
    Copy an existing category's title, clues and responses into a draft column.
    The target keeps its own point values and Daily Double markers, so the
    board layout doesn't change. Extra source clues are ignored.
    """
    _assert_draft(target.round.version)
    target.title = source.title
    target.save()
    source_clues = list(source.clues.order_by("position"))
    for clue, src in zip(target.clues.order_by("position"), source_clues):
        clue.clue_text = src.clue_text
        clue.response_text = src.response_text
        clue.save()


def reusable_categories(query: str = "", exclude_version: GameVersion | None = None, limit: int = 30):
    """Categories from published games, newest first, searchable by title or clue text."""
    qs = (
        Category.objects.filter(
            round__kind__in=[Round.Kind.JEOPARDY, Round.Kind.DOUBLE],
            round__version__status=GameVersion.Status.PUBLISHED,
        )
        .exclude(title="")
        .select_related("round__version__template")
        .prefetch_related("clues")
        .order_by("-round__version__published_at", "round__kind", "position")
    )
    if exclude_version:
        qs = qs.exclude(round__version=exclude_version)
    query = (query or "").strip()
    if query:
        qs = qs.filter(
            Q(title__icontains=query)
            | Q(clues__clue_text__icontains=query)
            | Q(round__version__template__title__icontains=query)
        ).distinct()
    return qs[:limit]


@transaction.atomic
def discard_draft(version: GameVersion) -> GameTemplate | None:
    """Delete a draft. If it was the game's only version, the game is removed too."""
    _assert_draft(version)
    template = version.template
    version.delete()
    if not template.versions.exists():
        template.delete()
        return None
    return template
