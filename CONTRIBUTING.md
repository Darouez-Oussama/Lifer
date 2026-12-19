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

Read [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) first: it shows where things live and how the main flows work.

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

## Open a pull request

Push a branch and open a pull request against `main`. CI runs the tests and builds the Linux, Windows and Android
apps. All checks must pass before the pull request can be merged. Each run's apps can be downloaded from the run's
*Artifacts* section, so you can try the change on a real device.

Never commit `data/`, `dist/`, `build/`, databases or signing keys. `.gitignore` already excludes them.

## Releasing (maintainers)

1. Set the new `version` in `pyproject.toml` and add a section to [CHANGELOG.md](CHANGELOG.md).
2. Merge to `main` and wait for CI to pass.
3. `git tag vX.Y.Z && git push origin vX.Y.Z`. CI builds the three apps again and publishes the GitHub Release.

Details and the one-time setup (signing secrets, branch protection) are in [docs/BUILDING.md](docs/BUILDING.md#ci-and-releases).
