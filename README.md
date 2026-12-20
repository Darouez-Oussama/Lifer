# Lifer

[![CI](https://github.com/Darouez-Oussama/Lifer/actions/workflows/ci.yml/badge.svg)](https://github.com/Darouez-Oussama/Lifer/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/Darouez-Oussama/Lifer)](https://github.com/Darouez-Oussama/Lifer/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Lifer is a life planner that turns big goals into a realistic daily plan, and holds you to it.**
You split goals into tasks, lock the hours you will work, and Lifer works out what to do each day to meet every
deadline. It then scores how the day went and rewards you for keeping your word.

It runs on **Linux, Windows and Android**, in English, French and Arabic. Your data stays on your device, with an optional
sync to a free cloud database that you own.

![Lifer dashboard](docs/img/dashboard.png)

## What it does

- **Goals that plan themselves.** Split a goal into sub tasks to any depth. Lifer sets every sub task's deadline from
  the goal's window and your effort estimates.
- **A schedule you can't dodge.** Lock your weekly work sessions. Once a schedule starts, it cannot be changed.
- **A smart daily plan.** Each day your session time goes to the tasks that need it most to stay on time, and leftover
  time goes to working ahead. You can see weeks ahead which goals are on track and which are at risk.
- **Honest tracking.** Check in, run a focus timer, log what you did. Every day gets a score for plan completion,
  attendance and punctuality.
- **Rewards that mean something.** Finishing early, strong days and streaks earn credits, which you spend on rewards
  you choose. There are also levels, badges, habits and a weekly review.
- **Yours, everywhere.** Local-first storage, daily backups, optional sync across devices through your own free
  [Turso](https://turso.tech) database, reminders, and calendar export.
- **Works with Claude.** An optional server lets Claude (claude.ai, in a chat or a Project) read your accounts,
  analyse them and plan with you: goals, schedules, invoices and the books. Nothing is locked or booked without your
  OK. See [docs/MCP.md](docs/MCP.md).
- **A business side too.** Add business accounts next to your personal one: invoices, expenses, stock, accounting and
  payroll, kept apart from your own planning.

The full feature guide is in [docs/FEATURES.md](docs/FEATURES.md).

## Download

Get the latest app from the **[Releases page](https://github.com/Darouez-Oussama/Lifer/releases/latest)**:

| Platform | File | How to start |
|---|---|---|
| Android 7+ | `Lifer-Android.zip` | Open `Lifer.apk` on the device and allow installing it (guide inside) |
| Linux (x86-64) | `Lifer-Linux.zip` | Unzip, then run `./Lifer`, or `./install.sh` for a menu entry and reminders |
| Windows 10/11 | `Lifer-Windows.zip` | Unzip and double-click `Lifer.exe` |

## Run from source

You need Python 3.10 or newer.

```bash
git clone https://github.com/Darouez-Oussama/Lifer.git
cd Lifer
./run.sh              # creates .venv, installs the dependencies, opens Lifer
./run.sh --demo       # try it with 3 weeks of sample data (kept apart from your own data)
```

On Windows, or without `run.sh`:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip ...
.venv/bin/python src/main.py
```

When run from source, your data is stored in `data/` inside the project.

## Build the apps

Install the build tools first: `.venv/bin/pip install -r requirements-dev.txt`.

| Target | Command | Result |
|---|---|---|
| Linux | `./build_linux.sh` | `dist/linux/Lifer` |
| Windows (on Windows) | `build_windows.bat` | `dist\windows\Lifer.exe` |
| Android | `.venv/bin/flet build apk` | `build/apk/lifer.apk` |

The first Android build downloads Flutter, the Android SDK and a JDK (several GB). Signing, the CI pipeline and
releases are explained in [docs/BUILDING.md](docs/BUILDING.md).

## Tests

```bash
.venv/bin/pip install pytest
.venv/bin/python -m pytest -q
```

## Documentation

| Document | For |
|---|---|
| [docs/FEATURES.md](docs/FEATURES.md) | Every feature and the rules behind it |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | How the code works, with flowcharts |
| [docs/MCP.md](docs/MCP.md) | Using Lifer from claude.ai (the MCP server) |
| [docs/BUILDING.md](docs/BUILDING.md) | Building, signing, CI and releases |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Making a change |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |

## License

[MIT](LICENSE) © 2026 Darouez-Oussama
