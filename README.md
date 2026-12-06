# Family Jeopardy!

A self-hosted Jeopardy!-style game show for family game nights. Build your own games, keep
a library of them, run live games from a laptop with the board on the TV, and keep a
permanent all-time leaderboard.

> **Status:** Phase 3 in progress – players, game builder, library and sound settings are done;
> live gameplay is next.
> See the [roadmap](docs/ARCHITECTURE.md#12-development-roadmap).

![CI](https://github.com/OWNER/family-jeopardy/actions/workflows/ci.yml/badge.svg)

## Features

**Available now**
- **Players:** add family members in one line, optional photo and color, archive without losing history
- **Game builder:** custom board size and point values, Daily Double markers, Final Jeopardy!,
  optional Sudden Death questions, live checklist of what's left before publishing
- **Game library:** search, tags, duplicate, archive, version history, read-only board preview
- **Reuse content:** copy any category from a published game into a new one
- **Settings:** upload, preview, switch and delete sound clips for the speaker button
- Complete data model for games, versions, rounds, categories, clues, players, sessions and scores
- Game versioning: published games are locked; edits create a new version so history never changes
- Customizable board shapes (1–8 categories × 1–8 clues), point values, and Daily Double counts
- Configurable play rules: negative scores or $0 floor, skipping, display timer, Daily Double wager rule
- Server- and database-enforced setup rules: 2–6 players, no duplicates
- Append-only score ledger with corrections
- Private host login; optional read-only public demo mode
- Discreet top-right sound button for your own uploaded audio
- Sample players and two sample games
- 94 automated tests; GitHub Actions CI on PostgreSQL

**Coming next**
Game setup and launch, live host and TV display views, scoring, Daily Doubles, Final Jeopardy!,
Sudden Death, then leaderboard, statistics, history and animations.

## Screenshots

![Dashboard](docs/screenshots/dashboard.png)

_Game board, host controls and leaderboard screenshots will be added as those screens are built._

## Tech stack

Django 5.2 LTS · PostgreSQL · HTMX · Alpine.js · plain CSS · pytest · GitHub Actions.
No paid services; runs entirely on a local PC. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
for the design and the reasoning behind it.

---

## Local setup (Windows / PowerShell)

### 1. Check prerequisites

```powershell
py -3.12 --version     # Python 3.12 or newer
git --version
psql --version         # PostgreSQL client; may not be on PATH even if installed (see below)
```

**PostgreSQL:** if it's not installed, use the official installer from
<https://www.postgresql.org/download/windows/> (version 16 or 17). Keep port `5432`, choose a
password for the `postgres` superuser, and write it down. It installs as a Windows service
that starts automatically.

If `psql` isn't recognized, use its full path, e.g.
`& "C:\Program Files\PostgreSQL\17\bin\psql.exe"`.

### 2. Create the database

Pick your own password in place of `choose-a-password`:

```powershell
psql -U postgres -c "CREATE USER jeopardy WITH PASSWORD 'choose-a-password' CREATEDB;"
psql -U postgres -c "CREATE DATABASE family_jeopardy OWNER jeopardy;"
```

`CREATEDB` lets the test suite create a temporary test database.

### 3. Install the app

```powershell
cd C:\Projects\family-jeopardy          # wherever you put the code
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

If activation is blocked with "running scripts is disabled", run this once, then activate again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

### 4. Configure environment variables

```powershell
Copy-Item .env.example .env
code .env
```

Set `DATABASE_URL` to use the password from step 2. Leave everything else as is for local use.

| Variable | Purpose | Local value |
|---|---|---|
| `DJANGO_DEBUG` | Developer mode | `true` |
| `DJANGO_SECRET_KEY` | Signs logins; required when debug is off | blank is fine locally |
| `DATABASE_URL` | PostgreSQL connection | `postgres://jeopardy:PASSWORD@localhost:5432/family_jeopardy` |
| `DJANGO_ALLOWED_HOSTS` | Host names the app answers to | `localhost,127.0.0.1` |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Only for HTTPS deployments | blank |
| `DEMO_MODE` | Read-only public demo | `false` |
| `MEDIA_ROOT` | Folder for uploaded avatars/sounds | default `.\media` |
| `TIME_ZONE` | Dates shown in the app | `America/Denver` |

### 5. Create tables, the host login, and sample data

```powershell
python manage.py migrate
python manage.py createsuperuser        # this is your host sign-in
python manage.py seed_demo              # optional sample players + 2 games
```

### 6. Run the tests

```powershell
pytest
```

### 7. Start the app

```powershell
python manage.py runserver
```

Open <http://localhost:8000> and sign in. The admin screens are at <http://localhost:8000/admin/>.
Stop the server with `Ctrl+C`. Your data stays in PostgreSQL between runs and restarts.

**Next time:** `cd` to the folder, run `.\.venv\Scripts\Activate.ps1`, then `python manage.py runserver`.

---

## Project structure

```
config/        settings (env-driven) and root URLs
apps/core/     dashboard, settings & sounds, demo-mode middleware, seed command
apps/players/  player profiles
apps/games/    game library, versions, rules, validation, snapshots, JSON import
apps/play/     game sessions, seats, score ledger, Final Jeopardy entries
templates/     page templates
static/        CSS, bundled htmx/Alpine and fonts (works offline)
demo_data/     sample players and games (JSON)
docs/          architecture and decisions
```

## Demo mode

Setting `DEMO_MODE=true` turns an instance into a read-only showcase: no login, no admin, and
every write request is rejected. Always run it against its **own** database seeded with
`seed_demo`. Never point it at your family database.

## Audio

The 🔈 button in the top-right corner plays a sound you upload (Settings page, Phase 3). No
copyrighted Jeopardy! music is included, and `media/` is excluded from Git so your uploads are
never committed.

## License

[MIT](LICENSE). "Jeopardy!" is a trademark of its owners. This is an unaffiliated fan project
for private, non-commercial use. Third-party assets are listed in
[static/THIRD_PARTY_NOTICES.md](static/THIRD_PARTY_NOTICES.md).
