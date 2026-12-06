"""
python manage.py backup

Saves the whole database (players, games, history, scores) plus uploaded files
into backups/<date-time>/. Run it before upgrades and after game nights.
See README.md -> "Backups" for how to restore.
"""

import glob
import os
import platform
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

RESTORE_NOTE = """Family Jeopardy backup – {stamp}

Contents
  database.dump   PostgreSQL backup (custom format) of every table
  media/          uploaded player photos and sound clips (if any)

Restore (PowerShell, from the project folder, app stopped):
  pg_restore --clean --if-exists --no-owner -h {host} -p {port} -U {user} -d {name} "{dump}"
  Copy the media folder back into the project's media folder.
"""


def find_pg_dump(explicit: str | None) -> str:
    if explicit:
        if Path(explicit).exists():
            return explicit
        raise CommandError(f"pg_dump not found at {explicit}")
    found = shutil.which("pg_dump")
    if found:
        return found
    if platform.system() == "Windows":
        candidates = glob.glob(r"C:\Program Files\PostgreSQL\*\bin\pg_dump.exe")
        if candidates:
            # Highest version number wins.
            return max(candidates, key=lambda p: int(Path(p).parts[-3]) if Path(p).parts[-3].isdigit() else 0)
    raise CommandError(
        "Couldn't find pg_dump. Install PostgreSQL's command-line tools or pass "
        "--pg-dump \"C:\\Program Files\\PostgreSQL\\17\\bin\\pg_dump.exe\"."
    )


class Command(BaseCommand):
    help = "Back up the database and uploaded files to backups/<date-time>/."

    def add_arguments(self, parser):
        parser.add_argument("--dir", default=str(Path(settings.BASE_DIR) / "backups"), help="Where to put backups.")
        parser.add_argument("--pg-dump", dest="pg_dump", help="Full path to pg_dump if it isn't on PATH.")
        parser.add_argument("--keep", type=int, default=0, help="Keep only the newest N backups (0 = keep all).")

    def handle(self, *args, dir: str, pg_dump: str | None, keep: int, **options):
        db = connection.settings_dict
        if "postgresql" not in db["ENGINE"]:
            raise CommandError("Backups are only supported for PostgreSQL databases.")

        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        root = Path(dir)
        target = root / stamp
        target.mkdir(parents=True, exist_ok=False)
        dump_path = target / "database.dump"

        env = {**os.environ, "PGPASSWORD": db.get("PASSWORD") or ""}
        cmd = [
            find_pg_dump(pg_dump), "--format=custom", "--no-owner",
            "--host", db.get("HOST") or "localhost", "--port", str(db.get("PORT") or 5432),
            "--username", db["USER"], "--file", str(dump_path), db["NAME"],
        ]
        result = subprocess.run(cmd, env=env, capture_output=True, text=True)
        if result.returncode != 0:
            shutil.rmtree(target, ignore_errors=True)
            raise CommandError(f"pg_dump failed: {result.stderr.strip()}")

        media = Path(settings.MEDIA_ROOT)
        if media.exists() and any(media.iterdir()):
            shutil.copytree(media, target / "media")

        (target / "README.txt").write_text(
            RESTORE_NOTE.format(
                stamp=stamp, host=db.get("HOST") or "localhost", port=db.get("PORT") or 5432,
                user=db["USER"], name=db["NAME"], dump=dump_path,
            ),
            encoding="utf-8",
        )

        removed = 0
        if keep > 0:
            backups = sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)
            for old in backups[keep:]:
                shutil.rmtree(old)
                removed += 1

        size_kb = dump_path.stat().st_size // 1024
        self.stdout.write(self.style.SUCCESS(f"Backup saved to {target} ({size_kb:,} KB database)."))
        if removed:
            self.stdout.write(f"Removed {removed} older backup(s).")
