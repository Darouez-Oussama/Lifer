# Changelog

All notable changes to Lifer. Versions follow `version` in `pyproject.toml`. Each release is published from
a `v<version>` tag on the [Releases page](https://github.com/Darouez-Oussama/Lifer/releases).

## Unreleased

### Features

- **Accounts:** as many personal and business accounts as you like, each with its own data, settings, backups, cloud
  database and reminders.
- **Business accounts:** quotes, invoices and credit notes with PDF export, purchase orders and supplier bills, expenses,
  payments and advances, stock with average cost, cash and bank accounts, accounting reports with period closing and CSV
  export, employees, leave and payroll. One currency per business, with your own taxes and payroll rules.
- **Employee tasks and rewards:** tasks earn points, and points buy leave days, salary bonuses or any reward you define.
- **Credit notes and refunds can change only the price:** a switch per stocked line says whether goods come back or go back.
- **Working week:** payroll and leave count the days your business works (Monday to Friday, Sunday to Thursday, Monday
  to Saturday or any days).
- **Per-document taxes** such as a stamp duty, charged once per invoice. The tax report has one row per tax.
- **Invoice and credit note numbers follow their dates:** issuing one dated before the last one is refused.
- Documentation: [docs/BUSINESS.md](docs/BUSINESS.md), the complete guide to business accounts.
- `--demo` also creates a sample business.
- **Lifer for Claude (MCP server):** a new `server/` folder runs a remote MCP server, so Claude in claude.ai (chat or
  Projects) can create personal or business accounts, read and analyse them, and change them with about 120 tools.
  It keeps its own copy of each account and syncs with your Turso databases like another device. OAuth login with
  your password; cloud tokens stay on the server's web pages; every action that books, locks or deletes is previewed
  first and needs your confirmation. Free setup guide: [docs/MCP.md](docs/MCP.md).

### Dependencies

- New: [fpdf2](https://github.com/py-pdf/fpdf2) 2.8.9 (LGPL-3.0), for the PDF documents. 2.9.0 needs Python 3.11,
  and Lifer supports 3.10.
- `run.sh` reinstalls the requirements when `requirements.txt` changed.
- The MCP server (not the app) needs [mcp](https://github.com/modelcontextprotocol/python-sdk) 2.3.0 (MIT), listed in
  `server/requirements.txt`.

### Fixed

- A reward whose title looked like one of the app's own sentences could be shown translated.
- Cloud sync: a device that was updated now also receives rows of tables and columns the older version did not know.

## 1.0.1 (unreleased)

The first public release, under the new name **Lifer** (the app used to be called Momentum).

### Features

- Grand tasks with sub tasks to any depth, automatic deadlines (phases or parallel), and a suggested deadline for new goals.
- Locked weekly work schedule, smart daily plan, time blocks, exception days and the at-risk helper.
- Today screen with check-in/out, focus timer and Pomodoro, work logging (yesterday until noon), inbox, notes and
  search.
- Daily report and score, credits and rewards, levels, 12 badges, habits, weekly review and morning recap.
- Dashboard, calendar with Gantt timeline, statistics and smart insights.
- Optional cloud sync through your own Turso database, daily backups, `.ics` export, reminders (Android and Linux
  even when the app is closed).
- English, French and Arabic.
- Apps for Android, Linux and Windows, built and released by GitHub Actions.

### Changed by the rename

- **Android:** the application id is now `app.lifer.lifer` and the APK is signed with a new release key. Lifer installs
  next to the old Momentum app instead of over it. Move your data with cloud sync (see
  [docs/BUILDING.md](docs/BUILDING.md#moving-from-the-old-momentum-app)).
- **Desktop:** the database file is now `lifer.db`. An existing `momentum.db` in the data folder is renamed
  automatically at the first start.
- The environment variable for a custom data folder is now `LIFER_DATA` (was `MOMENTUM_DATA`).
- Calendar export events now use `@lifer` ids. Delete an earlier import before importing again.
