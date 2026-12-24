# Family Jeopardy!

A self-hosted Jeopardy!-style game show for family game nights. Build your own games, keep
a library of them, run live games from a laptop with the board on the TV, and keep a
permanent all-time leaderboard.

> **Status:** Phase 5 of 6 complete – polished, fully playable, with permanent history and
> statistics. Deployment and the optional public demo are last.
> See the [roadmap](docs/ARCHITECTURE.md#12-development-roadmap).

![CI](https://github.com/gardanier22/Jeopardy/actions/workflows/ci.yml/badge.svg)

## Features

**Available now**
- **Players:** add family members in one line, optional photo, color and host-only contestant bio,
  archive without losing history
- **Contestant intros:** 🎤 Start intros puts each contestant's photo and name on the TV, one at a time
  in seating order, while the host reads their bio (bios never appear on the TV); Next / Back, then
  the board appears with the round splash. Tap any name on the host scoreboard for their bio anytime
- **Game builder:** custom board size and point values, Daily Double markers, Final Jeopardy!,
  live checklist of what's left before publishing
- **Game library:** Not played / Played / All tabs (opens on games you haven't played yet), search, tags,
  duplicate, hide, version history, read-only board preview; the Play page has the same tabs and opens on unplayed games
- **Reuse content:** copy any category from a published game into a new one
- **Sound menu:** upload your own clips (e.g. intro and outro songs); the speaker button in the
  top-right opens a menu to play any of them – one at a time, keeps playing while you host
- **Game setup:** pick a game, tap 2–7 players in seating order, add a new player on the spot,
  adjust rules for tonight
- **Host screen:** click a clue, mark each player right or wrong, Daily Double wagers, skip,
  one-click undo, quick score adjustments, pause/resume, end & save, abandon
- **TV display:** full-screen board, clue reveals, Daily Double splash, countdown timer,
  live scoreboard with the leader highlighted, winner screen – stays in sync automatically
- **Game-show animations:** clues zoom out of the square that was picked, round-title splash
  and board fill-in at the start of each round, scores flash green/red when they change,
  Final Jeopardy! answers flip in one by one, confetti for the winner
- **Final Jeopardy!:** players at $0 or below sit out; private pass-the-laptop wagers and
  responses; show-style reveals from lowest score to the leader – each player's answer first, then their wager when
  judged (or both at once); the correct response hits the TV as soon as someone gets it right. If nobody is above $0 after Double Jeopardy!, the
  highest score wins
- **Home dashboard:** top-5 leaderboard ranked by average points per game, recent games with winners,
  and spotlights on the highest and lowest single-game scores of all time
- **All-time leaderboard:** ranked by average points per game (so playing more games doesn't inflate a lead), with wins, games and win % alongside; sort by
  win %, total points, average, best game or longest streak; all-time champion banner
- **Head-to-head:** every pair's win–loss–tie record in games they both played
- **Player pages:** wins, games, win %, points, average, best game, longest and current streak,
  correct and wrong answers with answer accuracy (clues, Daily Doubles and Final Jeopardy!), recent games
- **Game history:** every finished game with final standings, searchable and filterable by player
- **Post-game corrections:** fix a score after the game with a note; standings and stats recalculate
- **Delete practice games:** remove a finished or abandoned game (after an “Are you sure?” check)
  so it no longer counts anywhere
- **Backups:** `python manage.py backup` saves the database and uploads to a dated folder
- Complete data model for games, versions, rounds, categories, clues, players, sessions and scores
- Game versioning: published games are locked; edits create a new version so history never changes
- Customizable board shapes (1–8 categories × 1–8 clues), point values, and Daily Double counts
- Configurable play rules: negative scores or $0 floor, skipping, display timer, Daily Double wager rule
- Server- and database-enforced setup rules: 2–7 players, no duplicates
- Append-only score ledger with corrections
- Private host login; optional read-only public demo mode
- Discreet top-right sound button for your own uploaded audio
- Sample players and two sample games
- 182 automated tests; GitHub Actions CI on PostgreSQL

**Coming next**
Production settings and an optional free public read-only demo.

## Screenshots

**On the TV**

| Game board | Clue with answer revealed |
|---|---|
| ![Game board on the TV](docs/screenshots/tv-board.jpg) | ![Clue on the TV](docs/screenshots/tv-clue.jpg) |
| **Daily Double** | **Final Jeopardy! reveals** |
| ![Daily Double splash](docs/screenshots/tv-daily-double.jpg) | ![Final Jeopardy reveals](docs/screenshots/tv-final-reveal.jpg) |

**On the host laptop**

| Host controls | Game setup |
|---|---|
| ![Host controls](docs/screenshots/host.jpg) | ![Game setup](docs/screenshots/setup.jpg) |
| **Game builder** | **All-time leaderboard** |
| ![Game builder](docs/screenshots/builder.jpg) | ![Leaderboard](docs/screenshots/leaderboard.jpg) |
| **Player stats** | **Winner screen** |
| ![Player stats](docs/screenshots/player-stats.jpg) | ![Winner screen](docs/screenshots/tv-winner.jpg) |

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

### Playing on a TV

1. Connect the laptop to the TV (HDMI) and set Windows to **Extend** the display (`Win + P`).
2. Start a game, then click **📺 Open TV display** on the host screen.
3. Drag that window onto the TV and click **⛶ Full screen** in its corner.
4. Run the game from the host screen on the laptop. The TV updates by itself.

### TV on another device (smart TV browser, tablet, second computer)

The display can also run on any device on the same Wi-Fi:

1. In `.env`, set `DJANGO_ALLOWED_HOSTS=*` (fine on a home network; the host login still protects everything).
2. Start the server so other devices can reach it: `python manage.py runserver 0.0.0.0:8000`
   (allow it if Windows Firewall asks, on **Private** networks only).
3. On the host screen, click **other device?** next to **📺 Open TV display** for the address to type
   into the other device's browser, then sign in there.

The display checks for changes every second, so it stays in sync without anything extra.

### Backups

Your family's games live in PostgreSQL on this computer. Back them up now and then
(for example after each game night) and copy the `backups` folder somewhere safe
(OneDrive, a USB drive):

```powershell
python manage.py backup              # creates backups\<date-time>\
python manage.py backup --keep 10    # same, but only keeps the newest 10
```

If `pg_dump` isn't found, add `--pg-dump "C:\Program Files\PostgreSQL\17\bin\pg_dump.exe"`.
Each backup folder contains a `README.txt` with the exact restore command.

### Ready-made games (game packs)

`game_packs/` holds complete games as JSON files. Add one to your library with:

```powershell
python manage.py import_game game_packs\dune-part-one.json
```

It arrives published and ready to play (an `"SD"` section in older files is ignored); edit it in the builder like any other game (edits create
a new version). Use `--draft` to import it unpublished, or `--title "New name"` for a second copy.

| Pack | Board | Notes |
|---|---|---|
| `dune-part-one.json` | 5 × 5, both rounds | Trivia from the 2021 film; 3 Daily Doubles, Final Jeopardy! |
| `general-knowledge-vol-2.json` | 4 × 5, both rounds | Geography, TV, the human body, holidays, artists, elements, presidents, rhymes |
| `sports-jeopardy-vol-1.json` | 4 × 5, both rounds | NFL, NBA, MLB, Olympics, Heisman winners, college hoops, record breakers |
| `sports-jeopardy-vol-2.json` | 4 × 5, both rounds | NFL nicknames, NBA, MLB, Olympics, college football, Heisman, March Madness, record holders |
| `girls-night-trivia.json` | 4 × 5, both rounds | Fashion, beauty, royals, kitchen, Taylor Swift, reality TV, Broadway, book club |
| `pop-culture-jeopardy.json` | 4 × 5, both rounds | Streaming, viral moments, celebrity couples, superheroes, music, awards, games, animation |
| `arizona-sports-jeopardy.json` | 4 × 5, both rounds | D-backs, Cardinals, Suns, Sun Devils, Hall of Famers, records, Valley sports |
| `dune-expert-edition.json` | 4 × 5, both rounds | Deliberately hard; Dune: Part One and Part Two only |
| `lebron-james-jeopardy.json` | 4 × 5, both rounds | All LeBron: Akron, the 2003 draft, brands, teams, titles, records, Team USA |
| `nba-jeopardy.json` | 4 × 5, both rounds | '80s, '90s, All-Star Weekend, underrated greats, relocation, lottery picks, champions, nicknames |
| `modern-era-sports-jeopardy.json` | 4 × 5, both rounds | NBA and NFL 2010–today, plus some college: Super Bowls, Mahomes, superteams, MVPs, draft day |
| `modern-sports-expert.json` | 3 × 5, both rounds | Very hard NBA/NFL (plus college) 2010–today; no number answers |
| `marvel-expert-edition.json` | 5 × 5, both rounds | Very hard MCU film trivia |
| `marvel-expert-edition-vol-2.json` | 3 × 5, both rounds | More hard MCU film trivia; no actor-name answers |
| `seinfeld-jeopardy.json` | 4 × 5, both rounds | Hard Seinfeld: plots, characters, schemes, catchphrases; no actors or years |
| `henry-danger-jeopardy.json` | 4 × 5, both rounds | Pretty hard Henry Danger: Swellview, the Man Cave crew, villains, powers, finale |
| `general-knowledge-vol-3.json` | 4 × 5, both rounds | Movies, weather, oceans, board games, mythology, famous firsts, Before & After, produce |

### Demo data with history

For a demo or screenshots, a **separate** database can be filled with sample players, games
and simulated finished games (never run this against your family database):

```powershell
python manage.py seed_demo --history 20
```

---

## Project structure

```
config/        settings (env-driven) and root URLs
apps/core/     dashboard, settings & sounds, demo-mode middleware, seed command
apps/players/  player profiles
apps/games/    game library, versions, rules, validation, snapshots, JSON import
apps/play/     game sessions, game engine, host + TV screens, results
apps/stats/    leaderboard, player stats, head-to-head, history (calculated, never stored)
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
