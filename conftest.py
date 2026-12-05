import json
from pathlib import Path

import pytest

from apps.games.importers import import_game
from apps.players.models import Player

DEMO = Path(__file__).parent / "demo_data"


@pytest.fixture
def quick_game_data():
    return json.loads((DEMO / "games" / "quick_winter.json").read_text(encoding="utf-8"))


@pytest.fixture
def full_game_data():
    return json.loads((DEMO / "games" / "general_knowledge.json").read_text(encoding="utf-8"))


@pytest.fixture
def published_version(db, quick_game_data):
    template, _ = import_game(quick_game_data, publish=True)
    return template.versions.get()


@pytest.fixture
def make_players(db):
    def _make(n):
        return [Player.objects.create(display_name=f"Player {i}") for i in range(1, n + 1)]

    return _make


@pytest.fixture
def host(db, django_user_model):
    return django_user_model.objects.create_user(username="host", password="test-pass-123")
