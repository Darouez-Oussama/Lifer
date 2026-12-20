# Lifer

Lifer is a life planner for Linux, Windows and Android. Users split goals ("grand tasks") into sub tasks with
estimates and lock weekly work sessions. Lifer computes a frozen daily plan that meets every deadline, tracks
check-ins and logged work, scores each day (60% plan, 25% attendance, 15% punctuality) and pays credits for rewards.
Data is local-first SQLite, with optional sync to the user's own Turso database. The UI is in English, French and Arabic (RTL).

Stack: Python 3.10+, Flet 1.1.4 (Flutter UI), SQLite, Turso over HTTP (stdlib only), `flet pack` (PyInstaller) for
desktop, `flet build apk` for Android. MIT licensed. Repo: github.com/Darouez-Oussama/Lifer.

## Commands

```bash
./run.sh                      # run from source (creates .venv); data in ./data
./run.sh --demo               # sample data in ./data/demo
.venv/bin/python -m pytest -q # tests (no display or network needed)
./build_linux.sh              # → dist/linux/Lifer
.venv/bin/flet build apk      # → build/apk/lifer.apk (signing: docs/BUILDING.md)
build_windows.bat             # on Windows → dist\windows\Lifer.exe
.venv/bin/pip install -r server/requirements.txt   # the MCP server's dependency (mcp); tests/test_mcp.py needs it
cd server && ../.venv/bin/python -m lifer_mcp      # MCP server (env: LIFER_PUBLIC_URL, LIFER_TZ, LIFER_PASSWORD_HASH)
```

## Layout

- `src/main.py`: entry point (`--demo`, `--notifier`)
- `src/lifer/*.py`: domain logic, **no Flet imports** (`tasks`, `planner`, `tracking`, `coach`, `habits`, `notes`,
  `search`, `achievements`, `stats`, `reminders`, `desktop`, `backup`, `sync`, `db`, `i18n`, `lang_fr`, `lang_ar`)
- `src/lifer/accounts.py`: the accounts of the device (one SQLite file each, personal or business)
- `src/lifer/business/*.py`: business accounts, **no Flet imports** (`schema` tables/locks/views, `money`, `core`, `docs`,
  `ledger`, `hr`, `work`, `pdf`, `arabic`, `demo`)
- `src/lifer/ui/`: the `App` shell (`app.py`), shared widgets and dialogs, one module per screen in `views/`, business
  screens in `business/`
- `server/lifer_mcp/`: the MCP server for claude.ai (OAuth, account hub + sync, tools over the domain layer, previews,
  web pages); `server/deploy/`: Caddy, systemd, Docker. Outside `src/`, so never bundled in the apps. Guide: `docs/MCP.md`
- `tests/`: pytest. `hrana_mock.py` stands in for Turso.
- `.github/workflows/ci.yml`: tests + 3 builds on every push/PR; a `v*` tag also publishes a release

## Git workflow (everyone follows it: people and Claude)

- **`dev` is the working branch.** All work starts from `dev` and goes back into `dev` through a pull request.
  **`main` only receives release merges from `dev`.** Never commit or push directly to `main` or `dev`.
- One branch per change, made from an up-to-date `dev`, named with a prefix and a short lowercase-hyphenated name:

  | Prefix | For | Example |
  |---|---|---|
  | `ft/` | a new feature or an improvement | `ft/habit-reminders` |
  | `bf/` | a bug fix | `bf/demo-notifier` |
  | `ci/` | CI, build scripts, packaging | `ci/cache-flutter` |
  | `chore/` | docs, refactors, dependencies, version bumps | `chore/release-1.1.0` |

  ```bash
  git switch dev && git pull
  git switch -c ft/short-name
  # ...commit...
  git push -u origin ft/short-name   # then open a PR into dev
  ```
- PRs target **`dev`**. CI (tests + the 3 builds) must pass before merging. Delete the branch after the merge.
- **Release:** on `chore/release-X.Y.Z` (from `dev`), set `version` in `pyproject.toml` and add the `CHANGELOG.md`
  section, then PR it into `dev`. Next, open a PR **`dev` → `main`**. After it is merged, tag `main` and push the tag:
  `git switch main && git pull && git tag vX.Y.Z && git push origin vX.Y.Z`. CI publishes the GitHub Release.
  Never delete or move a tag while its CI run is still going.
- If anything ever lands on `main` that `dev` lacks, merge `main` back into `dev` right away, so `dev` always contains `main`.
- Before you start, check which branch you are on. If it is `main` or `dev`, make a correctly named branch first.

## Rules for changes

- Texts in `server/` are English only and don't use `_()` (Claude reads them and answers in the user's language).
  Tools call the domain functions, never re-implement a rule; anything that writes to the books, locks a schedule or
  deletes takes `confirm` and previews through `dryrun.preview`. Cloud tokens never go through a tool.
- Wrap every user-facing text in `_()` (`N_()` at import time, `E_()` for text stored in the DB) and add French and
  Arabic translations in `lang_fr.py` / `lang_ar.py`. `tests/test_i18n.py` enforces this.
- The schedule and work-log locks are SQLite triggers (`db.LOCK_TRIGGERS`), and so are the business locks on issued
  documents, payments and closed periods (`business/schema.lock_triggers`). Never weaken them: correct with a reversing
  record. Sync bypasses them only through `_sync_state.applying`.
- Business amounts are whole numbers at fixed scales (`business/money.py`), never floats. Every record that touches the
  books must sum to zero in `biz_journal`.
- Schema changes are additive only (`CREATE TABLE IF NOT EXISTS`, `ADDED_COLUMNS`). Never rename or drop columns:
  other devices and the cloud copy still use them. New synced tables go in `SYNCED_TABLES` (business: `schema.TABLES`
  and `schema.ADDED_COLUMNS`).
- Settings starting with `cloud_`, `notif_` or `device_` (plus `theme`, `onboarded`) stay on the device and are never synced.
- Never change `bundle_id = "app.lifer.lifer"` in `pyproject.toml`, and never commit keystores, `data/`, `dist/` or `*.db`.
- If a change alters a user-visible rule (score weights, credit amounts, limits), update `docs/FEATURES.md` too. If
  it changes a flow, update the matching diagram in `docs/ARCHITECTURE.md`. Business changes also update
  `docs/BUSINESS.md` (rules reference, journal table, data model). New or changed MCP tools update `docs/MCP.md`
  and, for a rule Claude must know, `server/lifer_mcp/instructions.md`.
- GUI checks: run the app in a nested display (`Xephyr :5`, `DISPLAY=:5`), never on the user's live desktop.
- `build_linux.sh` (`flet pack`) wipes `build/` and `dist/linux/`. Keep logs and scripts elsewhere.
- Long `flet build` runs should be started detached (their own session), so they survive the session ending.

## Read more

- `docs/README.md`: index of the documentation
- `docs/FEATURES.md`: every feature and its exact rules
- `docs/ARCHITECTURE.md`: code map and flowcharts (startup, day lifecycle, planner, storage and locks, sync, reminders)
- `docs/BUSINESS.md`: business accounts in full (user guide, rules, journal, data model, locks, known limits)
- `docs/BUILDING.md`: builds, Android signing, CI secrets, release steps
- `docs/MCP.md`: the MCP server: setup, security, tools
- `CONTRIBUTING.md`, `CHANGELOG.md`
