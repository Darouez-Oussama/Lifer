# Lifer features

This guide explains what every part of Lifer does and the rules behind it. The numbers given here
(percentages, credits, limits) come from the code. The module that holds each rule is named in
brackets, so you can check it.

- [The idea in one minute](#the-idea-in-one-minute)
- [Planning](#planning): grand tasks, automatic deadlines, the locked schedule, the daily plan
- [Daily work](#daily-work): Today, check-in, focus timer, logging, inbox, search
- [Scoring and motivation](#scoring-and-motivation): the daily report, credits, levels, badges, habits, the weekly review
- [Views](#views): dashboard, calendar, statistics
- [Accounts](#accounts-accountspy): several personal and business accounts side by side
- [Business accounts](#business-accounts-business): sales, purchases, stock, accounting, staff, employee tasks and rewards
- [Your data](#your-data): cloud sync, backups, calendar export, notifications, languages
- [Troubleshooting](#troubleshooting)

![Grand tasks](img/grand-tasks.png)

## The idea in one minute

1. You split each big goal (a **grand task**) into smaller tasks with time estimates.
2. You lock your weekly **work sessions**. Once a session schedule starts, it cannot be changed, so it works as a commitment.
3. Every day Lifer turns your session time into a **plan of the day**. Each task gets the time it needs to meet
   its deadline.
4. You **check in** when you start, press **Done** on what you worked on, and **check out** when you stop.
5. The next day at noon your day is **scored**. Good days, streaks and finishing early earn **credits**, which you spend on
   rewards you chose yourself.

---

## Planning

### Grand tasks and sub tasks *(tasks.py)*
- A **grand task** (a goal) has a start date and a deadline. You split it into sub tasks, and sub tasks into
  further sub tasks, to any depth.
- Only the tasks at the bottom of the tree (the **leaves**) carry an effort estimate (60 minutes by default). A parent's
  effort is the sum of its parts.
- **Quick add:** type several sub tasks at once, one per line, with an optional duration: `Write intro 2h`,
  `Proofread 45m`, `Slides 1h30`. Bullets and numbering (`-`, `1.`, `[ ]`) are ignored.
- Reorder by dragging, use **Move to…** to put a task under another parent, and double-click a title to rename it.
- Each task can have a description, a colour (sub tasks take their parent's colour), a priority (Urgent / High / Medium /
  Low), and [notes and links](#notes-and-links).
- When a parent's parts are all done, the parent is marked done automatically. Adding a new part to a finished
  parent reopens it.

### Automatic deadlines: phases or parallel *(tasks.layout_dates)*
The dates of sub tasks are computed from their parent's window (start → deadline):

| Mode | How the window is shared | Order rule |
|---|---|---|
| **Phases one after another** (`seq`, default for grand tasks) | Each child gets a slice of the window proportional to its effort (at least 15 min of weight) | A phase can only be marked done when the phase before it is done |
| **Parallel** (`par`, default for sub tasks) | Every child gets the whole parent window | Any order |

You can still set a task's dates yourself (**manual dates**). Lifer then keeps them, clamped into the parent's window.

### Compute the deadline for me *(planner.suggest_due)*
When you create a grand task, Lifer can propose a deadline. It simulates your current workload and schedule with
the new goal added at the lowest priority, finds the day it would be finished, and adds a **15% buffer** (at least
one day).

### Locked work schedule *(tracking.py, db.py triggers)*
- You define work sessions (start and end time, optional label) per weekday, for **at least one week**. Two sessions
  may not overlap on the same weekday.
- A schedule that has not started yet can still be edited or deleted. **From its first day on it is locked.**
  This is enforced by SQLite triggers, so no bug in the screens can get around it.
- A new schedule can only start after the last one ends.
- A banner and a reminder warn you when the locked schedule ends within **3 days** or has ended.
- With no locked schedule, Lifer plans with a default of **4 h/day** (the `default_capacity` setting) and tells you so.

### The smart daily plan *(planner.allocate)*
Each day, the minutes of that day's sessions are shared among the open leaf tasks whose start date has come:

1. **Required pace first.** Tasks are taken in deadline order (then priority). Each gets
   `remaining minutes ÷ working days left`, rounded up to 5 min and at least **15 min**. Overdue tasks ask for
   everything they still need.
2. **Then work ahead.** Leftover minutes go to the most urgent tasks. In a first pass no task gets more than
   **60%** of the day, and in a second pass any task can take the rest. Working ahead is how you finish early and earn credits.

So a goal due in one week gets more of each day than a goal due in two weeks.

- **The plan is frozen once made** (at the first open of the day). Later days are only previews.
- A task that took longer than its estimate keeps a small chunk (30 min) in the plan until you mark it done.
- **Re-plan** (the ↻ button on Today) rebuilds today's plan from the session time that is still ahead.
- The same allocator, run day after day, gives the **projection**: when each task will be finished. That shows
  as *on track*, *at risk* or *overdue*, as the projected finish dates and as the calendar load.

### Time blocks *(coach.time_blocks)*
Today's plan is laid into today's sessions in your chosen order, so each task shows when to do it (`09:00–10:30`).
Drag the plan cards to change the order, and the blocks follow.

### Exception days *(coach.py)*
Sick, holiday, exam or another day off: that day has **no sessions, is not scored, does not break your streak**,
and its work moves to the next days.
- Only for **today or later**, and not for a day that is already scored.
- Limited per month: **2** by default (Settings → *Exception days / month*).
- Take one from Today (the calendar icon at the top) or from a day in the Calendar.

### Goal at risk *(coach.risk_info)*
For a goal that is projected to miss its deadline, Lifer shows:
- how many **extra minutes per working day** would save it,
- a **new deadline** to move to (every move is recorded together with your reason),
- the biggest open tasks you could **drop**.

### Smart estimates *(coach.estimate_suggestion)*
After at least **5** finished tasks that have logged work, Lifer compares real time with estimated time. If you are off
by more than 15% (you take more than 1.15× or less than 0.85× your estimates), it proposes scaling the estimates of the
open tasks. If you dismiss it, it stays quiet for 3 weeks unless the ratio changes.

---

## Daily work

![Today](img/today.png)

### Today
- A live clock and your next session.
- **Check in / Check out** record when you really start and stop working. After a check-out you can rate your
  **energy** from 1 to 5 with one tap.
- **The plan of the day**: each card shows the time block, the planned and worked minutes and the deadline.
- **Done**: enter how long you worked, and tick *finished* if the whole task is done.
- **Log other work**: log time on a task that is not in today's plan.
- On a phone: swipe a card right for **Done**, or left to start the **focus timer**.

### Focus timer and Pomodoro *(coach.py)*
- ▶ on a task starts a timer (and checks you in). The timer survives closing the app. When you stop it, the real
  minutes are pre-filled in the log.
- An optional **Pomodoro** rhythm (Settings): 25 min of focus and 5 min of break, with a ring and a reminder at each
  switch. Breaks are not logged.

### Logging work and the noon rule *(tracking.log_work)*
- Work is logged per task and day.
- **Until 12:00 you can still log yesterday's work** (*Log work → Yesterday*). After that, the logs of past days are locked
  by a trigger, and yesterday is scored.

### Inbox (quick capture) *(notes.py)*
- **Capture** (on Dashboard and Today, or the ⚡ floating button on a phone) saves an idea in one line.
- Later, turn it into a task (drag it onto a goal, or swipe right on a phone) or delete it (swipe left).

### Notes and links
Each task can hold notes and links. Links open in the browser.

### Search *(search.py)*
**Ctrl+K** (or Search in the sidebar / More) searches goals, tasks, notes and the inbox. Every word must
match. Case and accents are ignored ("etude" finds "Étude").

### Undo and keyboard shortcuts
Deleting a task, a work log or an inbox item, and marking a task done, show an **Undo** button (or press Ctrl+Z).

| Key | Action |
|---|---|
| Ctrl+N | New task (a sub task of the open grand task) |
| Ctrl+L | Log work |
| Ctrl+I | Check in / check out |
| Ctrl+Z | Undo the last delete or finish |
| Ctrl+K | Search |
| Ctrl+1 … 9 | Go to a screen (in menu order) |
| Enter / Esc | Save / close the open form |
| Double-click | Rename a task in place |
| F1 | Show this list |

### Phone layout
On a narrow screen the sidebar becomes a bottom bar. Settings → *Bottom bar tabs* chooses the 4 screens you use
most (each device keeps its own choice). Small vibrations confirm actions.

---

## Scoring and motivation

![Morning recap](img/morning-recap.png)

### The daily report *(tracking.build_report)*
Each day gets a score from 0 to 100, made of three parts:

| Part | Weight | What it measures |
|---|---|---|
| **Plan completion** | 60% | Planned minutes you covered. A task finished that day counts as its full share. Work on tasks outside the plan counts at **half** value. |
| **Attendance** | 25% | Minutes checked in during your locked sessions ÷ scheduled minutes |
| **Punctuality** | 15% | Share of sessions you started within **10 min** of their start |

- A part that does not apply (for example no sessions that day) is left out, and the other parts are weighted
  again among themselves.
- On a day with nothing planned the score is capped at **80**: being there is good, but it is not a perfect day.
- Each task in the report is marked **done** (≥ 90% of its planned time, or finished), **partial**, **missed**, or
  **bonus** (worked but not planned).
- Exception days are not scored.
- **When it is frozen:** a day is finalized the next day at **12:00**, once its logs are locked. Days missed while
  the app was closed are finalized at the next start (up to 60 days back). With cloud sync, finalizing waits for the
  first sync, so work done on another device counts.

### Morning recap
On the first open of a new day you see yesterday's score, credits, streak and level, then today's plan. Before noon
it offers to log forgotten work.

### Credits and rewards *(tracking.py)*
Credits are a currency: **1 credit ≈ 1 minute of fun**. You earn them like this:

| Event | Credits |
|---|---|
| Grand task finished *n* days early | 30 + 30 per day early, max 480 (on time: 30) |
| Sub task finished *n* days before its deadline | 10 per day + estimate ÷ 12, max 120 (on time: 5) |
| Task finished faster than estimated (at least **40%** of the estimate really logged, and under 85% of it) | saved minutes ÷ 4, max 60 |
| Day score ≥ 90 / ≥ 75 (on a day with a plan) | 30 / 15 |
| Extra effort: ≥ 20 min beyond the plan with ≥ 90% completion | half the extra minutes, max 60 |
| Streak of 3 / 7 / 14 / 30 days | 30 / 90 / 180 / 400 |
| Habit reaches its weekly target | 10 |
| Weekly review completed | 15 |

Each reward is given only once (every entry has a unique key), so re-doing something never pays twice.

**Spend** credits on rewards from your catalogue (gaming, a movie, a lazy morning, a day off…), and add your own.
**Star** a reward to save for it: the Dashboard shows your progress.

### Streak
A streak counts the consecutive finalized days that scored **75 or more**. Exception days are skipped and do not
break it.

### Levels and badges *(achievements.py)*
- Your **level** grows with the total credits you have ever earned (spending never lowers it). Level 2 needs 60
  credits, and each next level needs a bit more (`60 × (level−1)²`).
- There are **12 badges**: first grand task · first grand task finished · grand task finished before its deadline ·
  3, 7 and 30-day streaks · 10 and 100 hours logged · a perfect day (95+) · 4 weekly reviews in a row · a habit's
  weekly target · first reward redeemed. Badges are never taken away, and each unlock gets a small celebration.

### Habits *(habits.py)*
- Daily habits, or *N times a week*. You can check today or yesterday.
- Streaks count days for daily habits and weeks for weekly ones. There is a last-7-days view.
- Reaching the weekly target earns **+10 credits** (unchecking below the target takes them back).

### Weekly review *(coach.py)*
On **Sunday** you review the current week; on **Monday or Tuesday**, the previous one if you skipped it. It only
appears for a week in which you logged work. It shows the week's scores, time per goal, tasks finished,
credits earned and spent, habits, and whether next week's schedule is locked. Completing it earns **+15 credits**.

---

## Views

![Dashboard](img/dashboard.png)

### Dashboard
Today's numbers (worked, this week, streak, credits), today's focus, your grand tasks with health and progress, smart
insights, habits, upcoming deadlines and the last 7 days.

### Smart insights *(stats.insights)*
Short messages computed from the projection and your history, for example:
- "You are 6 days ahead on *Thesis*" (on track with ≥ 3 days of slack)
- "*Website* is projected to end Jan 12, 3 d after its deadline" / "…passed its deadline"
- "Next 7 days are fully booked and some goals are still at risk", or "Light week ahead"
- "Three days below 60 in a row"
- "Tasks take 1.4× your estimates" (above 1.25×), or "You finish tasks faster than estimated" (below 0.8×)
- a reminder when no schedule is locked for today

### Calendar

![Calendar](img/calendar.png)

- A **month view** with goal bars, deadlines, worked hours, projected load and daily scores. Pick a day to see its plan,
  start a new goal there, or take it as an exception day.
- A **timeline (Gantt)** with projected finish dates. Drag the end of a goal's bar to move its deadline (the move
  and your reason are recorded).

### Statistics

![Statistics](img/statistics.png)

Planned vs. worked, daily scores, time per grand task, energy by time of day and weekday, average work by weekday, a
consistency heat map, estimate accuracy, and goal health. Choose 7, 14 or 30 days.

### Reports
The frozen report of each past day, with every task's status, the sessions against the schedule, and the credits earned.

---

## Accounts *(accounts.py)*

One Lifer can hold as many accounts as you like. Open the switcher from the account name in the menu (**More** on a
phone), or manage accounts in **Settings → Accounts**.

- A **personal** account is the life planner described above. A **business** account is the business manager.
- Each account has its own data, settings, backups, cloud database and reminders. Nothing is shared between accounts.
- Data from before accounts existed becomes the first account. Its file does not move.
- A new account starts with the theme and language in use. Lifer reopens the account you used last.
- With several accounts, reminders of all of them keep coming, with the account's name in the title.
- **Removing** an account asks for its name and moves its files to the `deleted` folder in the data folder. Its cloud
  database is not touched. The last account, and the account that is open, cannot be removed.
- A cloud database serves one account: connecting one that belongs to another account on this device, or to the
  other kind of account, is refused before anything is written to it.

---

## Business accounts *(business/)*

A business account is a small ERP for one owner: sales, purchases, stock, accounting and staff, in one currency.
Amounts are whole numbers of the currency's smallest unit, so nothing is ever off by a rounding error. Try it with
`./run.sh --demo`, which includes a sample business. **[BUSINESS.md](BUSINESS.md) is the complete guide** (how to use
every screen, the rules, the journal, and how the code works); the summary below lists the rules.

### Setup, contacts and products *(core.py)*
- The first opening asks for the name, currency, usual tax, and whether you use a bank account. The currency can't change
  once an amount is recorded. Company details, logo, taxes, payment terms and number prefixes are in Settings.
- **Taxes** are a percentage, a fixed amount per unit, or a fixed amount **per document** (a stamp duty, charged once on a
  document that has it on any line). Percentages and per-unit taxes can be included in the price, and percentages can be
  charged on the taxes before them. A per-document tax is never included and never taxed, and credit notes and refunds start
  without it.
- **Working week:** the days people work, chosen at setup and in Staff → Pay rules (Monday to Friday by default; Sunday to
  Thursday, Monday to Saturday, or any days).
- **Contacts** are customers, suppliers or both. A contact's page shows what is owed both ways, their documents and payments.
- **Products** can have their stock tracked; **services** cannot. Anything already used is archived instead of deleted.

### Sales and purchases *(docs.py)*

| Document | Becomes | Effect when issued |
|---|---|---|
| Quote | Invoice | none |
| Invoice | Credit note | income, tax, stock out |
| Credit note | – | takes back (part of) an invoice; stock in, unless only the price changes |
| Purchase order | Supplier bill | none |
| Supplier bill | Supplier refund | expense or stock in, tax |
| Supplier refund | – | takes back (part of) a bill; stock out, unless only the price changes |

- A document is a **draft** until you **issue** it. Issuing gives the number (`INV-2026-0001`: one series per kind and year of
  the document's date) and locks it. Quotes and orders can be reopened as long as nothing was made from them.
- **Invoice and credit note numbers follow their dates:** one dated before the last issued one of its series and year is
  refused. Invoices and bills entered as balances from before Lifer are numbered apart (`INV-OB-2025-0001`) and exempt.
- On a credit note or supplier refund, each line of a stocked product has a switch: **the goods come back / go back**
  (on by default) or **only the price changes** (a discount after the sale, a correction). Price only, the stock, its value and
  the cost of goods sold don't move; a lower supplier price goes to *Stock differences*.
- A quote can't be invoiced, nor an invoice credited, for more than its quantities. Partial invoices are fine.
- **Stock moves when the invoice or bill is issued.** There are no separate delivery notes.
- **Payments** can be partial, cover several documents (oldest first), or exceed what is owed: the rest is kept as an
  **advance** to use later. Credit notes can be used on another invoice or paid back.
- What will never be paid can be given up (it becomes a loss). A wrong payment or expense is **cancelled by an opposite
  record**; nothing in the books is ever edited or erased.
- **Expenses** are for what is paid on the spot. Use a bill for goods that go into your stock or when you pay later.
- Every document exports as a **PDF**, in the language of the app (Arabic is laid out right to left).

### Stock
- Goods leave at their **average cost**, frozen at that moment. Beyond what is in stock, the product's usual buying price is used.
- Count the shelf, record a loss, take goods for yourself, or enter what you had at the start. At or below the alert level a product
  shows on the dashboard, and **Order what is low** prepares a purchase order.

### Cash and accounting *(ledger.py)*
- **Cash and bank:** balances, transfers, owner's money in and out, loans, tax paid. Tick a bank account's movements against the
  statement to find what is missing.
- **Reports:** profit and loss, balance sheet, who owes what by age (not due, 1–30, 31–60, 61–90, over 90 days), tax on
  sales and purchases per tax by invoice date (per-document taxes on their own rows), and the journal. All export to CSV.
- **Entries by hand** need equal debits and credits. They can't touch the customers, suppliers and stock accounts, which only
  documents, payments and counts change.
- **Closing a period** refuses anything dated in it. Drafts must be issued or deleted first. You can reopen it later.
- **Before Lifer:** enter opening money, stock and unpaid invoices. They go to "Opening balances", not to this year's result.

### Staff *(hr.py)*
- Employees with a monthly gross salary and yearly paid leave. Leave is counted on the working days of the business, in half
  days if needed.
- **Payroll:** prepare the month, check the payslips, issue, then record what you paid. Salary is reduced for unpaid leave and for a
  month that someone joined or left, by working days.
- Deductions and employer contributions are percentages of the gross pay or fixed amounts that **you** define. Lifer knows no
  country's payroll, tax or invoicing law: check the rules with an accountant.

### Tasks, points and rewards for employees *(work.py)*
- **Tasks** go to one employee (or nobody yet), with a priority, points and an optional due date. The dashboard lists late ones and
  a reminder names those due today.
- A finished task gives **all its points on time and half of them (rounded up) when late**. You can correct the date it was done.
  Reopening takes the points back. Points can also be given or taken by hand.
- **Rewards** (Staff → Rewards) cost points and give leave days, a salary bonus or anything else you name. An employee needs enough
  points. Editing a reward never changes the ones already given.
- Leave won is added to the paid leave of the year of the reward. A bonus goes into the next payroll prepared for that month or
  later (or with **Calculate again** on a draft). If that payroll is deleted or cancelled, the bonus waits for the next one.
- Cancelling a reward returns the points, unless its bonus is already in a payroll.

### Two devices
- Each extra synced device numbers in its own series (`INV-B-2026-0001`), so two devices never give the same number offline.
- After a sync Lifer checks the books and shows **To check in your books** on the dashboard when, for example, the same invoice was
  paid twice on two devices, a record arrived in a closed period, or synced invoice numbers are out of date order. It warns and
  changes nothing.

### Not included
Employee logins, several currencies in one business, recurring invoices, electronic invoicing, bank connections, depreciation, a
till with a barcode reader.

---

## Your data

### Where it is stored *(db.data_dir)*

| How you run Lifer | Data folder |
|---|---|
| From source (`./run.sh`) | `data/` in the project (`data/demo/` with `--demo`) |
| Linux app | `~/.local/share/Lifer/` |
| Windows app | `%APPDATA%\Lifer` |
| Android | the app's private storage (removed when you uninstall) |

The database is the single file `lifer.db`. Settings → *Data* shows the exact path. The `LIFER_DATA`
environment variable points Lifer at another folder.

### Automatic backups *(backup.py)*
A copy of the database is made every day and the last **14** are kept (`backups/` in the data folder).
Settings → *Back up now* makes an extra one. **Backups leave out the cloud token**: after restoring one, paste the
token again.

### Cloud sync (your own free database) *(sync.py)*
Lifer always works on its local database, offline included. Cloud sync keeps a copy in a database **that belongs to
you**, so nothing is lost with the device, and several devices can share the same data.

**Set it up**
1. Create a free account at [turso.tech](https://turso.tech) and create a database.
2. Copy its URL (`libsql://<database>-<account>.turso.io`) and create a token for it (*Create token* on the
   database page, or `turso db tokens create <database>`).
3. In Lifer: **Settings → Cloud sync**, paste the URL and the token, and press **Connect**.

**The first connection**
- Empty cloud → this device's data is uploaded.
- Cloud with data and an empty device → the cloud data is downloaded.
- Both have data → you choose which copy to keep. A backup of this device is made first.
- On a new device, the welcome screen's *I already use the cloud* leads straight here.

**After that**
- Changes upload within about **15 s**, and changes from other devices arrive within about **a minute**. Offline changes
  wait and upload later. The sidebar shows the sync state.
- **Conflicts:** if two devices change the same thing, the change that reaches the cloud last wins. Sync is made for
  using one device at a time.
- **Private to each device:** the token (never uploaded), notification settings, the language, the theme and the bottom-bar tabs.
- A friend uses **their own** Turso database and token.

### Calendar export
Settings → *Export .ics* exports the locked sessions (repeating weekly, with alarms) and the deadlines for Google Calendar,
Outlook or the phone's calendar.

### Notifications *(reminders.py)*
You can turn each kind on or off in Settings → Notifications:
- before each work session (10 min by default), and when a session ends (check out and log)
- in the evening (21:00), for tasks still planned for today
- deadlines due tomorrow (in the morning, 09:00)
- the locked schedule about to end, or no schedule locked
- the weekly review on Sunday
- habits not done yet today (20:00)
- Pomodoro break / back-to-focus alerts

In a business account: invoices on the day they become overdue, and supplier bills the day before they are due (09:00).

**When the app is closed:**
- **Android:** the next 7 days of reminders are scheduled in the system each time the app opens or your data changes.
  They survive a reboot. Press *Allow notifications* (Android 13+ asks) and *Exact timing* in Settings. Open the app
  at least once a week so the reminders keep being renewed.
- **Linux:** `install.sh` adds a small background helper (`Lifer --notifier`) that starts at login and sends
  desktop notifications from the same database. While the app is closed it also syncs with the cloud every 15
  minutes.
- **Windows:** reminders show only while the app is open.

### Languages *(i18n.py)*
English, French and Arabic (right to left). Settings → *Language*. Each device keeps its own choice, and reminders
use the device's language too.

---

## Troubleshooting

**Huawei / Honor: reminders don't arrive while the app is closed.**
Settings → Battery → App launch → Lifer → turn off *Manage automatically*, then allow Auto-launch, Secondary launch and
Run in background.

**Windows: "Windows protected your PC".**
The exe is not code-signed. Click *More info* → *Run anyway* (only the first time).

**"Work schedules are locked and cannot be modified."**
This is on purpose: a schedule cannot change from its first day on. Create the next schedule to start after the
current one ends, or take an [exception day](#exception-days-coachpy) for a single day.

**"Past days are locked."**
Yesterday's work can be logged until 12:00 today. Older logs cannot be changed.

**I restored a backup and sync stopped.**
Backups leave out the cloud token. Paste the token again in Settings → Cloud sync.

**The plan of the day looks wrong after I changed my tasks.**
The plan is frozen when the day starts. Press ↻ (Re-plan) on Today to rebuild it from the time that is left.
