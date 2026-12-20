# Family Jeopardy! – Architecture

This document records how the app is built and **why**. It is the source of truth for
design decisions; update it when a decision changes.

---

## 1. Guiding principles

1. **Small and reliable beats big and unfinished.** Build the core game exceptionally well;
   leave room for future features without building them early.
2. **$0 to operate.** Runs on the host's Windows PC. No paid hosting, storage or services.
3. **The database is the source of truth.** Nothing important lives only in the browser.
4. **History is permanent.** Played games keep the exact content, rules and scores they had.
5. **Rules are enforced on the server.** The UI helps, but the backend and database refuse
   invalid data even if someone bypasses the UI.

---

## 2. Technology stack

| Layer | Choice | Why |
|---|---|---|
| Backend | Django 5.2 LTS (Python 3.12+) | Migrations, auth, forms, validation and an admin built in. Long-term support. |
| Database | PostgreSQL 16+ | Relational integrity, real constraints, JSON columns for snapshots. |
| UI | Django templates + HTMX + Alpine.js | Interactive pages without a separate JavaScript app or build step. |
| Styling | Plain CSS with variables | No tooling; easy to theme. |
| Fonts/JS | Bundled in `static/` | Works with no internet on game night. |
| Tests | pytest + pytest-django | Run against real PostgreSQL locally and in GitHub Actions. |
| CI | GitHub Actions | Free for public repos; runs tests on every push. |

**Why not React?** It would add a second codebase, an API layer and a build pipeline, with
little benefit for a single-host app. HTMX/Alpine keeps one codebase.

---

## 3. Deployment model

### Now: local, private family instance
```
Windows laptop
 ├─ PostgreSQL (Windows service, starts automatically)
 ├─ Django app  →  http://localhost:8000          (host view, on the laptop screen)
 │                 http://localhost:8000/…/display (board, on the TV via HDMI)
 └─ media\  (uploaded avatars + sounds)
```
* The host signs in once (session lasts 30 days on that laptop).
* GitHub holds **code and docs only**. Family data never leaves the PC.

### Later (optional): public read-only demo
Same code, **separate deployment, separate database**, started with `DEMO_MODE=true`:
* No login page, no admin, every write request returns HTTP 403.
* Database is filled by `python manage.py seed_demo` – fictional players and games only.
* Because it is a different database, family data cannot leak into it.
* Free hosting options will be compared in Phase 6. If none is genuinely free and
  reliable, the README screenshots + a short screen recording serve as the demo.

### Database choice for local use

| Option | Pros | Cons |
|---|---|---|
| **PostgreSQL installed on Windows** ✅ | Runs as a Windows service – always on, survives reboots. No extra software. Includes pgAdmin and `pg_dump` for backups. Same engine as CI. | One-time installer (~5 min). |
| PostgreSQL in Docker Desktop | Easy to reset; version pinned in a file. | Docker Desktop must be running before game night; uses WSL2 and several GB of RAM; data lives in a Docker volume that's easy to delete by accident. |
| SQLite | Zero setup. | Behaves differently from PostgreSQL (constraints, JSON, concurrency). Moving family data later means an export/import. |

**Decision: native PostgreSQL on Windows.** It's the simplest setup that's still reliable
and is always running when the laptop is on.

### Uploaded files
**Decision: store uploads on the local disk (`MEDIA_ROOT`, default `.\media`)**, not in the
database.
* Simplest $0 option; files are ordinary files you can see and back up.
* Django's storage layer is used everywhere, so switching to free object storage later is
  a settings change, not a code change.
* `media/` is git-ignored. Uploaded files are served through a view that requires the host
  login.
* The public demo will use no uploads (avatars fall back to colored initials).

