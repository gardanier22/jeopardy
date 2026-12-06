import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.games.importers import import_game
from apps.games.models import GameTemplate
from apps.players.models import Player

DEMO_DIR = Path(settings.BASE_DIR) / "demo_data"


class Command(BaseCommand):
    help = "Load sample players and games from demo_data/. Safe to run more than once."

    def add_arguments(self, parser):
        parser.add_argument(
            "--history",
            type=int,
            default=0,
            metavar="N",
            help="Also play N complete demo games so the leaderboard and history have data.",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Load demo data even if the database already has non-demo players.",
        )

    def handle(self, *args, force: bool = False, history: int = 0, **options):
        players = json.loads((DEMO_DIR / "players.json").read_text(encoding="utf-8"))["players"]

        # Guard: don't sprinkle demo players into a real family database by accident.
        real_players = Player.objects.exclude(display_name__in=[p["display_name"] for p in players])
        if real_players.exists() and not force and not settings.DEMO_MODE:
            raise CommandError(
                "This database already has your own players. Demo data is meant for a fresh "
                "or demo database. Re-run with --force if you really want it here."
            )

        created_players = 0
        for p in players:
            _, created = Player.objects.get_or_create(
                display_name=p["display_name"], defaults={"color": p.get("color", "#F5C518")}
            )
            created_players += created

        created_games = 0
        for path in sorted((DEMO_DIR / "games").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            if GameTemplate.objects.filter(title=data["title"]).exists():
                self.stdout.write(f"  skip  {data['title']} (already loaded)")
                continue
            template, report = import_game(data, publish=True)
            created_games += 1
            self.stdout.write(f"  added {template.title}")
            for w in report.warnings if report else []:
                self.stdout.write(self.style.WARNING(f"        warning: {w}"))

        played = 0
        if history:
            from apps.core.demo_history import generate
            from apps.games.models import GameVersion

            demo_players = list(Player.objects.filter(display_name__in=[p["display_name"] for p in players]))
            versions = list(GameVersion.objects.filter(status="published", template__tags__name="Demo").distinct())
            played = generate(history, demo_players, versions)

        self.stdout.write(
            self.style.SUCCESS(
                f"Demo data ready: {created_players} new player(s), {created_games} new game(s)"
                + (f", {played} finished game(s) of history." if played else ".")
            )
        )
