import io

import pytest
from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.play.models import GameSession
from apps.play.services import create_session
from apps.players.models import Player

pytestmark = pytest.mark.django_db



def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), "gold").save(buffer, "PNG")
    return buffer.getvalue()


@pytest.fixture
def host_client(client, host):
    client.force_login(host)
    return client


def test_quick_add_player(host_client):
    response = host_client.post(reverse("players:list"), {"display_name": "  Grandma   Rose ", "color": "#5BE39B"})
    assert response.status_code == 302
    assert Player.objects.get().display_name == "Grandma Rose"


def test_duplicate_name_rejected_ignoring_case(host_client):
    Player.objects.create(display_name="Tiffany")
    response = host_client.post(reverse("players:list"), {"display_name": "tiffany", "color": "#5BE39B"})
    assert response.status_code == 200
    assert "There&#x27;s already a player named “Tiffany”" in response.content.decode()
    assert Player.objects.count() == 1


def test_edit_player_with_avatar(host_client, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    player = Player.objects.create(display_name="Sam")
    response = host_client.post(
        reverse("players:edit", args=[player.pk]),
        {"display_name": "Sammy", "color": "#FF6B6B", "avatar": SimpleUploadedFile("sam.png", _png(), "image/png")},
    )
    assert response.status_code == 302
    player.refresh_from_db()
    assert player.display_name == "Sammy" and player.avatar.name.startswith("avatars/")
    assert (tmp_path / player.avatar.name).exists()


def test_bad_color_rejected(host_client):
    player = Player.objects.create(display_name="Jake")
    response = host_client.post(reverse("players:edit", args=[player.pk]), {"display_name": "Jake", "color": "red"})
    assert response.status_code == 200
    player.refresh_from_db()
    assert player.color != "red"


def test_archive_and_restore(host_client):
    player = Player.objects.create(display_name="Ashley")
    host_client.post(reverse("players:archive", args=[player.pk]))
    player.refresh_from_db()
    assert player.is_archived
    card = 'class="player-name">Ashley<'
    assert card not in host_client.get(reverse("players:list")).content.decode()
    assert card in host_client.get(reverse("players:list") + "?archived=1").content.decode()
    host_client.post(reverse("players:archive", args=[player.pk]))
    player.refresh_from_db()
    assert not player.is_archived


def test_delete_blocked_when_player_has_history(host_client, published_version, make_players):
    a, b = make_players(2)
    create_session(published_version, [a, b])
    host_client.post(reverse("players:delete", args=[a.pk]))
    assert Player.objects.filter(pk=a.pk).exists()


def test_delete_player_without_history(host_client):
    player = Player.objects.create(display_name="Temp")
    host_client.post(reverse("players:delete", args=[player.pk]))
    assert not Player.objects.filter(pk=player.pk).exists()


def test_games_played_counts_only_completed(host_client, published_version, make_players):
    a, b = make_players(2)
    finished = create_session(published_version, [a, b])
    GameSession.objects.filter(pk=finished.pk).update(status="completed", outcome="final", ended_at="2026-12-01T20:00Z")
    create_session(published_version, [a, b])  # still in setup – doesn't count
    html = host_client.get(reverse("players:list")).content.decode()
    assert "1 game played" in html


def test_get_requests_cannot_change_data(host_client):
    player = Player.objects.create(display_name="Elise")
    assert host_client.get(reverse("players:archive", args=[player.pk])).status_code == 405
    assert host_client.get(reverse("players:delete", args=[player.pk])).status_code == 405


def test_edit_player_bio(host_client):
    player = Player.objects.create(display_name="Elise")
    host_client.post(
        reverse("players:edit", args=[player.pk]),
        {"display_name": "Elise", "color": "#5BE39B", "bio": "  A nurse who never misses a Daily Double.  "},
    )
    player.refresh_from_db()
    assert player.bio == "A nurse who never misses a Daily Double."


def test_bio_length_limited(host_client):
    player = Player.objects.create(display_name="Jake")
    response = host_client.post(
        reverse("players:edit", args=[player.pk]), {"display_name": "Jake", "color": "#5BE39B", "bio": "x" * 501}
    )
    assert response.status_code == 200
    player.refresh_from_db()
    assert player.bio == ""
