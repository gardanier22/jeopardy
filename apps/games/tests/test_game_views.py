import pytest
from django.urls import reverse

from apps.games.models import Clue, GameTemplate
from apps.games.services import create_template, reusable_categories, validate_version

pytestmark = pytest.mark.django_db


@pytest.fixture
def host_client(client, host):
    client.force_login(host)
    return client


def _create_payload(**overrides):
    data = {
        "title": "Christmas 2026",
        "description": "Family game",
        "tags": "christmas, Family Trivia",
        "j_categories": 4, "j_values": "100, 200, 300", "j_daily_doubles": 1,
        "dj_categories": 5, "dj_values": "200,400,600,800", "dj_daily_doubles": 2,
        "allow_negative_scores": "0", "allow_skip": "on", "timer_seconds": "20",
        "daily_double_wager_rule": "score_only",
    }
    data.update(overrides)
    return data


# --- Create -----------------------------------------------------------------


def test_create_game_with_custom_shape_tags_and_rules(host_client):
    response = host_client.post(reverse("games:create"), _create_payload())
    template = GameTemplate.objects.get(title="Christmas 2026")
    version = template.versions.get()
    assert response.status_code == 302 and response["Location"] == reverse("games:builder", args=[version.pk])

    j = version.rounds.get(kind="J")
    assert (j.categories.count(), j.values, j.daily_double_count) == (4, [100, 200, 300], 1)
    assert version.rounds.get(kind="DJ").categories.count() == 5
    assert sorted(template.tags.values_list("name", flat=True)) == ["Christmas", "Family Trivia"]
    rules = version.default_play_rules()
    assert rules.allow_negative_scores is False and rules.timer_seconds == 20
    assert rules.daily_double_wager_rule == "score_only"


@pytest.mark.parametrize(
    "field,value",
    [("j_values", "100, abc"), ("j_values", "100,200,300,400,500,600,700,800,900"),
     ("j_categories", 9), ("j_daily_doubles", 99), ("timer_seconds", "1"), ("title", "")],
)
def test_create_rejects_bad_input(host_client, field, value):
    response = host_client.post(reverse("games:create"), _create_payload(**{field: value}))
    assert response.status_code == 200
    assert not GameTemplate.objects.exists()


# --- Builder ----------------------------------------------------------------


def _builder_data(version, **extra):
    """Every field of the draft, as the builder page would post it."""
    data = {"op": "save"}
    for rnd in version.rounds.all():
        data[f"round-{rnd.pk}-dd"] = rnd.daily_double_count
        for cat in rnd.categories.all():
            data[f"cat-{cat.pk}-title"] = cat.title
            for clue in cat.clues.all():
                data[f"clue-{clue.pk}-clue"] = clue.clue_text
                data[f"clue-{clue.pk}-response"] = clue.response_text
                if clue.value:
                    data[f"clue-{clue.pk}-value"] = clue.value
                if clue.is_daily_double:
                    data[f"clue-{clue.pk}-dd"] = "on"
    data.update(extra)
    return data


def _fill_everything(version):
    data = {}
    dd_left = {r.kind: r.daily_double_count for r in version.rounds.all()}
    for clue in Clue.objects.filter(category__round__version=version).select_related("category__round"):
        cat, kind = clue.category, clue.category.round.kind
        data[f"cat-{cat.pk}-title"] = f"{kind} cat {cat.position}"
        data[f"clue-{clue.pk}-clue"] = f"Clue {clue.pk}"
        data[f"clue-{clue.pk}-response"] = f"What is {clue.pk}?"
        if dd_left.get(kind) and clue.category.round.is_board:
            data[f"clue-{clue.pk}-dd"] = "on"
            dd_left[kind] -= 1
    return data


def test_builder_saves_and_publishes(host_client):
    version = create_template("Fill me").versions.get()
    url = reverse("games:builder", args=[version.pk])
    assert host_client.get(url).status_code == 200

    host_client.post(url, _builder_data(version, **_fill_everything(version)))
    assert validate_version(version).ok

    response = host_client.post(url, _builder_data(version, op="publish"))
    version.refresh_from_db()
    assert version.is_locked
    assert response["Location"] == reverse("games:detail", args=[version.template_id])
    # Locked drafts can't be opened in the builder any more.
    assert host_client.get(url)["Location"] == reverse("games:version", args=[version.pk])


