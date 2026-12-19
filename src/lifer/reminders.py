"""Reminders: one list of upcoming notifications, used by
- Android: scheduled in the system (they fire even when the app is closed),
- the desktop helper (`Lifer --notifier`, started at login),
- the calendar export (.ics).
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import traceback
import zlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path
from typing import Optional

from . import i18n
from .db import Database, data_dir
from .i18n import N_, _, dt
from .planner import Capacity, fmt_min

DEFAULT_PREFS = {
    "notif_enabled": "1", "notif_sessions": "1", "notif_session_end": "1", "notif_evening": "1",
    "notif_deadlines": "1", "notif_schedule": "1", "notif_review": "1", "notif_habits": "1",
    "notif_invoices": "1", "notif_bills": "1", "notif_tasks": "1",
    "notif_lead": "10", "notif_evening_at": "21:00", "notif_morning_at": "09:00", "notif_habits_at": "20:00",
}
PREF_LABELS = [
    ("notif_sessions", N_("Before each work session")),
    ("notif_session_end", N_("When a session ends (check out & log)")),
    ("notif_evening", N_("Evening: tasks still planned for today")),
    ("notif_deadlines", N_("Deadlines due tomorrow")),
    ("notif_schedule", N_("Locked schedule about to end")),
    ("notif_review", N_("Weekly review on Sunday")),
    ("notif_habits", N_("Habits not done yet today")),
]
BUSINESS_LABELS = [("notif_invoices", N_("Invoices that become overdue")), ("notif_bills", N_("Supplier bills due tomorrow")),
                   ("notif_tasks", N_("Tasks of employees due today"))]


def pref(db: Database, key: str) -> str:
    v = db.scalar("SELECT value FROM settings WHERE key=?", (key,))
    return v if v is not None else DEFAULT_PREFS.get(key, "")


def on(db: Database, key: str) -> bool:
    return pref(db, "notif_enabled") == "1" and pref(db, key) == "1"


def _at(d: date, hhmm: str, fallback: str) -> datetime:
    try:
        h, m = (int(x) for x in (hhmm or fallback).split(":"))
    except ValueError:
        h, m = (int(x) for x in fallback.split(":"))
    return datetime.combine(d, dtime(h % 24, m % 60))


@dataclass
class Reminder:
    key: str
    when: datetime
    title: str
    body: str

    @property
    def id(self) -> int:
        return zlib.crc32(self.key.encode()) & 0x7FFFFFFF


def _business(db: Database, since: datetime, days: int) -> list[Reminder]:
    """A business: invoices on the day they become overdue, supplier bills the day before they are due, and the
    tasks of employees on their day."""
    from .business import core, docs, work
    if pref(db, "notif_enabled") != "1":
        return []
    cur, out, today = core.currency(db), [], date.today()
    names = {c["id"]: c["name"] for c in core.contacts(db, active=False)}

    def owed(r):
        return f"{names.get(r['contact_id'], r['number'])} ({cur.fmt(r['balance'])})"

    def job(t):
        return f"{t['title']} ({t['name']})" if t["name"] else t["title"]

    def say(key, title, rows, when, name=owed):
        if rows:
            text = ", ".join(name(r) for r in rows[:3])
            out.append(Reminder(key, when, title, text + (f" +{len(rows) - 3}" if len(rows) > 3 else "")))
    invoices = docs.open_docs(db, docs.INVOICE) if on(db, "notif_invoices") else []
    bills = docs.open_docs(db, docs.BILL) if on(db, "notif_bills") else []
    jobs = work.tasks(db) if on(db, "notif_tasks") else []
    for i in range(days + 1):
        d = today + timedelta(days=i)
        when = _at(d, pref(db, "notif_morning_at"), "09:00")
        say(f"bi:{d}", _("Invoices overdue since yesterday"), [r for r in invoices if r["due_date"] == str(d - timedelta(days=1))],
            when)
        say(f"bb:{d}", _("Supplier bills due tomorrow"), [r for r in bills if r["due_date"] == str(d + timedelta(days=1))], when)
        say(f"bt:{d}", _("Tasks of employees due today"), [t for t in jobs if t["due_date"] == str(d)], when, job)
    return [r for r in out if r.when > since]


def upcoming(db: Database, since: Optional[datetime] = None, days: int = 7) -> list[Reminder]:
    """Reminders due after `since` within the next `days` days, in the language in use."""
    if db.business:
        return _business(db, since or datetime.now(), days)
    from . import coach, habits, tracking
    from .planner import project
    from .tasks import Tree
    since = since or datetime.now()
    if pref(db, "notif_enabled") != "1":
        return []
    today = date.today()
    tree = Tree(db)
    cap = Capacity(db)
    proj = None
    out: list[Reminder] = []
    lead = int(pref(db, "notif_lead") or 10)
    blocks_today = coach.time_blocks(db, today, tree, cap, from_now=False) if on(db, "notif_sessions") else []

    def planned_titles(d: date) -> list[str]:
        nonlocal proj
        if proj is None:
            proj = project(db, tree, horizon=days + 2, store=False)  # read only: never freeze a plan
        alloc = proj.daily.get(d, {})
        return [tree.get(t).title for t, _m in sorted(alloc.items(), key=lambda x: -x[1]) if tree.get(t)][:2]

    status = coach.schedule_status(db)
    for i in range(days + 1):
        d = today + timedelta(days=i)
        exc = d in cap.exceptions
        slots = cap.slots(d)
        if not exc and on(db, "notif_sessions"):
            for s in slots:
                start = datetime.combine(d, dtime(s.start // 60, s.start % 60))
                if d == today:
                    first = next((b for b in blocks_today if s.start <= b.start < s.end), None)
                    body = (_("First: {0} ({1})", first.task.title, fmt_min(first.minutes)) if first
                            else _("Nothing left in today's plan — work ahead or log other work."))
                else:
                    names = planned_titles(d)
                    body = _("Planned: {0}", ", ".join(names)) if names else _("Open Lifer to see your plan.")
                title = _("Session starts in {0} min", lead) + (f" · {s.label}" if s.label else "")
                out.append(Reminder(f"s:{d}:{s.start}", start - timedelta(minutes=lead), title, body))
        if not exc and on(db, "notif_session_end"):
            for s in slots:
                end = datetime.combine(d, dtime(s.end // 60 % 24, s.end % 60))
                out.append(Reminder(f"e:{d}:{s.end}", end, _("Session over"),
                                    _("Check out and log what you worked on.")))
        if not exc and on(db, "notif_evening") and (slots or not cap.has_plan(d)):
            when = _at(d, pref(db, "notif_evening_at"), "21:00")
            if d == today:
                items = tracking.open_today(db, tree)
                if items:
                    names = ", ".join(f"{t.title} ({fmt_min(left)})" for t, left in items[:3])
                    out.append(Reminder(f"ev:{d}", when, _("Still planned for today"), names))
            elif planned_titles(d):
                out.append(Reminder(f"ev:{d}", when, _("End of the day"),
                                    _("Did you finish today's plan? Log your work in Lifer.")))
        if on(db, "notif_deadlines"):
            due = [t for t in tree.by_id.values()
                   if not t.done and t.due == d + timedelta(days=1) and t.depth <= 1]
            if due:
                names = ", ".join(t.title for t in due[:3]) + (f" +{len(due) - 3}" if len(due) > 3 else "")
                out.append(Reminder(f"dl:{d}", _at(d, pref(db, "notif_morning_at"), "09:00"),
                                    _("Due tomorrow"), names))
        if on(db, "notif_schedule"):
            if status["state"] in ("ending", "ok") and status["ends"] and 1 <= (status["ends"] - d).days <= 2:
                out.append(Reminder(f"sc:{d}", _at(d, "18:00", "18:00"),
                                    _("Your schedule ends {0}", dt(status["ends"], "%a %b %d")),
                                    _("Lock next week's sessions in Schedule so planning keeps working.")))
            elif status["state"] == "none" and i == 0:
                out.append(Reminder(f"sc:{d}", _at(d, pref(db, "notif_morning_at"), "09:00"),
                                    _("No locked schedule"), _("Lock your work sessions in Schedule.")))
        if on(db, "notif_review") and d.weekday() == 6 and \
                db.get_setting(f"review_{coach.week_start(d).isoformat()}") != "1":
            out.append(Reminder(f"rv:{d}", _at(d, "18:00", "18:00"), _("Your weekly review is ready"),
                                _("2 minutes to look back, plan next week and earn 15 credits.")))
        if on(db, "notif_habits") and d == today:
            left = habits.due_today(db)
            if left:
                out.append(Reminder(f"hb:{d}", _at(d, pref(db, "notif_habits_at"), "20:00"),
                                    _("Habits left today"), ", ".join(h["title"] for h in left[:4])))
    st = coach.timer_state(db)
    if st and coach.timer_is_pomodoro(db):  # focus timer in pomodoro mode: break / back-to-work alerts
        t = tree.get(st[0])
        name = t.title if t else ""
        cycle = coach.POMO_WORK + coach.POMO_BREAK
        for n in range(12):
            base = st[1] + timedelta(minutes=n * cycle)
            out.append(Reminder(f"pb:{st[1]:%H%M%S}:{n}", base + timedelta(minutes=coach.POMO_WORK),
                                _("Time for a {0}-minute break", coach.POMO_BREAK),
                                _("Round {0} done: {1}", n + 1, name)))
            out.append(Reminder(f"pw:{st[1]:%H%M%S}:{n}", base + timedelta(minutes=cycle),
                                _("Back to focus"), _("Round {0}: {1}", n + 2, name)))
    return sorted((r for r in out if r.when > since), key=lambda r: r.when)


def for_account(items: list[Reminder], book, acc) -> list[Reminder]:
    """Reminders of one account among several: keys that cannot collide, and its name in the title."""
    from .accounts import MAIN
    many = len(book.accounts) > 1
    return [Reminder(r.key if acc.id == MAIN else f"{acc.id}:{r.key}", r.when,
                     f"{book.title(acc)} · {r.title}" if many else r.title, r.body) for r in items]


def of_accounts(book, db: Database, days: int = 7) -> list[Reminder]:
    """The reminders of every account. `db`: the active account's open database."""
    out: list[Reminder] = []
    for acc in list(book.accounts):
        other = None
        try:
            other = None if acc.id == book.active_id else book.open(acc.id)
            out += for_account(upcoming(other or db, days=days), book, acc)
        except Exception:  # one broken account must not silence the others
            traceback.print_exc()
        finally:
            if other is not None:
                other.close()
    return sorted(out, key=lambda r: r.when)