### Backups
`python manage.py backup` runs `pg_dump` (custom format) and copies `media\` into
`backups\<date-time>\`, with a README containing the restore command. `--keep N` prunes old
backups. It's a Python command rather than a PowerShell script so it's tested in CI and works on
any OS; on Windows it finds `pg_dump` under `C:\Program Files\PostgreSQL\*\bin` automatically.

---

## 4. Code layout

```
family-jeopardy/
├─ config/            Django settings (env-driven), root URLs
├─ apps/
│  ├─ core/           dashboard, settings & sounds, demo-mode middleware, seed command
│  ├─ players/        Player profiles
│  ├─ games/          game library: templates, versions, rounds, categories, clues
│  │   ├─ rules.py      board defaults + PlayRules (one definition of play rules)
│  │   ├─ services.py   create / copy / validate / publish / snapshot / reuse / tags
│  │   ├─ builder.py    saves the whole builder page in one transaction
│  │   └─ importers.py  load a game from JSON
│  └─ play/           live + historical sessions, score ledger
│      ├─ services.py   create / start a session (2–7 player checks, snapshot)
│      ├─ engine.py     every host action: clues, judging, Daily Doubles, undo,
│      │                rounds, Final Jeopardy, pause/end, results
│      └─ presenters.py turns a session into what the host and TV screens show
├─ templates/         shared layout + pages
├─ static/            CSS, bundled JS and fonts
├─ demo_data/         sample players + games (JSON)
└─ docs/
```
**Pattern:** views stay thin; rules live in `services.py` modules, which are what tests
exercise. Stats will get their own `apps/stats` module in Phase 4 (no models – queries only).

---

## 5. Data model

```mermaid
erDiagram
    GameTemplate ||--o{ GameVersion : "has versions"
    GameTemplate }o--o{ Tag : tagged
    GameVersion ||--o{ Round : "J, DJ, FJ, SD"
    Round ||--o{ Category : columns
    Category ||--o{ Clue : rows
    GameVersion ||--o{ GameSession : "played as"
    GameSession ||--o{ SessionPlayer : seats
    Player ||--o{ SessionPlayer : "plays in"
    GameSession ||--o{ SessionClue : "board state"
    GameSession ||--o{ ScoreEvent : ledger
    SessionPlayer ||--o{ ScoreEvent : "score changes"
    SessionPlayer ||--o| FinalEntry : "FJ wager"
```

### Content (library)
* **GameTemplate** – what you see in the library: title, description, tags, dates.
* **GameVersion** – numbered content. `draft` (editable) → `published` (locked forever).
  * Editing a published game creates a new draft copied from it (`based_on` records lineage).
  * At most one draft per game (database constraint).
  * Holds the **default play rules** (see §6).
* **Round** – `J` Jeopardy, `DJ` Double Jeopardy, `FJ` Final Jeopardy (`SD` exists only in older saved games).
  Holds the **board structure**: number of categories, point values per row, number of Daily Doubles.
* **Category / Clue** – a clue's value defaults to its row value but can be customized.
* **Reusing content** copies a category's title, clues and responses into a draft column (the column
  keeps its own point values and Daily Double markers). Old and new games never share rows.
* **Board shape after creation:** categories can be added or removed in a draft; the number of rows
  is fixed when the game is created (duplicate the game to change it).

**Locking is enforced in the model layer:** saving or deleting anything inside a published
version raises `LockedContentError`; played versions are also `PROTECT`ed in the database.

### Play (sessions)
* **GameSession** – one play-through. Stores:
  * `content_snapshot` – full JSON copy of the version's content (history never changes),
  * `rules` – the exact play rules used,
  * `status`, `stage`, `outcome`, and a `revision` counter for display sync.
* **SessionPlayer** – a seat (1–6). Unique player per session and unique seat number are
  database constraints, so a 7th player or a duplicate can't be inserted by any code path.
  Results (`final_score`, `rank`, `is_winner`) are **derived from the ledger** when the game
  ends and recalculated after any correction – never typed in.
* **ScoreEvent** – append-only ledger: `correct`, `incorrect`, `daily_double`, `final`,
  `manual`, `correction`. A score is the sum of a seat's events. Undo/corrections add a
  reversing event that points at the one it cancels. `requested_delta` records what would
  have happened before a $0 floor was applied.
* **SessionClue** – which clues are done: `answered`, `unanswered`, or `skipped`.
* **FinalEntry** – one private wager + response per eligible player.

---

## 6. Rules

### Board structure (saved with each game version)
| Setting | Default | Allowed |
|---|---|---|
| Categories per round | 6 | 1–8 |
| Clues per category | 5 | 1–8 |
| Values (J) | 100–500 | any positive, per row, overridable per clue |
| Values (DJ) | 200–1000 | same |
| Daily Doubles | J: 1, DJ: 2 | 0 – number of clues |

### Play rules (defaults on the version, host may override at launch, copied to the session)
| Rule | Default | Options |
|---|---|---|
| Negative scores | Allowed | Allowed / Minimum $0 (wrong answers floor at $0) |
| Skip questions | Allowed | on / off |
| Display timer | Off | 3–120 s, visual only – never auto-judges |
| Daily Double max wager | Traditional | Traditional = greater of score or round's top value; or score only |

`PlayRules` (in `apps/games/rules.py`) is the single definition. New rules get a default, so
older sessions keep loading.

### Players
* 2–7 players per game, no duplicates, no archived players – checked in
  `play.services.create_session` **and** by database constraints.
* Host picks who answered; no buzzer hardware in v1.

### Answering
* **Correct:** + clue value; clue closes.
* **Wrong:** − clue value (floored at $0 if negatives are off); clue stays open for others.
* **No one / skip:** host closes the clue with no points (`unanswered` or `skipped`).

### Daily Doubles
* Only the player who found it answers. Wager limits: minimum $5 (or $0 if their maximum is
  under $5); maximum per the game's rule (traditional = greater of score or the round's top value).
* The TV shows a Daily Double splash; Daily Double locations are visible only on the host screen.

### Undo
* **Undo** reverses the latest score change with a correction entry (history is kept).
* Undoing a correct answer reopens that clue; undoing a wrong answer lets that player answer again;
  undoing a Final Jeopardy judgement un-judges that player.

### Final Jeopardy
* Players with **$0 or less sit out** – they cannot wager.
* Order: category shown → private wagers (pass the laptop) → clue revealed (timer) → private
  responses (pass the laptop) → host reveals and judges each player → finish.
* Wager range: $0 to current score. Entries are locked once submitted and never shown to the next player.
* The correct response is hidden on the host screen until judging, because the laptop is passed around.
* Reveal, per player: **Show answer** puts the response on the TV with the wager hidden (`final.shown`);
  **Correct/Wrong** then reveals the wager and applies it (`final.revealed`). Judging without showing
  first reveals both at once.
* Players are listed (host and TV) by their score going into Final, lowest first, from
  `final.start_scores`. The TV shows the correct response after the first correct reveal, or once all are judged.

### Contestant introductions
* **Start intros** (host, while the board is showing) sets `live_state.intro`; the TV shows one contestant's
  photo and name at a time, in seat order (the order they were picked). The host screen shows that
  contestant's bio plus the full list. Bios are never rendered by the TV templates.
* Clues and round changes are blocked during intros. Finishing increments `intros_done`, which makes the
  TV replay the round splash as the board returns.

### No one above $0 after Double Jeopardy
Nobody can wager, so Final Jeopardy is skipped and the game ends: highest score wins, ties share
the win (outcome `no_final`).

*History note:* an earlier version had a Sudden Death tiebreaker. It was removed to keep the game
simple. Old games that ended that way keep their recorded winner and still display; old Sudden
Death rounds in saved game versions and in game files are ignored.

### Ending a game
| Action | Status | Counts in stats? |
|---|---|---|
| Finish normally | `completed`, outcome `final` or `no_final` | Yes |
| End & save early | `completed`, outcome `ended_early` | Yes |
| Pause | `paused` – resumes exactly where it stopped | Not until completed |
| Abandon | `abandoned` | No |
| Delete (History or results page) | row removed with its seats, score ledger and Final entries | No – removed everywhere |

Finished or abandoned games can be **deleted** by the host (e.g. practice rounds) after a
confirmation prompt; games in progress must be ended or abandoned first. This is the one place
history is removed rather than corrected, so `python manage.py backup` beforehand is a good habit.

Completed games can be **corrected afterwards** with `correction` events. Results and all
statistics recalculate automatically.

---

## 7. Statistics

All computed on demand in `apps/stats/services.py` from completed sessions (`SessionPlayer`
results); nothing is stored or entered by hand, so corrections show up immediately.
At family scale (hundreds of games) this is fast; if it ever isn't, the same functions can be
cached without changing any page.

* Archived players are hidden from the leaderboard by default (toggle to include them), but their
  games still count for everyone else's head-to-head and history.
* Post-game corrections add a `correction` score event (note required, prefixed "After game") and
  re-run `engine.compute_results`.

| Stat | Definition |
|---|---|
| Games played | Completed sessions the player sat in |
| Wins | Sessions where `is_winner` – every player tied for first gets a win |
| Win % | Wins ÷ games played |
| Cumulative points | Sum of **final scores** per game (not individual scoring events) |
| Average final score | Cumulative points ÷ games played |
| Highest game score | Max final score |
| Longest winning streak | Longest run of consecutive wins **in games the player played**; ties count as wins; games they missed don't break it |
| Head-to-head | For each pair, games both played: who finished higher by **rank**, else tie |
| Main leaderboard | Ranked by wins; shows games played and win % beside it so small samples are obvious |

**Winner rules:** highest final score(s) win; ties share the win. (Older Sudden Death games keep their
recorded winner; older `no_winner` games have no winner.) Head-to-head compares rank.

---

## 8. Live game screens and sync

* **Host view** (laptop) and **Display view** (TV) are separate pages for the same session.
* **Same laptop (TV as extended display):** the host page tells the display window to refresh
  instantly through the browser's `BroadcastChannel` API.
* **Any device on the home network:** the display also checks every second whether
  `session.revision` changed; the server answers `204 No Content` when nothing changed, so it's cheap.
  No WebSockets, Redis or paid services.
* Both screens render from `presenters.context()`, so they always agree.

### TV animations
The display re-renders whenever *anything* changes (even one score), so animations can't simply
run on every render. Elements opt in with `data-anim="name" data-anim-value="…"`; `game.js` keeps
the last value per name and adds `.enter` only when that value changes (`data-anim-num` also adds
`.up`/`.down` for score flashes). This gives: clue zoom from its board square (transform-origin
computed in the presenter), one-time round splash and board fill-in, answer reveal, per-player
Final Jeopardy flips, score flashes and confetti – all CSS, no animation library, and all disabled
under the OS "reduce motion" setting.

### Contestant bios
`Player.bio` (≤500 characters) is rendered only by the host panel (🎤 Intros list and the
tap-a-name popover on the host scoreboard), and only for players seated in that session. The TV
templates never reference it, and a test asserts bios never appear in the display output.

### Host safety
While a host action is in flight the panel ignores further clicks (`hx-indicator` + `hx-sync drop`),
so a double-tap can't score twice. Each scoring action shows a short toast (e.g. "+$400 Sam").
* Upgrade path: swap polling for Server-Sent Events or WebSockets later without changing the
  data model, because every change already increments `revision`.

---

## 9. Audio

* A small speaker button in the top-right of every screen (host and TV) opens a menu of the
  host's clips (e.g. Intro song, Outro song). Tapping one plays it; tapping it again stops it;
  starting another stops the first. The button lives outside the host panel that re-renders, so
  music keeps playing while the host scores clues.
* Clips are managed on the Settings page: upload (MP3/OGG/WAV/M4A, ≤25 MB), rename, show/hide in
  the menu, delete (which also deletes the file).
* **No copyrighted Jeopardy! audio is included in the repository**, and `media/` is git-ignored
  so personal uploads are never committed.

---

## 10. Security

| Concern | Approach |
|---|---|
| Private data | Every page and uploaded file requires the host login (`LoginRequiredMiddleware`). |
| Public demo | `DEMO_MODE` swaps login for read-only middleware; admin and login routes aren't registered. |
| Secrets | Only in `.env` (git-ignored). `.env.example` documents every variable. App refuses to start without a secret key when debug is off. |
| Players | No player accounts or passwords; one host controls everything. |
| Uploads | Extension and size checks. |
| Data integrity | Database constraints, transactions, locked versions, append-only score ledger. |

---

## 11. Future extensions (not built yet) – where they plug in

| Feature | Hook already in place |
|---|---|
| Phone buzzers | Add `SessionPlayer.join_token` + a `BuzzIn` model; host still judges via the same scoring service. `revision` sync already exists. |
| QR Final Jeopardy | `FinalEntry` is per-seat and independent of the laptop flow; a phone page would create the same record. |
| New game modes | `Round.Kind` + `GameSession.Stage` are enums; the snapshot format is versioned (`schema`). |
| More rules | Add a field to `PlayRules` with a default. |
| Shareable games | `game_packs/*.json` + `manage.py import_game` (same format as the demo games). |
| More stats | Stats are queries over results; no stored totals to migrate. |
| Cloud file storage | Change `STORAGES["default"]`. |

---

## 12. Development roadmap

| Phase | Scope | Status |
|---|---|---|
| 1 | Planning and decisions | ✅ Done |
| 2 | Project setup: settings, models, constraints, migrations, admin, login, demo mode, dashboard shell, sound button, demo data, tests, CI | ✅ Done |
| 3a | Players UI, game builder + library + versions + category reuse, settings/sounds | ✅ Done |
| 3b | Game setup, live host + display views, scoring engine, Daily Doubles, Final Jeopardy, Sudden Death, pause/resume/end | ✅ Done |
| 4 | Leaderboard, stats, head-to-head, history pages, post-game corrections, backup command | ✅ Done |
| 5 | Visual polish, animations, sync from other devices, mobile, full playtest | ✅ Done |
| 6 | Production settings, optional free public demo, final docs | Next |
