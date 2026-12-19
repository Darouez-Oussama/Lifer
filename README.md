# Lifer — life planner

*(formerly Momentum)*

A dark-mode, animated life-management app written in Python ([Flet](https://flet.dev), Flutter UI). It is a native desktop app (Linux, Windows, macOS) and an Android app. Data lives in a local SQLite database and can be synced to your own free cloud database.

## What it does

| Area | What you get |
|---|---|
| **Grand tasks** | Goals with a start and a deadline, split into sub tasks → sub-sub tasks → … (any depth). Each leaf task has an effort estimate. |
| **Automatic deadlines** | Sub-task dates are computed from the parent window. In *phases* mode each child gets a slice proportional to its effort; in *parallel* mode children share the window. You can still fix dates yourself. "Compute deadline for me" proposes a realistic end date for a new grand task from your current workload and schedule, plus a 15% buffer. |
| **Locked work schedule** | You define your work sessions (start/end per weekday) for **at least one week**. A queued schedule can still be fixed or deleted until its first day; **from the day it starts it cannot be modified or deleted**; SQLite triggers enforce this. The next period can only start after the current one ends. |
| **Smart daily plan** | Every day, your session time is distributed over open tasks: each task gets the pace it needs to meet its deadline, with the earliest deadline first. Leftover time goes to working ahead. A 1-week goal therefore gets more of your days than a 2-week goal. The plan of the day is frozen once generated. |
| **Today** | Live clock. **Check in / Check out** records when you really start and stop. Press **Done** on a task and enter how long you worked; tick "finished" when the whole task is done. |
| **Daily report** | Each day is scored and frozen the next day at 12:00: until noon you can still log work you forgot yesterday (Log work → *Yesterday*). Score = plan completion (60%) + attendance during locked sessions (25%) + punctuality, i.e. started within 10 min (15%). Each task is marked done / partial / missed / bonus. Older work logs are locked. |
| **Rewards** | Finishing before deadlines, finishing faster than estimated (with at least 40% of the estimate really logged), strong days and streaks earn credits (1 credit ≈ 1 minute of fun). Spend them on gaming, a movie, a day off… You can add your own rewards. |
| **Levels & badges** | Your level grows with the credits you earned in total (spending never lowers it). 12 badges for milestones: first goal, goal finished early, 3/7/30-day streaks, 10/100 hours, a perfect day, 4 weekly reviews in a row… Each unlock gets a small celebration. |
| **Morning recap** | On the first open of a day: yesterday's score, credits, streak and level, then today's plan. Before noon it offers to log forgotten work. |
| **Calendar** | Month view with goal bars, deadlines, worked hours, projected load and daily scores, plus a **Gantt timeline** with projected finish dates. Drag the end of a goal's bar to move its deadline (the move and its reason are recorded). Pick a day to start a new goal there. |
| **Statistics** | Planned vs. worked, daily scores, time per goal, weekday profile, a consistency heat-map, estimate accuracy and goal health. |
| **Cloud sync** | Optional. Each person connects their own free [Turso](https://turso.tech) database: a copy of everything, kept up to date in the background, usable from several devices. Works offline and catches up later. |
| **Insights** | "You're 6 days ahead on X", "Y will miss its deadline by 3 days", "next week is overbooked", "tasks take 1.4× your estimates"… |
| **Focus timer** | ▶ on a task starts a timer (and checks you in). Stop it and the real minutes are pre-filled in the log. Optional **Pomodoro** rhythm (Settings): 25 min focus / 5 min break with a ring and a reminder at each switch; breaks are not logged. |
| **Drag, drop & swipe** | Drag sub tasks, goals and today's plan into order (time blocks follow), drag inbox ideas onto a goal, "Move to…" any task, quick-add several sub tasks at once ("Write intro 2h"), rename in place. On a phone: swipe a plan card right for *Done*, left for *Focus*; swipe an inbox item right to make it a task, left to delete it. Small vibrations confirm actions. |
| **Search** | Ctrl+K (or Search in the sidebar / More): goals, tasks, notes and inbox, ignoring case and accents. |
| **Undo & keyboard** | Deleting a task, removing a log or an inbox item, and marking a task done show an **Undo** button (or press Ctrl+Z). On the desktop: Ctrl+N new task, Ctrl+L log work, Ctrl+I check in/out, Ctrl+1…9 screens, Enter saves a form, Esc closes it, F1 lists the shortcuts. |
| **Time blocks** | Today's plan is placed into today's sessions, so each task shows when to do it ("09:00–10:30"). |
| **Energy** | One tap at check-out (1–5). Statistics shows when you work best (morning / afternoon / evening, weekday). |
| **Exception days** | Sick, holiday or exam day: no sessions, not scored, streak kept, work moves to the next days. Limited per month (Settings, default 2). Today or later only. |
| **Schedule warning** | Banner and reminder when the locked schedule ends within 3 days, or has ended. |
| **Habits** | Daily or N×/week habits with streaks, last-7-days view and +10 credits when the weekly target is met. Check today or yesterday. |
| **Smart estimates** | When finished tasks consistently take more (or less) time than estimated, it proposes scaling the open estimates. |
| **At-risk helper** | For a goal that won't make it: the extra minutes per day needed, moving the deadline (every move is recorded) or dropping one of the biggest open tasks. |
| **Weekly review** | Sunday (or Monday/Tuesday for last week): the week's numbers, goals, habits and next-week checklist. Completing it earns +15 credits. |
| **Saving for a reward** | Star a reward to save for it; progress shows on the Dashboard. |
| **Inbox** | *Capture* (Dashboard and Today, or the ⚡ floating button on a phone) saves an idea in one line; later turn it into a task in the right goal, or delete it. |
| **Phone tabs** | Settings → *Bottom bar tabs*: pick the 4 screens you use most (each device keeps its own choice). |
| **Notes & links** | Each task can hold notes and links (opened in the browser). |
| **Notifications** | Reminders before sessions, at session end, in the evening for unfinished plan items, the day before deadlines, schedule ending, weekly review and habits. They also arrive when the app is closed (see below). |
| **Calendar export** | Settings → *Export .ics*: locked sessions (weekly, with alarms) and deadlines for Google Calendar, Outlook or the phone's calendar. |
| **Automatic backups** | A copy of the database is made every day; the last 14 are kept (`backups/` in the data folder). Backups leave out the cloud token: after restoring one, paste the token again. |
| **Languages** | English, French and Arabic (right-to-left). Settings → *Language*. Each device keeps its own choice; reminders use the device's language too. |

## Run it

```bash
./run.sh            # desktop app (creates .venv and installs Flet the first time)
./run.sh --demo     # try it with 3 weeks of sample data (separate database in data/demo/)
```

Or manually:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python src/main.py
# for the tests and the builds: .venv/bin/pip install -r requirements-dev.txt
```

Your data is stored in `data/momentum.db`. A backup is made automatically every day in `data/backups/` (the last 14 are kept); Settings → *Back up now* makes an extra one.

## Cloud sync (your own free database)

The app always works on its local database. Cloud sync keeps a copy in a database that belongs to you, so nothing is lost if the device is, and you can use the same data on another device.

1. Create a free account at [turso.tech](https://turso.tech) and create a database (the free plan is far more than enough).
2. Copy the database URL (`libsql://<database>-<account>.turso.io`) and create a token for it (*Create token* on the database page, or `turso db tokens create <database>`).
3. In Lifer, open **Settings → Cloud sync**, paste the URL and the token, and press **Connect**.

- Empty cloud → this device's data is uploaded. Cloud with data and an empty device → the data is downloaded. Both with data → you choose which copy to keep (a backup of this device is saved first).
- The token is stored on that device only and is never uploaded. A friend uses **their own** Turso database and token.
- Changes upload within about 15 s; changes made on another device arrive within a minute. Offline changes wait and upload later (the sidebar shows the state).
- Best used on one device at a time. If two devices edit the same thing at the same time, the last change wins.
- On a new device, the welcome screen has *I already use the cloud*, which leads straight to this setting.

## Notifications when the app is closed

- **Android:** the next 7 days of reminders are scheduled in the system each time the app opens or data changes. They fire even if Lifer is closed and survive a reboot. In Settings → Notifications, press *Allow notifications* (Android 13+ asks for permission) and *Exact timing* (on time to the minute instead of "around"). **Huawei / Honor:** Settings → Battery → App launch → Lifer → turn off *Manage automatically* and allow all three switches, or the system may silence it. Open the app at least once a week so the reminders keep being renewed.
- **Linux:** `install.sh` adds a small background helper (`Lifer --notifier`) that starts at login and sends desktop notifications from the same database. It also syncs with the cloud every 15 minutes while the app is closed. Settings → Notifications turns it on or off; `uninstall.sh` removes it.

## Build the apps

The first build downloads Flutter, the Android SDK and a JDK into `~/flutter`, `~/Android` and `~/java` (several GB, takes a while). Later builds are much faster.

**Android (tablet / phone):**

```bash
.venv/bin/flet build apk
# result: build/apk/ → copy the .apk to the tablet, open it and allow "install unknown apps"
```

Works on Huawei tablets without Google services. Each device keeps its own database, and you can connect it to a cloud database as described above.

**Linux desktop app (no sudo needed):**

```bash
./build_linux.sh            # → dist/linux/Lifer  (one executable, ~50 MB)
dist/linux/install.sh       # adds Lifer to the app menu (uninstall.sh removes it)
```

`dist/linux/Lifer` also runs directly (double-click or `./Lifer`). Its data is in `~/.local/share/Lifer/`.

**Windows 10 / 11:**

```bat
build_windows.bat           :: on a Windows PC with Python 3.10+ → dist\windows\Lifer.exe (one file)
```

`Lifer.exe` runs by double-click, no installation. Its data is in `%APPDATA%\Lifer`. Windows may show SmartScreen ("More info" → "Run anyway") the first time because the exe is not code-signed. From Linux, `packaging/windows/build_on_linux_with_wine.sh` makes the same exe with Windows Python running in a local copy of Wine, no root needed (that is how `dist/windows/Lifer.exe` was produced). Background reminders while the app is closed are Linux/Android only for now.

**Coming from Momentum:** `install.sh` replaces the old Momentum install (menu entry, `momentum` command, reminder helper). The first time Lifer starts, it moves `~/.local/share/Momentum/` to `~/.local/share/Lifer/`; if Momentum is still running at that moment, Lifer keeps using the old folder until the next start. On Android the app keeps its identity (`org` and `[project] name` in `pyproject.toml` are unchanged on purpose), so the Lifer APK installs over Momentum and keeps its data.
Alternatively, `flet build linux` makes a native Flutter build. It needs `sudo apt install -y clang libstdc++-12-dev` first.

In the packaged apps the database is stored in the app's own data folder, not in `data/` (Settings → Data shows the path).

To free the disk space after building, delete `~/flutter`, `~/Android` and `~/java`. They are downloaded again the next time you build. **Keep `~/.android/debug.keystore`:** the APK is signed with it, and Android installs an update over an existing app (keeping its data) only if the update has the same signature.

A ready-to-send Android folder is in `dist/`: `dist/Lifer-Android.zip` contains `Lifer.apk` and `HOW-TO-INSTALL.txt`.

## Tests

```bash
.venv/bin/python -m pytest -q
```

## Project layout

```
src/main.py                 entry point (--demo, --notifier)
src/momentum/db.py          SQLite schema + immutability triggers
src/momentum/tasks.py       task tree, automatic deadline layout, CRUD
src/momentum/planner.py     capacity, daily allocation, projection, suggested deadlines
src/momentum/tracking.py    schedules, check-in/out, logs, reports, rewards
src/momentum/stats.py       statistics + smart insights
src/momentum/sync.py        cloud sync with Turso (libSQL HTTP API)
src/momentum/coach.py       exception days, time blocks, focus timer, estimates, at-risk goals, weekly review
src/momentum/habits.py      habits and streaks
src/momentum/notes.py       inbox and task notes / links
src/momentum/reminders.py   reminders for Android, the desktop helper and the .ics export
src/momentum/desktop.py     Linux background helper (autostart)
src/momentum/backup.py      automatic daily backups
src/momentum/i18n.py        translations: _() lookup, localized dates and durations
src/momentum/lang_fr.py     French texts (keys are the English texts)
src/momentum/lang_ar.py     Arabic texts
src/momentum/ui/            shell, theme, components, charts, dialogs, views/*
tests/test_core.py          core logic tests
tests/test_features.py      tests for the planning helpers, habits, reminders, backups
tests/test_i18n.py          every text has a French and Arabic translation with the same {placeholders}
tests/test_sync.py          sync tests against tests/hrana_mock.py (a local stand-in for Turso)
```

## Translations

Texts in the code are written in English and wrapped: `_("Save")`, `_("{0} of {1} done", a, b)`. Texts defined at
import time use `N_()` and are translated where they are shown. Texts saved in the database (reward reasons) are
saved in English with `E_()` and translated when displayed, so devices in different languages can share one cloud
database. Dates go through `dt(day, "%a %b %d")` for localized names and word order.

To add or change a text, add its translation to `src/momentum/lang_fr.py` and `src/momentum/lang_ar.py`;
`pytest tests/test_i18n.py` lists every text that is missing a translation.
