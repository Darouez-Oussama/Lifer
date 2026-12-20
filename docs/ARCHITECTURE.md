# Lifer architecture

This page explains how Lifer is built and how its main flows work. It is written for developers. For what
the app does from a user's point of view, read [FEATURES.md](FEATURES.md).

- [Overview](#overview)
- [Code map](#code-map)
- [Startup](#startup)
- [The life of a day](#the-life-of-a-day)
- [From a goal to a daily plan](#from-a-goal-to-a-daily-plan)
- [Storage and immutability](#storage-and-immutability)
- [Business accounts](#business-accounts)
- [Cloud sync](#cloud-sync)
- [Reminders and background work](#reminders-and-background-work)
- [MCP server (Lifer for Claude)](#mcp-server-lifer-for-claude)
- [Translations](#translations)
- [Tests](#tests)
- [Build and release pipeline](#build-and-release-pipeline)

## Overview

- **Language and UI:** Python 3.10+ with [Flet](https://flet.dev) 1.1.4, which draws a Flutter UI from Python.
  The same code runs as a desktop window (Linux, Windows) and as an Android app.
- **Storage:** one local SQLite file (`lifer.db`). The app is local-first: every screen reads and writes this
  file, so it works offline.
- **Sync (optional):** a background thread mirrors the database to the user's own
  [Turso](https://turso.tech) (libSQL) database over HTTP, using only the standard library.
- **No server of ours:** there is no Lifer backend. Each user brings their own cloud database.
- **Optional MCP server (`server/`):** for using Lifer from claude.ai. The user hosts it; it is one more sync device
  over the same domain layer. See [MCP server](#mcp-server-lifer-for-claude) and [MCP.md](MCP.md).
- **Packaging:** `flet pack` (PyInstaller) makes one-file desktop executables. `flet build apk` makes the Android app.

```mermaid
flowchart TB
    main["src/main.py<br/>entry point"] --> ui
    main -- "--notifier" --> rem

    subgraph ui["UI layer: lifer/ui"]
        app["app.py<br/>shell, navigation, tick loop"]
        views["views/*<br/>dashboard, today, tasks, calendar,<br/>schedule, habits, inbox, review,<br/>reports, stats, rewards, settings"]
        shared["dialogs · features · components<br/>charts · theme · onboarding · recap"]
        app --> views --> shared
    end

    subgraph domain["Domain layer: lifer/*.py (no Flet imports)"]
        tasks["tasks<br/>task tree, date layout"]
        planner["planner<br/>capacity, allocation, projection"]
        tracking["tracking<br/>schedules, sessions, logs,<br/>reports, credits"]
        coach["coach<br/>exceptions, time blocks, timer,<br/>estimates, risk, weekly review"]
        others["habits · notes · search<br/>achievements · stats"]
        rem["reminders · desktop<br/>notifications, Linux helper"]
        backup["backup"]
    end

    ui --> domain
    tasks & planner & tracking & coach & others & rem & backup --> db[("db.py<br/>SQLite lifer.db<br/>schema + triggers")]
    db <-.-> sync["sync.py<br/>background thread"] <-.-> turso[("Turso<br/>user's own cloud DB")]
    claude(["claude.ai"]) -- "MCP over HTTPS" --> mcpsrv["server/lifer_mcp<br/>MCP server (optional, self-hosted)"]
    mcpsrv --> domain
    mcpsrv <-.-> turso
    i18n["i18n · lang_fr · lang_ar"] -.-> ui & domain
```

The domain modules never import Flet. That is what lets the background notifier (`--notifier`) and the
tests run without a window.

## Code map

| Path | Responsibility |
|---|---|
| `src/main.py` | Entry point. Handles `--demo` (separate data folder + sample data) and `--notifier` (headless reminder loop), then starts the Flet app |
| `src/lifer/accounts.py` | The accounts of this device (`accounts.json`): create, rename, remove, open; which account uses a cloud database |
| `src/lifer/db.py` | Schema, lock triggers, sync change-tracking triggers, data folder, per-device id ranges, backups with the token removed |
| `src/lifer/tasks.py` | `Task`/`Tree` model, automatic date layout (`layout_dates`), CRUD, reorder/move, quick-add parsing, undo of deletes |
| `src/lifer/planner.py` | `Capacity` (minutes per day from the locked schedule), `allocate` (the daily plan), frozen plans, `project` (future), `suggest_due` |
| `src/lifer/tracking.py` | Schedules, check-in/out, work logs and the noon rule, task completion, the daily report and score, credits ledger, streaks |
| `src/lifer/coach.py` | Exception days, schedule-ending warning, time blocks, focus timer + Pomodoro, smart estimates, at-risk helper, weekly review, savings goal, energy |
| `src/lifer/habits.py` | Habits, checks, streaks, weekly-target credits |
| `src/lifer/notes.py` | Inbox (quick capture) and notes/links on tasks |
| `src/lifer/search.py` | Case- and accent-insensitive search over tasks, notes and the inbox |
| `src/lifer/achievements.py` | The 12 badges and the level curve |
| `src/lifer/stats.py` | Statistics series, KPIs and smart insights |
| `src/lifer/reminders.py` | One list of upcoming reminders, used by Android scheduling, the desktop helper and the `.ics` export |
| `src/lifer/desktop.py` | Linux autostart entry and process control for the helper |
| `src/lifer/backup.py` | Daily automatic backup (14 kept) |
| `src/lifer/sync.py` | Turso client (Hrana over HTTP) and the `CloudSync` engine |
| `src/lifer/demo.py` | Three weeks of realistic sample data for `--demo` |
| `src/lifer/business/schema.py`, `money.py`, `core.py` | Tables, locks and views of a business; whole-number amounts and taxes; settings, contacts, products, ledger accounts |
| `src/lifer/business/docs.py` | Quotes, invoices, orders, bills, credit notes: drafts, issuing, numbers, stock cost, payments |
| `src/lifer/business/ledger.py` | Expenses, transfers, entries by hand, closing, reports, CSV, the check of the books |
| `src/lifer/business/hr.py` | Employees, leave on the business's working days, payroll |
| `src/lifer/business/work.py` | Tasks of employees, points, rewards (leave and bonuses are read by `hr.py`) |
| `src/lifer/business/pdf.py`, `arabic.py` | PDF documents and payslips; Arabic letter joining and text direction |
| `src/lifer/business/demo.py` | The sample business for `--demo` |
| `src/lifer/i18n.py`, `lang_fr.py`, `lang_ar.py` | Translation lookup, localized dates and durations, French and Arabic texts |
| `src/lifer/ui/app.py` | The `App` shell: navigation (sidebar or bottom bar), theme, keyboard shortcuts, undo, toasts, celebrations, the 1-second tick loop |
| `src/lifer/ui/accounts_ui.py` | Account switcher, forms and the Accounts card |
| `src/lifer/ui/business/*` | The screens of a business account |
| `src/lifer/ui/views/*` | One module per screen |
| `src/lifer/ui/onboarding.py`, `recap.py` | First-launch guide; morning recap |
| `server/lifer_mcp/` | The MCP server for claude.ai: OAuth login, account hub and sync, ~120 tools over the domain layer, previews, web pages. Not bundled in the apps |
| `server/deploy/` | Caddyfile, systemd unit, env example and Dockerfile for hosting the MCP server |
| `src/assets/` | Fonts, icons (generated by `packaging/make_icons.py`) |
| `packaging/` | Linux install scripts, Windows icon and Wine build script, Android install notes |

## Startup

```mermaid
flowchart TD
    start(["python src/main.py / Lifer executable / APK"]) --> args{arguments?}
    args -- "--demo" --> demo["LIFER_DATA = data/demo/<br/>(packaged: ~/.local/share/Lifer-demo)"]
    args -- "--notifier" --> notifier["reminders.run_notifier()<br/>headless loop, no Flet"]
    args -- none --> flet
    demo --> flet["ft.run(main)"]
    flet --> book["AccountBook()<br/>accounts.json, or the existing lifer.db<br/>as the first account"] --> dbinit["open the last account: Database(path, kind)<br/>data_dir(): LIFER_DATA › FLET_APP_STORAGE_DATA ›<br/>per-user folder (packaged) › ./data (source)<br/>rename momentum.db → lifer.db once<br/>CREATE TABLE IF NOT EXISTS, add columns,<br/>(re)install triggers, seed defaults"]
    dbinit --> appinit["App.__init__ · App._use(db)"]
    appinit --> lang["i18n.load() (device language)"]
    lang --> kind{kind?}
    kind -- business --> house
    kind -- personal --> cloud{cloud sync configured?}
    cloud -- no --> fin["tracking.finalize_days()<br/>score past days"]
    cloud -- yes --> later["wait: finalize after first sync<br/>(work from other devices counts)"]
    fin & later --> house["daily housekeeping:<br/>auto_backup() · ensure_plan(today) · forget old orders"]
    house --> build["build the UI · start tick loop · start sync thread"]
    build --> onboard{onboarded?}
    onboard -- no --> guide["3-step welcome guide"]
    onboard -- yes --> recap{first open today?}
    recap -- yes --> rc["morning recap"]
    recap -- no --> badges["show newly unlocked badges"]
```

The **tick loop** (`App._tick_loop`, once per second) handles time passing while the app is open:
at **midnight** it finalizes days and runs the housekeeping again; at **noon** (when yesterday's logs lock) it
finalizes yesterday; on Android it reschedules system notifications when data changed; it also updates the clock and
the timers.

## The life of a day

```mermaid
flowchart LR
    sched["Locked schedule<br/>(sessions per weekday)"] --> cap["Capacity.cap(day)<br/>minutes of today's sessions<br/>(0 on an exception day)"]
    cap --> plan["ensure_plan(today)<br/>allocate() once, then FROZEN<br/>daily_plans + daily_plan_meta"]
    plan --> blocks["time_blocks()<br/>plan laid into sessions"]
    blocks --> checkin["Check in<br/>work_sessions"]
    checkin --> work["Focus timer / Done / Log work<br/>work_logs"]
    work --> checkout["Check out (+ energy 1–5)"]
    checkout --> noon{"next day<br/>12:00"}
    noon --> lock["yesterday's logs locked<br/>(trigger)"]
    lock --> report["build_report()<br/>score = 60% plan + 25% attendance<br/>+ 15% punctuality"]
    report --> frozen["daily_reports (JSON, frozen)"]
    frozen --> credits["_day_rewards(): score, extra effort,<br/>streak → reward_ledger"]
    credits --> badges["achievements.check()<br/>badges + level"]
```

Before noon, the **open day** for logging is yesterday; from noon on it is today. The same rule exists twice: in
Python (`tracking.log_open_day`) for friendly error messages, and in SQL (`db.LOG_OPEN_DAY`) inside the triggers, which
have the final say.

Completing a task (`tracking.complete_task`) also finishes everything below it, pays its own credits
(`_task_reward`), and then **settles** the tree: a parent whose parts are all done becomes done, provided
the phase order allows it.

## From a goal to a daily plan

```mermaid
flowchart TD
    goal["Grand task<br/>start → deadline"] --> mode{mode}
    mode -- "seq (phases)" --> seq["each child gets a slice of the window<br/>∝ its effort (min weight 15)"]
    mode -- "par (parallel)" --> par["each child gets the whole window"]
    seq & par --> manual["manual dates kept,<br/>clamped into the parent window"]
    manual --> recurse["repeat for every level<br/>(layout_dates, recursive)"]
    recurse --> leaves["leaf tasks:<br/>start, due, est_minutes − logged = remaining"]
    leaves --> alloc
    subgraph alloc["planner.allocate(day, leaves, capacity)"]
        direction TB
        sort["active leaves (start ≤ day),<br/>sorted by due date, priority, tree order"] --> p1
        p1["pass 1 · required pace<br/>remaining ÷ working days left<br/>round up to 5, min 15"] --> p2
        p2["pass 2 · work ahead<br/>leftover to the most urgent,<br/>≤ 60% of the day per task, then free"]
    end
    alloc --> today["today: stored and frozen"]
    alloc --> future["later days: project() runs allocate()<br/>day after day (≤ 180 days)"]
    future --> health["finish date per task →<br/>on track / at risk / overdue,<br/>calendar load, insights,<br/>suggest_due (+15%)"]
```

`project()` starts from the frozen plan of today (minus what is already logged) and then simulates each later day
with the same allocator. Every forecast in the app (health badges, Gantt finish dates, "you are 6 days ahead",
the deadline suggestion, the at-risk helper) comes from this one simulation.

## Storage and immutability

### One file per account
Each account is a SQLite file of its own, so no query needs an account filter and accounts cannot mix:

```
<data folder>/accounts.json            id, kind, name, color of each account, and the active one
<data folder>/lifer.db                 the first account ("main")
<data folder>/accounts/<id>/lifer.db   the others; backups/ sits beside each file
<data folder>/deleted/                 files of removed accounts
```

`Database.kind` is `personal` or `business` and is stored in the synced setting `account_kind`. Name and color are
also kept in the local setting `device_account`, so a lost or broken `accounts.json` is rebuilt from the files.

`App.switch_account()` opens the new database, resets everything that belongs to one account (`App._use`), rebuilds
the window, and closes the old database in the background once its sync thread has ended (`CloudSync.retire`).

### Data model

```mermaid
erDiagram
    tasks ||--o{ tasks : "parent_id"
    tasks ||--o{ work_logs : "task_id"
    tasks ||--o{ daily_plans : "task_id"
    tasks ||--o{ task_notes : "task_id"
    tasks ||--o{ deadline_changes : "task_id"
    schedule_plans ||--o{ schedule_slots : "plan_id"
    daily_plan_meta ||--o{ daily_plans : "day"
    habits ||--o{ habit_checks : "habit_id"
    tasks {
        int id PK
        int parent_id FK
        text title
        int est_minutes "leaves only"
        text start_date
        text due_date
        text mode "seq or par"
        int manual_dates
        text status "todo, doing, done"
    }
    schedule_plans {
        int id PK
        text start_date
        text end_date
    }
    schedule_slots {
        int plan_id FK
        int weekday "0 = Monday"
        int start_min
        int end_min
    }
    work_sessions {
        int id PK
        text day
        text started_at
        text ended_at
        int energy
    }
    work_logs {
        int id PK
        int task_id FK
        text day
        int minutes
    }
    daily_plans {
        text day PK
        int task_id PK
        int minutes
    }
    daily_reports {
        text day PK
        int score "-1 = not scored"
        text data "frozen JSON"
    }
    reward_ledger {
        int id PK
        text day
        int amount
        text key UK "pays once"
    }
```

Other tables: `reward_catalog`, `settings` (key/value; also holds unlocked badges and review flags),
`exception_days`, `inbox`, and the sync bookkeeping tables `_sync_state` and `_sync_log`.

Schema changes are additive: `CREATE TABLE IF NOT EXISTS` plus `ADDED_COLUMNS` (an `ALTER TABLE … ADD COLUMN` list) run at every start.
There is no migration framework, so **never rename or drop a column**: older copies on other devices and in the
cloud still use it.

### Lock triggers *(db.LOCK_TRIGGERS)*
The app's "commitment" rules are SQLite triggers, so no UI bug can break them:

| Trigger | Rule |
|---|---|
| `lock_plan_update`, `lock_plan_delete`, `lock_slot_update`, `lock_slot_delete` | A schedule (and its slots) cannot change or be deleted from its first day on, and cannot be moved into the past |
| `lock_past_logs_update`, `lock_past_logs_delete` | Work logs before the open day (yesterday until noon, today after) are read-only |
| `lock_past_sessions_delete` | Check-in sessions of past days cannot be deleted |

Every lock steps aside only while sync writes data that another device already accepted
(`_sync_state.applying = 1`).

### Threads
Flet runs event handlers on worker threads, and sync runs on its own thread. `Database` therefore keeps **one
connection behind an `RLock`**. The file uses WAL mode, so the desktop notifier process can read while the app writes.

## Business accounts

`src/lifer/business/` holds the rules (no Flet), `src/lifer/ui/business/` the screens. This section is the overview;
**[BUSINESS.md](BUSINESS.md)** has the details: the data model table by table, the journal record by record, the lock
triggers, sync and number series, how to add a table or a rule, and the known limits.

```mermaid
flowchart LR
    quote[Quote] -->|convert| inv[Invoice] -->|convert| cn[Credit note]
    order[Purchase order] -->|convert| bill[Supplier bill] -->|convert| ref[Supplier refund]
    inv & cn & bill & ref --> moves[(biz_stock_moves)] --> stock[(biz_stock)]
    adj[Stock adjustments] --> moves
    pay[Payments] --> alloc[biz_allocations] --> bal[(biz_balances)]
    inv & cn & bill & ref --> bal
    inv & cn & bill & ref & pay & adj --> journal[(biz_journal)]
    exp[Expenses, transfers] --> journal
    entry[Entries by hand] --> journal
    run[Payroll runs] --> journal
    journal --> reports[Profit and loss, balance sheet,<br/>cash balances, taxes, months]
```

Round shapes are SQL **views**. Nothing that changes is stored as a running total, so two devices can't overwrite each other's
totals, and the journal can't disagree with the documents.

```mermaid
flowchart TD
    draft["Draft<br/>biz_docs.status = draft"] --> issue{"docs.issue()<br/>one transaction"}
    issue -->|"no lines, no contact, more than<br/>the source document, closed period"| stop[Refused: the draft stays]
    issue -->|"invoice or credit note dated before<br/>the last one of its series"| stop
    issue --> number["Number: highest seq of the kind,<br/>series and year + 1"] --> freeze["Copy contact, taxes, accounts<br/>and stock cost into the rows"] --> locked["Issued: triggers refuse<br/>any update or delete"]
    locked -->|wrong| fix["Credit note, refund<br/>or opposite record"]
```

- **Scales** (`money.py`): money in the smallest unit, quantities × 1000, unit prices × 100 more than money, percentages × 1000. In the
  journal a debit is above zero and a credit below.
- **Views read only frozen values**, so changing a tax or a cost never rewrites history.
- **Locks** (`schema.lock_triggers`) refuse changes to issued rows and anything dated in a closed period. Like `LOCK_TRIGGERS`, they
  step aside only while sync writes (`_sync_state.applying`). Rows from another device are therefore never refused;
  `ledger.problems()` looks for what that can break and the dashboard shows it.
- **Document numbers have no UNIQUE constraint:** sync writes with `INSERT OR REPLACE`, which would delete the other document. Devices
  get their own series instead (`docs.ensure_series`, table `biz_devices`).
- **Reversals** are rows with opposite amounts and `reverses_id`. A closing is the latest row of `biz_closings`; reopening adds a row.
- **Price-only credits:** a credit note or refund line with `restock = 0` is issued with `stocked = 0`, so the stock and journal views
  leave stock and cost of goods sold alone (a refund books the lower cost to 5100).
- **Columns added later** go in `schema.ADDED_COLUMNS`, which `db._add_columns()` applies to business files only.
- **`biz_balances`** reads allocations through two indexed subqueries (`doc_id` for invoices and bills, `credit_id` for credits); a
  single `CASE` match would scan every allocation for every document.
- **`ledger.problems()`** is cached until `conn.total_changes` moves, since the dashboard asks on every refresh.
- **PDF** (`pdf.py`) uses fpdf2 with small static fonts made by `packaging/make_pdf_fonts.py`. The usual shaping library has no Android
  build, so `arabic.py` joins the letters itself. The fonts are bundled with `--add-data` in the desktop build scripts.

## Cloud sync

```mermaid
sequenceDiagram
    autonumber
    participant UI as App (any screen)
    participant DB as local SQLite
    participant W as sync thread
    participant C as Turso (user's DB)
    participant O as other device

    UI->>DB: INSERT / UPDATE / DELETE
    DB->>DB: trigger adds (table, pk) to _sync_log
    loop every 15 s while changes wait, at least every 60 s
        W->>DB: read _sync_log + current rows
        W->>C: one transaction: upsert/delete rows<br/>+ append to _changes (table, pk, device)
        W->>DB: clear sent _sync_log entries
        W->>C: SELECT _changes WHERE seq > cloud_version
        C-->>W: changes made by other devices
        W->>C: fetch those rows
        W->>DB: write with applying=1<br/>(locks and tracking step aside)
        W->>DB: cloud_version = last seq
    end
    O->>C: its own pushes
```

Key decisions in `sync.py`:
- **Row-level, last write wins.** The cloud keeps an append-only `_changes` log. A device pulls the entries it has
  not seen and fetches the current row for each key. A row this device changed but has not pushed yet is not
  overwritten by a pull; it is pushed next, so the change that reaches the cloud last wins.
- **Daily plans sync as whole days** (`daily_plans_day` changes): a pulled plan of a day replaces the local plan of
  that day, so two devices never mix plans.
- **Ids never collide.** When sync is on, each device picks a random block once (`ensure_id_block`), and new rows in
  synced tables get ids from `block << 40` upwards (`db._Conn`).
- **Device-local settings never leave the device:** keys starting with `cloud_`, `notif_` or `device_`, plus `theme`
  and `onboarded`. That includes the token.
- **First connection:** `inspect()` tests the credentials and reports which side has data, then `connect()` does a full
  upload or a full download. A full upload writes a `*` reset marker. Other devices that see it back up their data
  first and then download everything.
- **One cloud database per account.** `_check_owner()` refuses a cloud database of another kind or one that another
  account on this device uses, before any write.
- **Tables added by an update.** An older version skips changes to tables it does not know while its `cloud_version`
  moves past them. `cloud_tables` records the known tables and columns, and `_fetch_new_tables()` downloads the new
  ones in full once after the update.
- **Failures:** offline means retrying with backoff (up to 5 min), and the sidebar shows the state.
- **Transport:** Hrana over HTTP (`/v2/pipeline`) with `urllib`, so it runs unchanged on Android.

## Reminders and background work

```mermaid
flowchart LR
    up["reminders.upcoming(db, days)<br/>sessions · session end · evening ·<br/>deadlines · schedule · review ·<br/>habits · pomodoro"] --> android["Android: schedule_android()<br/>next 7 days in the system<br/>(flet-notifications)"]
    up --> helper["Linux: Lifer --notifier<br/>every 30 s; syncs every 15 min<br/>while the app is closed"]
    up --> ics["Settings → Export .ics"]
```

The notifier is the same executable started with `--notifier` (autostart file `lifer-notifier.desktop`). It never
freezes a plan of its own (`store=False`), so it cannot fight with a plan made by another device. The pid files
`notifier.pid` and `app.pid` in the data folder keep a single helper running, and stop it from syncing while the
app itself is open.

## MCP server (Lifer for Claude)

`server/lifer_mcp` lets Claude in claude.ai use Lifer through remote MCP (Streamable HTTP at `/mcp`, OAuth 2.1 with
dynamic client registration). It lives outside `src/`, so the app builds never include it or its `mcp` dependency.
The user's guide is [MCP.md](MCP.md).

```mermaid
flowchart LR
    claude(["claude.ai"]) -- "OAuth: /register, /authorize" --> login["web.py /login<br/>owner password"]
    login -- "code → /token" --> claude
    claude -- "Bearer token<br/>tools/call" --> tools["tools_accounts · tools_personal<br/>tools_business (common.register)"]
    tools -- "confirm=false" --> dry["dryrun.preview<br/>same function on an<br/>in-memory copy"]
    tools -- "confirm=true / plain writes" --> hub["hub.Hub<br/>one Database + CloudSync<br/>per account"]
    dry -.-> hub
    hub --> domain["src/lifer · src/lifer/business<br/>(rules, locks, triggers)"]
    hub <-.-> turso[("Turso")] <-.-> apps["phone / PC apps"]
```

- **One rule set.** Tools translate arguments (names or ids, decimal amounts, `YYYY-MM-DD`) and call the domain
  functions. `ValueError`s and lock-trigger refusals come back to Claude as tool errors with the app's message.
- **Previews.** `db.tx()` can't nest, so a rollback is not possible. `dryrun.clone` copies the account into an in-memory
  SQLite with `Connection.backup` (same schema, triggers, views and id block) with sync off, runs the real function there
  and diffs the watched tables (journal, documents, stock, payroll, closings, schedules). The preview's document number
  and journal lines are therefore the real ones.
- **Sync and the day.** Reads that depend on today pull first when the last sync is over 30 s old. Writes kick a push.
  A tick thread does the app's daily work (finalize days, freeze today's plan after a successful sync, backups). The
  process runs in the owner's time zone (`LIFER_TZ`), because SQLite's `localtime` in the lock triggers reads `TZ`.
- **Secrets.** `server.db` keeps OAuth clients, codes, tokens and sessions as SHA-256 hashes. Cloud tokens are only shown
  on `/accounts/{id}`, never returned by a tool.

## Translations

- Texts in the code are English and wrapped: `_("Save")`, `_("{0} of {1} done", a, b)`.
- Texts defined at import time use `N_()` (marked now, translated where shown).
- Texts **saved in the database** (credit reasons) use `E_()`. They are stored in English and translated when displayed,
  so devices in different languages can share one cloud database.
- Dates go through `dt(day, "%a %b %d")` for localized names and word order. Arabic switches the UI to right-to-left.
- `lang_fr.py` and `lang_ar.py` map each English text to its translation. `tests/test_i18n.py` fails when a wrapped
  text has no French or Arabic translation, or when the `{placeholders}` differ.

## Tests

`pytest` (configured in `pyproject.toml`) runs everything in `tests/`. The tests need no display or network.

| File | Covers |
|---|---|
| `test_core.py` | Task tree, date layout, the planner, schedules and their locks, logs, reports and scoring, credits |
| `test_features.py` | Planning helpers, habits, reminders, the desktop helper, backups, undo, data folder and database-file rename |
| `test_accounts.py` | Account list, separate data, removal, cloud ownership, tables added by an update, reminders of several accounts |
| `test_business.py` | Amounts and taxes, documents, payments, stock cost, reports, closing, payroll, employee tasks and rewards, PDF, numbering on two synced devices |
| `test_i18n.py` | Every wrapped text has French and Arabic translations with the same placeholders |
| `test_mcp.py` | The MCP server: tools in-process, previews that write nothing, lock refusals, sync to a "phone", OAuth over HTTP (skipped without `mcp`) |
| `test_sync.py` | Sync between simulated devices against `hrana_mock.py`, a local stand-in for Turso's HTTP API |

## Build and release pipeline

```mermaid
flowchart LR
    push["push to main or dev /<br/>pull request /<br/>tag v*"] --> test["test<br/>pytest on Python 3.10 + 3.12"]
    test --> lin["build-linux<br/>build_linux.sh"]
    test --> win["build-windows<br/>build_windows.bat"]
    test --> apk["build-android<br/>flet build apk (signed)"]
    lin & win & apk --> arts["artifacts<br/>Lifer-Linux.zip · Lifer-Windows.zip ·<br/>Lifer-Android.zip"]
    arts --> tag{tag v*?}
    tag -- no --> done(["checks green → PR can merge"])
    tag -- yes --> check["tag == v + pyproject version?"]
    check --> rel["GitHub Release<br/>with the 3 zips"]
```

The workflow is `.github/workflows/ci.yml`. Details, secrets and the release steps are in [BUILDING.md](BUILDING.md).
