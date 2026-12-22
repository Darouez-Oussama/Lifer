"""Tasks for employees, the points they earn, and the rewards bought with them.

A finished task gives its points to the person it is assigned to: all of them on time, half when late. A reward costs
points and gives leave days, a salary bonus or anything else. The balance is always added up, never stored."""
from __future__ import annotations

from datetime import date
from typing import Optional

from ..db import Database, d2s
from ..i18n import N_, _
from . import core

STATES = {"todo": N_("To do"), "doing": N_("In progress"), "done": N_("Done")}
REWARD_KINDS = {"leave": N_("Days of leave"), "bonus": N_("Salary bonus"), "other": N_("Something else")}
TASK_FIELDS = ("title", "description", "employee_id", "due_date", "priority", "status", "points", "done_at")
MAX_POINTS = 100_000


# ---------------------------------------------------------------- tasks
def tasks(db: Database, done: Optional[bool] = False, employee_id: Optional[int] = None) -> list:
    """Open tasks by date then priority; finished ones latest first. employee_id 0 = not assigned."""
    where, args = ["1=1"], []
    if done is not None:
        where.append("t.status='done'" if done else "t.status<>'done'")
    if employee_id is not None:
        where.append("coalesce(t.employee_id,0)=?")
        args.append(employee_id)
    order = "t.done_at DESC, t.id DESC" if done else "t.due_date IS NULL, t.due_date, t.priority, t.id"
    return db.q("SELECT t.*, coalesce(e.name,'') name FROM biz_tasks t LEFT JOIN biz_employees e ON e.id=t.employee_id "
                f"WHERE {' AND '.join(where)} ORDER BY {order}", tuple(args))


def task(db: Database, task_id: int):
    return db.one("SELECT * FROM biz_tasks WHERE id=?", (task_id,))


def late(db: Database) -> list:
    today = d2s(date.today())
    return [t for t in tasks(db) if t["due_date"] and t["due_date"] < today]


def _earned(d: dict) -> int:
    if d["status"] != "done" or not d["employee_id"]:
        return 0
    return d["points"] if not d["due_date"] or d["done_at"] <= d["due_date"] else (d["points"] + 1) // 2


def save_task(db: Database, data: dict, task_id: Optional[int] = None) -> int:
    old = task(db, task_id) if task_id else None
    d = dict(old) if old else {"description": "", "employee_id": None, "due_date": None, "priority": 2, "status": "todo",
                               "points": 0, "done_at": None}
    d.update({k: data[k] for k in TASK_FIELDS if k in data})
    d["title"] = " ".join((d.get("title") or "").split())
    d["description"] = (d["description"] or "").strip()
    if not d["title"]:
        raise ValueError(_("Give it a name."))
    if d["status"] not in STATES or not 0 <= d["points"] <= MAX_POINTS:
        raise ValueError(_("Not a valid number"))
    today = d2s(date.today())
    d["done_at"] = (d["done_at"] or today) if d["status"] == "done" else None
    if d["done_at"] and d["done_at"] > today:
        raise ValueError(_("This date is in the future."))
    d["earned"] = _earned(d)
    return core._save(db, "biz_tasks", {k: d[k] for k in (*TASK_FIELDS, "earned")}, task_id)


def finish(db: Database, task_id: int) -> int:
    """Mark a task as done. Returns the points its employee earned."""
    save_task(db, {"status": "done"}, task_id)
    return task(db, task_id)["earned"]


def reopen(db: Database, task_id: int) -> None:
    """Back to the list. The points it gave are taken back, so a balance can fall below zero."""
    save_task(db, {"status": "todo"}, task_id)


def delete_task(db: Database, task_id: int) -> None:
    t = task(db, task_id)
    if t is not None and t["earned"]:
        raise ValueError(_("This task gave points. Reopen it first if you want to delete it."))
    db.x("DELETE FROM biz_tasks WHERE id=?", (task_id,))


# ---------------------------------------------------------------- points
def balance(db: Database, employee_id: int) -> int:
    return db.scalar(
        "SELECT (SELECT coalesce(sum(earned),0) FROM biz_tasks WHERE employee_id=:e) + "
        "(SELECT coalesce(sum(points),0) FROM biz_points WHERE employee_id=:e) - "
        "(SELECT coalesce(sum(cost),0) FROM biz_reward_claims WHERE employee_id=:e AND status='given')", {"e": employee_id})


def add_points(db: Database, employee_id: int, points: int, reason: str = "", day: Optional[date] = None) -> int:
    """Points given (or taken away, when negative) by hand."""
    if not points or abs(points) > MAX_POINTS:
        raise ValueError(_("Not a valid number"))
    return core._save(db, "biz_points", {"employee_id": employee_id, "date": d2s(day or date.today()), "points": points,
                                         "reason": (reason or "").strip()}, None)


def board(db: Database, people: list) -> list[dict]:
    """The team, best of this month first: points earned this month, balance, finished and open tasks."""
    start = d2s(date.today().replace(day=1))
    out = []
    for e in people:
        month = db.scalar("SELECT (SELECT coalesce(sum(earned),0) FROM biz_tasks WHERE employee_id=:e AND done_at>=:d) + "
                          "(SELECT coalesce(sum(points),0) FROM biz_points WHERE employee_id=:e AND date>=:d)",
                          {"e": e["id"], "d": start})
        done = db.scalar("SELECT count(*) FROM biz_tasks WHERE employee_id=? AND status='done' AND done_at>=?", (e["id"], start))
        out.append({"id": e["id"], "name": e["name"], "month": month, "done": done, "balance": balance(db, e["id"])})
    return sorted(out, key=lambda r: (-r["month"], -r["balance"]))