# ---------------------------------------------------------------------------
# Android: schedule in the system
# ---------------------------------------------------------------------------
async def schedule_android(notifications, db: Database, days: int = 7, book=None) -> int:
    """Replace the pending notifications with the next `days` days of reminders, of every account in `book`
    (`db` is the open account)."""
    import flet_notifications as ftn
    exact = False
    try:
        exact = await notifications.can_schedule_exact_alarms()
    except Exception:
        pass
    mode = ftn.AndroidScheduleMode.EXACT_ALLOW_WHILE_IDLE if exact else ftn.AndroidScheduleMode.INEXACT_ALLOW_WHILE_IDLE
    await notifications.cancel_all_pending()
    items = (of_accounts(book, db, days) if book else upcoming(db, days=days))[:400]
    for r in items:
        await notifications.schedule(r.id, when=r.when, title=r.title, body=r.body, schedule_mode=mode)
    return len(items)


# ---------------------------------------------------------------------------
# desktop helper: `Lifer --notifier`
# ---------------------------------------------------------------------------
def _alive(pid_file: Path) -> bool:
    try:
        pid = int(pid_file.read_text().strip())
        os.kill(pid, 0)
        return pid != os.getpid()
    except (OSError, ValueError):
        return False


def notify_desktop(title: str, body: str, icon: Optional[str] = None) -> bool:
    cmd = ["notify-send", "-a", "Lifer"]
    if icon and Path(icon).exists():
        cmd += ["-i", icon]
    try:
        return subprocess.run(cmd + [title, body], timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run_notifier(icon: Optional[str] = None, once: bool = False) -> None:
    """Background loop sending desktop notifications (reads the same databases as the app)."""
    from .accounts import AccountBook
    folder = data_dir()
    pid_file = folder / "notifier.pid"
    if _alive(pid_file):
        print("Lifer notifier is already running.")
        return
    pid_file.write_text(str(os.getpid()))
    state_file = folder / "notifier_sent.json"
    try:
        sent: dict[str, str] = json.loads(state_file.read_text()) if state_file.exists() else {}
    except ValueError:
        sent = {}
    book = AccountBook(folder, write=False)
    open_dbs: dict[str, Database] = {}
    last_sync = 0.0
    try:
        while True:
            try:
                now = datetime.now()
                book.reload()  # accounts may have been added, renamed or removed in the app
                for gone in set(open_dbs) - {a.id for a in book.accounts}:
                    open_dbs.pop(gone).close()
                for acc in book.accounts:
                    try:
                        if acc.id not in open_dbs:
                            open_dbs[acc.id] = book.open(acc.id)
                        db = open_dbs[acc.id]
                        i18n.load(db)  # no UI here: use the account's language
                        for r in for_account(upcoming(db, since=now - timedelta(minutes=15), days=1), book, acc):
                            if r.when <= now and r.key not in sent:
                                notify_desktop(r.title, r.body, icon)
                                sent[r.key] = now.isoformat()
                    except Exception:
                        traceback.print_exc()
                cutoff = (now - timedelta(days=3)).isoformat()
                sent = {k: v for k, v in sent.items() if v >= cutoff}
                state_file.write_text(json.dumps(sent))
                # keep this PC up to date with the phone while the app is closed
                if time.monotonic() - last_sync > 900 and not _alive(folder / "app.pid"):
                    last_sync = time.monotonic()
                    from .sync import CloudSync
                    for db in open_dbs.values():
                        cs = CloudSync(db)
                        if cs.configured:
                            cs.sync_once()
            except Exception:
                traceback.print_exc()
            if once:
                break
            time.sleep(30)
    finally:
        for db in open_dbs.values():
            db.close()
        try:
            if pid_file.read_text().strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# calendar export (.ics)
# ---------------------------------------------------------------------------
def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    out, b = [], line.encode()
    while len(b) > 75:
        cut = 75
        while (b[cut] & 0xC0) == 0x80:  # don't split a UTF-8 character
            cut -= 1
        out.append(b[:cut].decode())
        b = b" " + b[cut:]
    out.append(b.decode())
    return out


def export_ics(db: Database) -> str:
    """Locked work sessions (weekly, with alarms) and upcoming deadlines."""
    from .tasks import Tree
    i18n.load(db)
    today = date.today()
    lead = int(pref(db, "notif_lead") or 10)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    cap = Capacity(db)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Lifer//Life planner//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:Lifer"]

    def ev(uid, start, end, summary, desc="", alarm=None, rrule=None, exdates=(), all_day=False):
        lines.append("BEGIN:VEVENT")
        lines.append(f"UID:{uid}@lifer")
        lines.append(f"DTSTAMP:{stamp}")
        if all_day:
            lines.extend([f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{end:%Y%m%d}"])
        else:
            lines.extend([f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{end:%Y%m%dT%H%M%S}"])
        if rrule:
            lines.append(f"RRULE:{rrule}")
        for x in exdates:
            lines.append(f"EXDATE:{x:%Y%m%dT%H%M%S}")
        lines.append(f"SUMMARY:{_esc(summary)}")
        if desc:
            lines.append(f"DESCRIPTION:{_esc(desc)}")
        if alarm:
            lines.extend(["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(summary)}", f"TRIGGER:{alarm}",
                          "END:VALARM"])
        lines.append("END:VEVENT")

    for p in db.q("SELECT * FROM schedule_plans WHERE end_date >= ? ORDER BY start_date", (today.isoformat(),)):
        p_start, p_end = date.fromisoformat(p["start_date"]), date.fromisoformat(p["end_date"])
        first_day = max(p_start, today)
        for s in db.q("SELECT * FROM schedule_slots WHERE plan_id=?", (p["id"],)):
            d = first_day + timedelta(days=(s["weekday"] - first_day.weekday()) % 7)
            if d > p_end:
                continue
            st = datetime.combine(d, dtime(s["start_min"] // 60, s["start_min"] % 60))
            en = datetime.combine(d, dtime(s["end_min"] // 60 % 24, s["end_min"] % 60))
            ex = [datetime.combine(x, st.time()) for x in cap.exceptions if d <= x <= p_end
                  and x.weekday() == s["weekday"]]
            ev(f"slot-{p['id']}-{s['id']}", st, en, _("Work session") + (f": {s['label']}" if s["label"] else ""),
               _("Locked in Lifer. Check in when you start."), f"-PT{lead}M",
               f"FREQ=WEEKLY;UNTIL={p_end:%Y%m%d}T235959", ex)
    for t in Tree(db).by_id.values():
        if t.done or not t.due or t.due < today or t.depth > 1:
            continue
        what = _("Goal deadline") if t.is_root else _("Deadline ({0})", t.root.title)
        ev(f"due-{t.id}", t.due, t.due + timedelta(days=1), f"{what}: {t.title}", alarm="-PT15H", all_day=True)
    lines.append("END:VCALENDAR")
    out = []
    for ln in lines:
        out += _fold(ln)
    return "\r\n".join(out) + "\r\n"
