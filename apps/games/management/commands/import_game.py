"""
python manage.py import_game game_packs/dune-part-one.json [--draft] [--title "New name"]

Adds a game from a JSON file to the library (published and ready to play, unless
--draft). After that it's an ordinary library game: edit it in the builder and
new versions are created as usual. Format: see apps/games/importers.py.
"""

import json
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.games.importers import import_game
from apps.games.models import GameTemplate


class Command(BaseCommand):
    help = "Import a game from a JSON file into the game library."

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path to the game .json file")
        parser.add_argument("--draft", action="store_true", help="Import as an editable draft instead of publishing.")
        parser.add_argument("--title", help="Use a different title (e.g. to import a second copy).")

    def handle(self, *args, path: str, draft: bool, title: str | None, **options):
        file = Path(path)
        if not file.exists():
            raise CommandError(f"File not found: {file}")
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise CommandError(f"That file isn't valid JSON: {exc}")
        if title:
            data["title"] = title
        if GameTemplate.objects.filter(title__iexact=data.get("title", "")).exists():
            raise CommandError(
                f"A game called “{data.get('title')}” is already in your library. "
                'Use --title "Another name" to import a separate copy.'
            )
        try:
            with transaction.atomic():
                template, report = import_game(data, publish=not draft)
        except (KeyError, TypeError) as exc:
            raise CommandError(f"The file is missing something the game needs: {exc}")
        except ValidationError as exc:
            raise CommandError("The game isn't complete: " + "; ".join(exc.messages))

        state = "as a draft" if draft else "and published – it's ready to play"
        self.stdout.write(self.style.SUCCESS(f"Imported “{template.title}” {state}."))
        for warning in (report.warnings if report else []):
            self.stdout.write(self.style.WARNING(f"Note: {warning}"))