def history(db: Database, employee_id: int, limit: int = 30) -> list:
    """Where the points of an employee come from and went: date, what ('task', 'points', 'reward'), text, points."""
    return db.q("SELECT * FROM (SELECT done_at date, 'task' what, title text, earned points, id FROM biz_tasks "
                "WHERE employee_id=:e AND status='done' UNION ALL "
                "SELECT date, 'points', reason, points, id FROM biz_points WHERE employee_id=:e UNION ALL "
                "SELECT date, 'reward', name, -cost, id FROM biz_reward_claims WHERE employee_id=:e AND status='given') "
                "ORDER BY date DESC, id DESC LIMIT :n", {"e": employee_id, "n": limit})


# ---------------------------------------------------------------- rewards
def rewards(db: Database) -> list:
    return db.q("SELECT * FROM biz_rewards WHERE active=1 ORDER BY cost, id")


def reward(db: Database, reward_id: int):
    return db.one("SELECT * FROM biz_rewards WHERE id=?", (reward_id,))


def save_reward(db: Database, name: str, kind: str, cost: Optional[int], value: Optional[int] = 0,
                reward_id: Optional[int] = None) -> int:
    """value: half days for leave, money for a bonus, nothing for the rest."""
    name = " ".join((name or "").split())
    if not name:
        raise ValueError(_("Give it a name."))
    if kind not in REWARD_KINDS or cost is None or not 0 < cost <= MAX_POINTS or value is None or (kind != "other" and value <= 0):
        raise ValueError(_("Not a valid number"))
    return core._save(db, "biz_rewards", {"name": name, "kind": kind, "cost": cost, "value": 0 if kind == "other" else value},
                      reward_id)


def set_reward_active(db: Database, reward_id: int, on: bool) -> None:
    db.x("UPDATE biz_rewards SET active=? WHERE id=?", (int(on), reward_id))


def claims(db: Database, employee_id: Optional[int] = None) -> list:
    return db.q("SELECT c.*, e.name employee, r.month FROM biz_reward_claims c JOIN biz_employees e ON e.id=c.employee_id "
                "LEFT JOIN biz_payroll_runs r ON r.id=c.run_id" + (" WHERE c.employee_id=?" if employee_id else "") +
                " ORDER BY c.date DESC, c.id DESC", (employee_id,) if employee_id else ())


def give(db: Database, employee_id: int, reward_id: int, day: Optional[date] = None) -> int:
    """Pay a reward with points. What it costs and gives is copied, so editing the reward later changes nothing."""
    r = reward(db, reward_id)
    if r is None or not r["active"]:
        raise ValueError(_("This reward no longer exists."))
    left = balance(db, employee_id)
    if left < r["cost"]:
        raise ValueError(_("Not enough points: {0} needed, {1} available.", r["cost"], left))
    return core._save(db, "biz_reward_claims", {
        "employee_id": employee_id, "reward_id": reward_id, "date": d2s(day or date.today()), "name": r["name"],
        "kind": r["kind"], "value": r["value"], "cost": r["cost"]}, None)


def cancel(db: Database, claim_id: int) -> None:
    """Take a reward back: the points return, the leave or bonus disappears."""
    c = db.one("SELECT * FROM biz_reward_claims WHERE id=?", (claim_id,))
    if c is None or c["status"] != "given":
        raise ValueError(_("This was already cancelled."))
    if c["run_id"]:
        raise ValueError(_("This bonus is already in a payroll. Delete or cancel that payroll first."))
    db.x("UPDATE biz_reward_claims SET status='cancelled' WHERE id=?", (claim_id,))


# ---------------------------------------------------------------- what hr.py asks
def extra_leave(db: Database, employee_id: int, year: int) -> int:
    """Half days of leave won with points in a year."""
    return db.scalar("SELECT coalesce(sum(value),0) FROM biz_reward_claims WHERE employee_id=? AND kind='leave' AND "
                     "status='given' AND substr(date,1,4)=?", (employee_id, f"{year:04d}"))


def take_bonuses(c, run_id: int, last: date, people: list[int]) -> dict[int, int]:
    """Put the bonuses waiting for a payroll in this one (inside its transaction): employee id -> amount."""
    out: dict[int, int] = {}
    for r in c.execute("SELECT id, employee_id, value FROM biz_reward_claims WHERE kind='bonus' AND status='given' AND "
                       "run_id IS NULL AND date<=?", (d2s(last),)).fetchall():
        if r["employee_id"] in people:
            c.execute("UPDATE biz_reward_claims SET run_id=? WHERE id=?", (run_id, r["id"]))
            out[r["employee_id"]] = out.get(r["employee_id"], 0) + r["value"]
    return out


def release_bonuses(c, run_id: int) -> None:
    """A payroll was deleted or cancelled: its bonuses wait for the next one."""
    c.execute("UPDATE biz_reward_claims SET run_id=NULL WHERE run_id=?", (run_id,))


def forget(c, employee_id: int) -> None:
    """The employee is being removed."""
    c.execute("UPDATE biz_tasks SET employee_id=NULL, earned=0 WHERE employee_id=?", (employee_id,))
    c.execute("DELETE FROM biz_points WHERE employee_id=?", (employee_id,))
    c.execute("DELETE FROM biz_reward_claims WHERE employee_id=?", (employee_id,))
