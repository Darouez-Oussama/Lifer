"""Statistics and smart insights."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from .db import Database, d2s, s2d
from .planner import Capacity, Projection, fmt_min, project
from .tasks import Tree
from .tracking import streak
from .i18n import _, dt


def daily_series(db: Database, days: int = 14) -> list[dict]:
    end = date.today()
    start = end - timedelta(days=days - 1)
    worked = {r["day"]: r["m"] for r in db.q(
        "SELECT day, SUM(minutes) m FROM work_logs WHERE day>=? GROUP BY day", (d2s(start),))}
    planned = {r["day"]: r["m"] for r in db.q(
        "SELECT day, SUM(minutes) m FROM daily_plans WHERE day>=? GROUP BY day", (d2s(start),))}
    scores = {r["day"]: r["score"] for r in db.q(
        "SELECT day, score FROM daily_reports WHERE day>=?", (d2s(start),))}
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        k = d2s(d)
        s = scores.get(k)
        out.append({"day": d, "worked": worked.get(k, 0), "planned": planned.get(k, 0),
                    "score": None if s is None or s < 0 else s})
    return out


def minutes_by_goal(db: Database, since: date) -> list[dict]:
    tree = Tree(db, include_deleted=True)
    acc: dict[int, int] = {}
    for r in db.q("SELECT task_id, SUM(minutes) m FROM work_logs WHERE day>=? GROUP BY task_id", (d2s(since),)):
        t = tree.get(r["task_id"])
        root = t.root if t else None
        key = root.id if root else -1
        acc[key] = acc.get(key, 0) + r["m"]
    out = []
    for k, m in acc.items():
        root = tree.get(k)
        out.append({"id": k, "title": root.title if root else _("Unknown"), "color": root.color if root else 0,
                    "minutes": m, "archived": bool(root and root.deleted)})
    out.sort(key=lambda x: -x["minutes"])
    return out


def heatmap(db: Database, weeks: int = 18) -> tuple[date, dict[date, int]]:
    today = date.today()
    start = today - timedelta(days=today.weekday()) - timedelta(weeks=weeks - 1)
    vals = {s2d(r["day"]): r["m"] for r in db.q(
        "SELECT day, SUM(minutes) m FROM work_logs WHERE day>=? GROUP BY day", (d2s(start),))}
    return start, vals


def weekday_profile(db: Database, weeks: int = 8) -> list[float]:
    since = date.today() - timedelta(weeks=weeks)
    tot = [0] * 7
    for r in db.q("SELECT day, SUM(minutes) m FROM work_logs WHERE day>=? GROUP BY day", (d2s(since),)):
        tot[s2d(r["day"]).weekday()] += r["m"]
    return [t / weeks for t in tot]


def kpis(db: Database) -> dict:
    today = date.today()
    wk = today - timedelta(days=today.weekday())
    lwk = wk - timedelta(days=7)
    this_week = db.scalar("SELECT SUM(minutes) FROM work_logs WHERE day>=?", (d2s(wk),), 0)
    last_week_same = db.scalar("SELECT SUM(minutes) FROM work_logs WHERE day>=? AND day<?",
                               (d2s(lwk), d2s(lwk + timedelta(days=today.weekday() + 1))), 0)
    scores = [r["score"] for r in db.q(
        "SELECT score FROM daily_reports WHERE day>=? AND score>=0", (d2s(today - timedelta(days=7)),))]
    done30 = db.scalar("SELECT COUNT(*) FROM tasks WHERE status='done' AND deleted=0 AND completed_at>=?",
                       (d2s(today - timedelta(days=30)),), 0)
    acc_rows = db.q("""SELECT t.est_minutes e, COALESCE(SUM(l.minutes),0) w FROM tasks t
                       LEFT JOIN work_logs l ON l.task_id=t.id
                       WHERE t.status='done' AND t.deleted=0
                         AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_id=t.id AND c.deleted=0)
                       GROUP BY t.id HAVING w>0""")
    est = sum(r["e"] for r in acc_rows)
    act = sum(r["w"] for r in acc_rows)
    total = db.scalar("SELECT SUM(minutes) FROM work_logs", (), 0)
    return {
        "this_week": this_week, "last_week_same": last_week_same,
        "avg_score": round(sum(scores) / len(scores)) if scores else None,
        "streak": streak(db, today - timedelta(days=1)),
        "done30": done30, "estimate_ratio": (act / est) if est else None,
        "total": total,
    }


def insights(db: Database, tree: Optional[Tree] = None, proj: Optional[Projection] = None) -> list[tuple[str, str, str]]:
    """[(kind, icon, text)] kind: good | warn | bad | info"""
    tree = tree or Tree(db)
    proj = proj or project(db, tree)
    cap: Capacity = proj.capacity
    today = date.today()
    out: list[tuple[str, str, str]] = []

    if not cap.has_plan(today):
        out.append(("info", "LOCK_CLOCK_ROUNDED",
                    _('No locked work schedule for today — planning with a default of {0}/day. Lock your weekly sessions in Schedule.', fmt_min(cap.default))))
    for r in tree.roots:
        if r.done:
            continue
        st, slack = proj.health(r)
        if st == "overdue":
            out.append(("bad", "ERROR_ROUNDED", _('“{0}” passed its deadline ({1}). Finish it or extend the deadline.', r.title, dt(r.due, '%b %d'))))
        elif st == "at_risk":
            f = proj.finish_of(r)
            if f:
                out.append(("warn", "WARNING_AMBER_ROUNDED",
                            _('“{0}” is projected to end {1}, {2}d after its deadline. Add session time or move the deadline.', r.title, dt(f, '%b %d'), -slack)))
            else:
                out.append(("warn", "WARNING_AMBER_ROUNDED",
                            _('“{0}” cannot be finished with the current schedule.', r.title)))
        elif st == "on_track" and slack >= 3:
            out.append(("good", "ROCKET_LAUNCH_ROUNDED",
                        _('You are {0} days ahead on “{1}”. Finishing early pays reward credits.', slack, r.title)))

    # overload in the next 7 days
    need = sum(proj.load(today + timedelta(days=i)) for i in range(1, 8))
    have = sum(cap.cap(today + timedelta(days=i)) for i in range(1, 8))
    if have and need >= have * 0.98 and any(proj.health(r)[0] in ("at_risk", "overdue") for r in tree.roots):
        out.append(("warn", "SPEED_ROUNDED", _("Next 7 days are fully booked and some goals are still at risk.")))
    elif have and need < have * 0.5 and tree.roots:
        out.append(("info", "BEACH_ACCESS_ROUNDED",
                    _('Light week ahead: only {0} of {1} scheduled. Great moment to start a new grand task.', fmt_min(need), fmt_min(have))))

    # trend
    rows = db.q("SELECT score FROM daily_reports WHERE score>=0 ORDER BY day DESC LIMIT 3")
    if len(rows) == 3 and all(r["score"] < 60 for r in rows):
        out.append(("bad", "TRENDING_DOWN_ROUNDED", _("Three days below 60 in a row. Try fewer, shorter sessions "
                                                    "you can actually keep.")))
    st = streak(db, today - timedelta(days=1))
    if st >= 2:
        out.append(("good", "LOCAL_FIRE_DEPARTMENT_ROUNDED", _('{0}-day streak! Keep the chain going today.', st)))

    k = kpis(db)
    if k["estimate_ratio"] and k["estimate_ratio"] > 1.25:
        out.append(("info", "STRAIGHTEN_ROUNDED",
                    _('Tasks take {0:.1f}× your estimates. Pad new estimates accordingly.', k['estimate_ratio'])))
    elif k["estimate_ratio"] and k["estimate_ratio"] < 0.8:
        out.append(("good", "BOLT_ROUNDED", _("You finish tasks faster than estimated — rewards keep stacking.")))
    if not tree.roots:
        out.append(("info", "FLAG_ROUNDED", _("Create your first grand task to start planning.")))
    return out


def report_history(db: Database, limit: int = 30) -> list[dict]:
    out = []
    for r in db.q("SELECT day, score, planned, worked FROM daily_reports ORDER BY day DESC LIMIT ?", (limit,)):
        out.append({"day": s2d(r["day"]), "score": None if r["score"] < 0 else r["score"],
                    "planned": r["planned"], "worked": r["worked"]})
    return out