def test_publish_blocked_until_complete(host_client):
    version = create_template("Incomplete").versions.get()
    host_client.post(reverse("games:builder", args=[version.pk]), _builder_data(version, op="publish"))
    version.refresh_from_db()
    assert not version.is_locked


def test_builder_saves_values_dd_and_rules(host_client):
    version = create_template("Values").versions.get()
    clue = Clue.objects.filter(category__round__version=version, category__round__kind="J").first()
    data = _builder_data(version)
    data.update({
        f"clue-{clue.pk}-value": "$1,500", f"clue-{clue.pk}-dd": "on",
        "rule-allow_skip": "on", "rule-timer_seconds": "", "rule-daily_double_wager_rule": "traditional",
    })
    host_client.post(reverse("games:builder", args=[version.pk]), data)
    clue.refresh_from_db()
    version.refresh_from_db()
    assert clue.value == 1500 and clue.is_daily_double
    assert version.allow_negative_scores is False  # checkbox not sent = off
    assert version.allow_skip is True and version.timer_seconds is None


def test_builder_rejects_bad_value_but_keeps_text(host_client):
    version = create_template("Bad value").versions.get()
    clue = Clue.objects.filter(category__round__version=version, category__round__kind="J").first()
    data = _builder_data(version, **{f"clue-{clue.pk}-value": "lots", f"clue-{clue.pk}-clue": "Kept"})
    response = host_client.post(reverse("games:builder", args=[version.pk]), data, follow=True)
    clue.refresh_from_db()
    assert clue.value == 100 and clue.clue_text == "Kept"
    assert "isn&#x27;t a whole number" in response.content.decode()


def test_builder_ignores_fields_from_other_games(host_client, published_version):
    draft = create_template("Mine").versions.get()
    foreign = Clue.objects.filter(category__round__version=published_version).first()
    host_client.post(
        reverse("games:builder", args=[draft.pk]),
        _builder_data(draft, **{f"clue-{foreign.pk}-clue": "HACKED"}),
    )
    foreign.refresh_from_db()
    assert foreign.clue_text != "HACKED"


def test_add_and_remove_category(host_client):
    version = create_template("Columns").versions.get()
    j = version.rounds.get(kind="J")
    url = reverse("games:builder", args=[version.pk])

    host_client.post(url, _builder_data(version, op=f"add_category:{j.pk}"))
    j.refresh_from_db()
    assert j.category_count == 7 and j.categories.count() == 7
    assert j.categories.get(position=6).clues.count() == 5

    second = j.categories.get(position=1)
    host_client.post(url, _builder_data(version, op=f"remove_category:{second.pk}"))
    j.refresh_from_db()
    assert j.category_count == 6
    assert list(j.categories.values_list("position", flat=True)) == [0, 1, 2, 3, 4, 5]


def test_reuse_category_from_published_game(host_client, published_version):
    draft = create_template("Reuse").versions.get()
    target = draft.rounds.get(kind="J").categories.get(position=0)
    source = published_version.rounds.get(kind="DJ").categories.get(position=0)  # "Cold Places", 3 clues
    host_client.post(
        reverse("games:builder", args=[draft.pk]),
        _builder_data(draft, reuse_target=target.pk, reuse_source=source.pk),
    )
    target.refresh_from_db()
    clues = list(target.clues.order_by("position"))
    assert target.title == "Cold Places"
    assert clues[0].clue_text == "The continent that contains the South Pole."
    assert clues[0].value == 100  # target keeps its own values
    assert clues[3].clue_text == ""  # source only had 3 clues


def test_category_search(host_client, published_version):
    html = host_client.get(reverse("games:category_search"), {"q": "treats"}).content.decode()
    assert "Winter Treats" in html and "Cold Places" not in html
    html = host_client.get(reverse("games:category_search"), {"q": "quick winter"}).content.decode()
    assert html.count("<li>") == 6  # every category of that game (searches game titles)
    assert reusable_categories("south pole")[0].title == "Cold Places"  # searches clue text too


def test_older_versions_with_a_sudden_death_round_are_ignored(published_version):
    """Games saved before Sudden Death was removed still validate, play and copy cleanly."""
    from apps.games.models import Category, Round
    from apps.games.services import build_snapshot, start_new_version

    draft = start_new_version(published_version)
    sd = Round.objects.create(version=draft, kind="SD", category_count=1)
    Clue.objects.create(category=Category.objects.create(round=sd, position=0), position=0, clue_text="half")
    assert validate_version(draft).ok
    assert [r["kind"] for r in build_snapshot(draft)["rounds"]] == ["J", "DJ", "FJ"]


