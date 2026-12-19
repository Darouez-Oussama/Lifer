# Contributing to Lifer

Thanks for helping. This page covers what you need to make a change and get it merged.

## Set up

```bash
git clone https://github.com/Darouez-Oussama/Lifer.git
cd Lifer
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
./run.sh --demo        # the app with sample data, in data/demo/
```

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first: it shows where things live and how the main flows work. For
business accounts (`src/lifer/business/`), read [docs/BUSINESS.md → Changing it](docs/BUSINESS.md#code-map): the journal,
the lock triggers and how to add a table or a rule without breaking the books.

## Make the change

- **Logic belongs in the domain modules** (`src/lifer/*.py`). They must not import Flet: the background notifier and
  the tests run without a UI. Screens live in `src/lifer/ui/views/`.
- **Keep the rules.** The locks (schedules from their first day on, logs of past days after noon) are SQLite triggers in
  `db.py`. Don't weaken them to make a feature easier. [docs/FEATURES.md](docs/FEATURES.md) lists the rules users rely on,
  such as the score weights and the credit amounts. If you change one, update that page too.
- **Schema changes are additive only.** Add tables with `CREATE TABLE IF NOT EXISTS` and columns through `ADDED_COLUMNS` in
  `db.py`. Never rename or drop a column, because other devices and the cloud copy still use the old schema. A new table that should
  sync goes in `SYNCED_TABLES`.
- **Every user-facing text is translated.** Wrap it with `_()` (or `N_()` at import time, `E_()` for text saved in
  the database), then add the French and Arabic translations to `src/lifer/lang_fr.py` and `src/lifer/lang_ar.py`.
  `pytest tests/test_i18n.py` lists anything missing.
- **Add a test** for any new rule in `tests/`. Sync behaviour is tested against `tests/hrana_mock.py`, so no network is needed.

## Check it

```bash
.venv/bin/python -m pytest -q
```

Then try the change in the app (`./run.sh --demo`). For layout changes, check a narrow window too (the phone layout)
and Arabic (right to left).

## Branches

`dev` is the working branch: every change starts from `dev` and goes back into it through a pull request. `main`
only receives release merges from `dev`. Nobody commits directly to `main` or `dev`.

Name your branch with a prefix and a short lowercase-hyphenated name:

| Prefix | For | Example |
|---|---|---|
| `ft/` | a new feature or an improvement | `ft/habit-reminders` |
| `bf/` | a bug fix | `bf/demo-notifier` |
| `ci/` | CI, build scripts, packaging | `ci/cache-flutter` |
| `chore/` | docs, refactors, dependencies, version bumps | `chore/release-1.1.0` |

```bash
git switch dev && git pull
git switch -c ft/short-name
```

## Open a pull request

Push your branch and open a pull request **into `dev`**. CI runs the tests and builds the Linux, Windows and Android
apps. All checks must pass before the pull request can be merged. Each run's apps can be downloaded from the run's
*Artifacts* section, so you can try the change on a real device. Delete the branch after the merge.

Never commit `data/`, `dist/`, `build/`, databases or signing keys. `.gitignore` already excludes them.

## Releasing (maintainers)

1. On a `chore/release-X.Y.Z` branch from `dev`, set the new `version` in `pyproject.toml` and add a section to
   [CHANGELOG.md](CHANGELOG.md). Merge it into `dev` through a pull request.
2. Open a pull request **`dev` → `main`**, wait for CI and merge it.
3. Tag `main` and push the tag. CI builds the three apps again and publishes the GitHub Release:

   ```bash
   git switch main && git pull
   git tag vX.Y.Z && git push origin vX.Y.Z
   ```

Details and the one-time setup (signing secrets, branch protection) are in [docs/BUILDING.md](docs/BUILDING.md#ci-and-releases).
