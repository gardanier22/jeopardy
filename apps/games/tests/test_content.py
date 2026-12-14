import pytest
from django.core.exceptions import ValidationError

from apps.games.importers import import_game
from apps.games.models import Clue, GameVersion, LockedContentError, Round
from apps.games.rules import PlayRules, WagerRule
from apps.games.services import (
    BoardShape,
    build_snapshot,
    create_template,
    duplicate_template,
    publish_version,
    start_new_version,
    validate_version,
)

pytestmark = pytest.mark.django_db


def test_new_game_has_traditional_layout():
    template = create_template("Family Night")
    version = template.versions.get()
    rounds = {r.kind: r for r in version.rounds.all()}

    assert version.number == 1 and version.status == GameVersion.Status.DRAFT
    assert set(rounds) == {"J", "DJ", "FJ"}
    assert rounds["J"].values == [100, 200, 300, 400, 500]
    assert rounds["DJ"].values == [200, 400, 600, 800, 1000]
    assert rounds["J"].categories.count() == 6
    assert Clue.objects.filter(category__round=rounds["DJ"]).count() == 30
    assert (rounds["J"].daily_double_count, rounds["DJ"].daily_double_count) == (1, 2)


def test_custom_board_shape():
    shapes = {
        Round.Kind.JEOPARDY: BoardShape(4, [10, 20, 30], 0),
        Round.Kind.DOUBLE: BoardShape(3, [50, 100], 3),
    }
    version = create_template("Custom", shapes=shapes).versions.get()
    j = version.rounds.get(kind="J")
    assert j.categories.count() == 4 and j.clue_count == 3
    assert Clue.objects.filter(category__round__kind="DJ", category__round__version=version).count() == 6


def test_blank_draft_fails_validation_and_cannot_publish():
    version = create_template("Empty").versions.get()
    report = publish_version(version)
    assert not report.ok
    assert any("category title is blank" in e for e in report.errors)
    version.refresh_from_db()
    assert version.status == GameVersion.Status.DRAFT


def test_daily_double_count_must_match(quick_game_data):
    quick_game_data["rounds"]["J"]["categories"][0]["clues"][0]["daily_double"] = True  # now 2
    template, _ = import_game(quick_game_data, publish=False)
    errors = validate_version(template.versions.get()).errors
    assert any("1 Daily Double(s) required, 2 marked" in e for e in errors)


def test_old_game_files_with_sudden_death_still_import(quick_game_data):
    quick_game_data["rounds"]["SD"] = [{"clue": "Old backup question", "response": "Old answer"}]
    template, report = import_game(quick_game_data, publish=True)
    version = template.versions.get()
    assert report.ok and not report.warnings and version.is_locked
    assert not version.rounds.filter(kind="SD").exists()


def test_published_content_is_locked(published_version):
    clue = Clue.objects.filter(category__round__version=published_version).first()
    clue.clue_text = "Sneaky edit"
    with pytest.raises(LockedContentError):
        clue.save()
    with pytest.raises(LockedContentError):
        clue.delete()
    with pytest.raises(LockedContentError):
        published_version.change_note = "edit"
        published_version.save()
    with pytest.raises(LockedContentError):
        published_version.delete()


def test_new_version_copies_content_and_leaves_original_untouched(published_version):
    draft = start_new_version(published_version, change_note="Swap a category")
    assert draft.number == 2 and draft.based_on == published_version
    assert draft.rounds.count() == published_version.rounds.count()

    cat = draft.rounds.get(kind="J").categories.get(position=0)
    cat.title = "Brand New Category"
    cat.save()

    original = published_version.rounds.get(kind="J").categories.get(position=0)
    assert original.title == "Winter Treats"
    assert validate_version(draft).ok

    # Daily Double flags and play rules carry over.
    assert Clue.objects.filter(category__round__version=draft, is_daily_double=True).count() == 2
    assert draft.allow_negative_scores is False and draft.timer_seconds == 15


def test_only_one_draft_at_a_time(published_version):
    start_new_version(published_version)
    with pytest.raises(LockedContentError):
        start_new_version(published_version)


def test_duplicate_creates_independent_game(published_version):
    copy = duplicate_template(published_version.template)
    assert copy.pk != published_version.template_id
    assert copy.title.endswith("(copy)")
    assert copy.versions.get().status == GameVersion.Status.DRAFT
    assert set(copy.tags.values_list("name", flat=True)) == {"Christmas", "Demo"}


def test_snapshot_contains_everything_needed_to_replay(published_version):
    snap = build_snapshot(published_version)
    assert snap["schema"] == 1 and snap["title"] == "Demo: Quick Winter Game"
    assert [r["kind"] for r in snap["rounds"]] == ["J", "DJ", "FJ"]
    first = snap["rounds"][0]["categories"][0]["clues"][0]
    assert first == {
        "key": "J-0-0",
        "position": 0,
        "value": 100,
        "clue": "Hot cocoa is made from this tree's beans.",
        "response": "What is cacao?",
        "daily_double": False,
    }


def test_full_demo_game_is_valid(full_game_data):
    template, report = import_game(full_game_data)
    assert report.ok and not report.warnings
    assert Clue.objects.filter(category__round__version__template=template).count() == 61


# --- Play rules -------------------------------------------------------------


def test_play_rules_defaults_and_merge():
    rules = PlayRules()
    assert rules.allow_negative_scores and rules.timer_seconds is None
    merged = rules.merged({"allow_negative_scores": False, "timer_seconds": 20})
    assert merged.allow_negative_scores is False and merged.timer_seconds == 20
    assert merged.daily_double_wager_rule == WagerRule.TRADITIONAL


@pytest.mark.parametrize(
    "bad",
    [{"timer_seconds": 1}, {"timer_seconds": 500}, {"daily_double_wager_rule": "yolo"},
     {"allow_skip": "yes"}, {"made_up_rule": True}],
)
def test_play_rules_reject_bad_values(bad):
    with pytest.raises(ValidationError):
        PlayRules().merged(bad)


def test_old_saved_rules_still_load():
    # A session saved before a new rule existed should fall back to defaults.
    assert PlayRules.from_dict({"allow_negative_scores": False}).allow_skip is True


# --- Game packs / import_game command ---------------------------------------


def test_dune_pack_imports_and_is_complete():
    from django.core.management import call_command

    from apps.games.models import GameTemplate

    call_command("import_game", "game_packs/dune-part-one.json")
    version = GameTemplate.objects.get(title="Dune: Part One").versions.get()
    assert version.is_locked and validate_version(version).ok
    j = version.rounds.get(kind="J")
    assert (j.categories.count(), len(j.values)) == (5, 5)
    assert Clue.objects.filter(category__round__version=version, is_daily_double=True).count() == 3


def test_import_game_refuses_duplicate_title_and_allows_rename():
    from django.core.management import CommandError, call_command

    from apps.games.models import GameTemplate

    call_command("import_game", "game_packs/dune-part-one.json")
    with pytest.raises(CommandError, match="already in your library"):
        call_command("import_game", "game_packs/dune-part-one.json")
    call_command("import_game", "game_packs/dune-part-one.json", "--title", "Dune Night 2", "--draft")
    assert GameTemplate.objects.get(title="Dune Night 2").draft is not None


def test_import_game_reports_bad_files(tmp_path):
    from django.core.management import CommandError, call_command

    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(CommandError, match="valid JSON"):
        call_command("import_game", str(bad))
    with pytest.raises(CommandError, match="not found"):
        call_command("import_game", str(tmp_path / "missing.json"))
