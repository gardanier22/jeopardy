import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import RequestFactory
from django.urls import reverse

from apps.core.middleware import DemoReadOnlyMiddleware
from apps.core.models import SoundClip
from apps.games.models import GameTemplate
from apps.players.models import Player

pytestmark = pytest.mark.django_db


# --- Private instance: host login ------------------------------------------


@pytest.mark.parametrize(
    "name", ["core:dashboard", "players:list", "games:library", "games:create", "play:setup", "stats:leaderboard", "core:settings"]
)
def test_pages_require_login(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 302 and "/accounts/login/" in response["Location"]


def test_uploaded_files_require_login(client):
    response = client.get("/media/sounds/anything.mp3")
    assert response.status_code == 302


def test_login_page_is_public(client):
    assert client.get(reverse("login")).status_code == 200


def test_host_sees_dashboard(client, host):
    client.force_login(host)
    response = client.get(reverse("core:dashboard"))
    assert response.status_code == 200
    assert b"Family <span>Jeopardy!</span>" in response.content


def test_host_can_sign_in_and_out(client, host):
    response = client.post(reverse("login"), {"username": "host", "password": "test-pass-123"})
    assert response.status_code == 302
    assert client.get(reverse("core:dashboard")).status_code == 200
    client.post(reverse("logout"))
    assert client.get(reverse("core:dashboard")).status_code == 302


# --- Public demo: read-only -------------------------------------------------


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_demo_mode_blocks_writes(method):
    middleware = DemoReadOnlyMiddleware(lambda request: "passed through")
    request = getattr(RequestFactory(), method)("/players/")
    assert middleware(request).status_code == 403


def test_demo_mode_allows_reads():
    middleware = DemoReadOnlyMiddleware(lambda request: "passed through")
    assert middleware(RequestFactory().get("/")) == "passed through"


# --- Audio button -----------------------------------------------------------


def test_sound_button_disabled_without_upload(client, host):
    client.force_login(host)
    html = client.get(reverse("core:dashboard")).content.decode()
    assert "No sounds yet" in html and "<audio" not in html


def test_sound_menu_lists_every_menu_clip(client, host, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    SoundClip.objects.create(name="Intro song", file=SimpleUploadedFile("intro.mp3", b"ID3"))
    SoundClip.objects.create(name="Outro song", file=SimpleUploadedFile("outro.mp3", b"ID3"))
    SoundClip.objects.create(name="Hidden clip", file=SimpleUploadedFile("x.mp3", b"ID3"), in_menu=False)
    client.force_login(host)
    html = client.get(reverse("core:dashboard")).content.decode()
    assert "Intro song" in html and "Outro song" in html and "Hidden clip" not in html
    assert html.index("Intro song") < html.index("Outro song")  # upload order
    assert "/media/sounds/intro" in html and 'role="menu"' in html


def test_deleting_sound_removes_file(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    clip = SoundClip.objects.create(name="x", file=SimpleUploadedFile("x.mp3", b"x"))
    path = tmp_path / clip.file.name
    assert path.exists()
    clip.delete()
    assert not path.exists()


# --- Demo data --------------------------------------------------------------


def test_seed_demo_loads_and_is_repeatable():
    call_command("seed_demo")
    call_command("seed_demo")
    assert Player.objects.count() == 6
    assert GameTemplate.objects.count() == 2


def test_seed_demo_refuses_real_family_database():
    Player.objects.create(display_name="Grandpa Joe")
    with pytest.raises(CommandError, match="already has your own players"):
        call_command("seed_demo")
    call_command("seed_demo", "--force")
    assert Player.objects.count() == 7


# --- Settings: sound clips --------------------------------------------------


@pytest.fixture
def host_client(client, host, settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client.force_login(host)
    return client


def _upload(client, name, in_menu=True, filename="a.mp3"):
    data = {"name": name, "file": SimpleUploadedFile(filename, b"ID3data")}
    if in_menu:
        data["in_menu"] = "on"
    return client.post(reverse("core:settings"), data)


def test_upload_several_sounds_all_in_menu(host_client):
    assert _upload(host_client, "Intro song").status_code == 302
    _upload(host_client, "Outro song")
    assert list(SoundClip.objects.filter(in_menu=True).values_list("name", flat=True)) == ["Intro song", "Outro song"]


def test_upload_hidden_sound(host_client):
    _upload(host_client, "Spare", in_menu=False)
    assert not SoundClip.objects.get().in_menu


def test_upload_rejects_non_audio(host_client):
    response = _upload(host_client, "Nope", filename="virus.exe")
    assert response.status_code == 200 and not SoundClip.objects.exists()


def test_toggle_rename_and_delete_sound(host_client):
    _upload(host_client, "Think")
    clip = SoundClip.objects.get()
    host_client.post(reverse("core:sound_toggle_menu", args=[clip.pk]))
    clip.refresh_from_db()
    assert not clip.in_menu
    host_client.post(reverse("core:sound_rename", args=[clip.pk]), {"name": "  Thinking   music "})
    clip.refresh_from_db()
    assert clip.name == "Thinking music"
    host_client.post(reverse("core:sound_delete", args=[clip.pk]))
    assert not SoundClip.objects.exists()


# --- Backups ----------------------------------------------------------------


def test_backup_command_writes_dump_media_and_readme(tmp_path, settings):
    media = tmp_path / "media"
    (media / "avatars").mkdir(parents=True)
    (media / "avatars" / "me.png").write_bytes(b"x")
    settings.MEDIA_ROOT = media
    Player.objects.create(display_name="Backed Up")
    call_command("backup", "--dir", str(tmp_path / "backups"))
    (folder,) = (tmp_path / "backups").iterdir()
    assert (folder / "database.dump").stat().st_size > 1000
    assert (folder / "media" / "avatars" / "me.png").exists()
    assert "pg_restore" in (folder / "README.txt").read_text()


def test_backup_keep_prunes_old_backups(tmp_path, settings):
    settings.MEDIA_ROOT = tmp_path / "nomedia"
    root = tmp_path / "b"
    for old in ("2020-01-01_000000", "2020-01-02_000000"):
        (root / old).mkdir(parents=True)
    call_command("backup", "--dir", str(root), "--keep", "2")
    names = sorted(p.name for p in root.iterdir())
    assert len(names) == 2 and "2020-01-01_000000" not in names


def test_seed_demo_history_plays_real_games():
    from apps.play.models import GameSession
    from apps.stats.services import leaderboard

    call_command("seed_demo", "--history", "4")
    sessions = GameSession.objects.filter(status="completed")
    assert sessions.count() == 4
    assert all(s.seats.filter(rank=1).exists() for s in sessions)
    assert sum(r.games for r in leaderboard()) >= 8