# --- Library, versions, duplicate, archive, discard -------------------------


def test_library_search_and_tag_filter(host_client, published_version):
    create_template("Sports Night")
    html = host_client.get(reverse("games:library"), {"q": "winter"}).content.decode()
    assert "Demo: Quick Winter Game" in html and "Sports Night" not in html
    html = host_client.get(reverse("games:library"), {"tag": "christmas"}).content.decode()
    assert "Demo: Quick Winter Game" in html and "Sports Night" not in html


def test_edit_published_game_creates_new_version(host_client, published_version):
    response = host_client.post(reverse("games:edit", args=[published_version.template_id]))
    draft = published_version.template.draft
    assert draft.number == 2
    assert response["Location"] == reverse("games:builder", args=[draft.pk])
    # A second click reopens the same draft rather than making v3.
    host_client.post(reverse("games:edit", args=[published_version.template_id]))
    assert published_version.template.versions.count() == 2


def test_duplicate_game(host_client, published_version):
    host_client.post(reverse("games:duplicate", args=[published_version.template_id]))
    assert GameTemplate.objects.filter(title="Demo: Quick Winter Game (copy)").exists()


def test_archive_hides_from_library(host_client, published_version):
    card = 'class="game-title">Demo: Quick Winter Game<'
    host_client.post(reverse("games:archive", args=[published_version.template_id]))
    assert card not in host_client.get(reverse("games:library")).content.decode()
    assert card in host_client.get(reverse("games:library") + "?archived=1").content.decode()


def test_library_tabs_split_played_and_not_played(host_client, published_version, make_players):
    from apps.play import engine
    from apps.play.services import create_session, start_session

    create_template("Sports Night")
    url = reverse("games:library")
    winter, sports = 'class="game-title">Demo: Quick Winter Game<', 'class="game-title">Sports Night<'

    html = host_client.get(url).content.decode()  # opens on "Not played"
    assert winter in html and sports in html and "Not played" in html

    session = start_session(create_session(published_version, make_players(2), {}))
    engine.end_early(session)  # a completed game counts as played

    html = host_client.get(url).content.decode()
    assert sports in html and winter not in html
    html = host_client.get(url, {"view": "played"}).content.decode()
    assert winter in html and sports not in html
    html = host_client.get(url, {"view": "all"}).content.decode()
    assert winter in html and sports in html
    assert html.index(sports) < html.index(winter)  # unplayed first

    setup = host_client.get(reverse("play:setup")).content.decode()
    assert "Played " in setup
    assert 'data-played="1"' in setup and "Not played <span" in setup  # filter tabs on the Play page


def test_discard_only_draft_removes_game(host_client):
    version = create_template("Throwaway").versions.get()
    host_client.post(reverse("games:discard", args=[version.pk]))
    assert not GameTemplate.objects.filter(title="Throwaway").exists()


def test_discard_new_version_keeps_published(host_client, published_version):
    host_client.post(reverse("games:edit", args=[published_version.template_id]))
    draft = published_version.template.draft
    host_client.post(reverse("games:discard", args=[draft.pk]))
    assert list(published_version.template.versions.values_list("number", flat=True)) == [1]


def test_published_version_cannot_be_discarded(host_client, published_version):
    assert host_client.post(reverse("games:discard", args=[published_version.pk])).status_code == 404


def test_version_page_and_details_edit(host_client, published_version):
    assert host_client.get(reverse("games:version", args=[published_version.pk])).status_code == 200
    template = published_version.template
    host_client.post(
        reverse("games:detail", args=[template.pk]),
        {"title": "Winter Fun", "description": "New", "tags": "Holiday"},
    )
    template.refresh_from_db()
    assert template.title == "Winter Fun"
    assert list(template.tags.values_list("name", flat=True)) == ["Holiday"]


def test_demo_mode_hides_editing_controls(client, host, settings, published_version):
    settings.DEMO_MODE = True
    client.force_login(host)
    html = client.get(reverse("games:library")).content.decode()
    assert "Create a game" not in html
    html = client.get(reverse("games:detail", args=[published_version.template_id])).content.decode()
    assert "Duplicate" not in html and "Save details" not in html
