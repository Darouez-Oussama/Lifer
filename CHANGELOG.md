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
- `--demo` also creates a sample business.

### Dependencies

- New: [fpdf2](https://github.com/py-pdf/fpdf2) (LGPL-3.0), for the PDF documents.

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
