"""Employees, leave and monthly payroll.

Payroll is a plain calculation the user sets up: what is taken from the salary and what the employer pays on top, each a
percentage of the gross pay or a fixed amount. It does not know any country's payroll rules."""
from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from fractions import Fraction
from typing import Optional

from ..db import Database, d2s, s2d
from ..i18n import N_, _
from . import core, ledger, work
from .money import PERCENT, rnd

LEAVE_NAMES = {"paid": N_("Paid leave"), "sick": N_("Sick leave"), "unpaid": N_("Unpaid leave")}
LEAVE_STATES = {"requested": N_("Requested"), "approved": N_("Approved"), "refused": N_("Refused")}
EMPLOYEE_FIELDS = ("name", "job", "email", "phone", "id_no", "bank", "start_date", "end_date", "salary", "leave_days", "note")


# ---------------------------------------------------------------- employees
def employees(db: Database, current: Optional[bool] = True) -> list:
    """current: True = working today or later, False = left, None = all."""
    from ..search import _fold
    rows = db.q("SELECT * FROM biz_employees")
    today = d2s(date.today())
    if current is not None:
        rows = [r for r in rows if (not r["end_date"] or r["end_date"] >= today) == current]
    return sorted(rows, key=lambda r: _fold(r["name"]))


def employee(db: Database, employee_id: int):
    return db.one("SELECT * FROM biz_employees WHERE id=?", (employee_id,))


def save_employee(db: Database, data: dict, employee_id: Optional[int] = None) -> int:
    d = {k: data[k] for k in EMPLOYEE_FIELDS if k in data}
    d["name"] = " ".join((d.get("name") or "").split())
    if not d["name"]:
        raise ValueError(_("Give it a name."))
    if d.get("salary", 0) < 0 or d.get("leave_days", 0) < 0:
        raise ValueError(_("Not a valid number"))
    if not d.get("start_date"):
        d["start_date"] = d2s(date.today())
    if d.get("end_date") and d["end_date"] < d["start_date"]:
        raise ValueError(_("The last day is before the first day."))
    return core._save(db, "biz_employees", d, employee_id)


def remove_employee(db: Database, employee_id: int) -> None:
    if db.scalar("SELECT 1 FROM biz_payslips WHERE employee_id=? LIMIT 1", (employee_id,)):
        raise ValueError(_("This employee has payslips. Set the last day instead."))
    with db.tx() as c:
        work.forget(c, employee_id)
        c.execute("DELETE FROM biz_leaves WHERE employee_id=?", (employee_id,))
        c.execute("DELETE FROM biz_employees WHERE id=?", (employee_id,))


# ---------------------------------------------------------------- leave
MON_FRI = frozenset(range(5))


def workdays(start: date, end: date, days: frozenset[int] = MON_FRI) -> int:
    """Working days between two dates, both included. `days`: the weekdays people work (Monday = 0), from
    `core.workdays_set`."""
    return sum(1 for i in range((end - start).days + 1) if (start + timedelta(days=i)).weekday() in days)


def save_leave(db: Database, employee_id: int, type_: str, start: date, end: date, half_days: Optional[int] = None,
               status: str = "approved", note: str = "", leave_id: Optional[int] = None) -> int:
    if type_ not in LEAVE_NAMES or status not in LEAVE_STATES:
        raise ValueError(type_)
    if end < start:
        raise ValueError(_("The last day is before the first day."))
    most = 2 * ((end - start).days + 1)
    half_days = 2 * workdays(start, end, core.workdays_set(db)) if half_days is None else half_days
    if not 0 < half_days <= most:
        raise ValueError(_("The number of days doesn't fit these dates."))
    if status != "refused" and db.scalar(
            "SELECT 1 FROM biz_leaves WHERE employee_id=? AND status<>'refused' AND id<>? AND start_date<=? AND end_date>=?",
            (employee_id, leave_id or 0, d2s(end), d2s(start))):
        raise ValueError(_("There is already leave on these days."))
    return core._save(db, "biz_leaves", {"employee_id": employee_id, "type": type_, "start_date": d2s(start), "end_date": d2s(end),
                                         "half_days": half_days, "status": status, "note": note.strip()}, leave_id)


def delete_leave(db: Database, leave_id: int) -> None:
    db.x("DELETE FROM biz_leaves WHERE id=?", (leave_id,))


def leaves(db: Database, employee_id: Optional[int] = None) -> list:
    return db.q("SELECT l.*, e.name FROM biz_leaves l JOIN biz_employees e ON e.id=l.employee_id" +
                (" WHERE l.employee_id=?" if employee_id else "") + " ORDER BY l.start_date DESC, l.id DESC",
                (employee_id,) if employee_id else ())


def _part(lv, start: date, end: date, days: frozenset[int] = MON_FRI) -> Fraction:
    """Half days of a leave that fall between two dates."""
    a, b = s2d(lv["start_date"]), s2d(lv["end_date"])
    lo, hi = max(a, start), min(b, end)
    if lo > hi:
        return Fraction(0)
    every = workdays(a, b, days)
    if not every:
        return Fraction(lv["half_days"] * ((hi - lo).days + 1), (b - a).days + 1)
    return Fraction(lv["half_days"] * workdays(lo, hi, days), every)


def leave_left(db: Database, emp, year: int) -> int:
    """Half days of paid leave left in a year, with the days won as rewards."""
    week = core.workdays_set(db)
    used = sum((_part(lv, date(year, 1, 1), date(year, 12, 31), week) for lv in leaves(db, emp["id"])
                if lv["type"] == "paid" and lv["status"] == "approved"), Fraction(0))
    return emp["leave_days"] + work.extra_leave(db, emp["id"], year) - rnd(used)


# ---------------------------------------------------------------- pay rules
def rules(db: Database, active: bool = True) -> list:
    return db.q("SELECT * FROM biz_pay_rules" + (" WHERE active=1" if active else "") + " ORDER BY side, position, id")


def save_rule(db: Database, name: str, side: str, kind: str, rate: Optional[int], rule_id: Optional[int] = None) -> int:
    name = " ".join((name or "").split())
    if not name:
        raise ValueError(_("Give it a name."))
    if side not in ("deduction", "employer") or kind not in ("percent", "fixed") or rate is None or rate < 0 or \
            (kind == "percent" and rate > PERCENT):
        raise ValueError(_("Not a valid number"))
    return core._save(db, "biz_pay_rules", {"name": name, "side": side, "kind": kind, "rate": rate}, rule_id)


def set_rule_active(db: Database, rule_id: int, on: bool) -> None:
    db.x("UPDATE biz_pay_rules SET active=? WHERE id=?", (int(on), rule_id))


# ---------------------------------------------------------------- payroll
def month_bounds(month: str) -> tuple[date, date]:
    y, m = (int(x) for x in month.split("-"))
    return date(y, m, 1), date(y, m, calendar.monthrange(y, m)[1])


def _slip(db: Database, emp, month: str, bonus: int = 0) -> dict:
    first, last = month_bounds(month)
    start, end = max(first, s2d(emp["start_date"])), min(last, s2d(emp["end_date"]) or last)
    week = core.workdays_set(db)
    days = workdays(first, last, week)
    salary = rnd(Fraction(emp["salary"] * workdays(start, end, week), days))  # joined or left during the month
    off = sum((_part(lv, start, end, week) for lv in leaves(db, emp["id"]) if lv["type"] == "unpaid" and lv["status"] == "approved"),
              Fraction(0))
    absence = min(salary, rnd(Fraction(emp["salary"]) * off / (2 * days)))
    gross = salary + bonus - absence
    applied, sums = [], {"deduction": 0, "employer": 0}
    for r in rules(db):
        amount = rnd(Fraction(gross * r["rate"], PERCENT)) if r["kind"] == "percent" else r["rate"] if gross else 0
        sums[r["side"]] += amount
        applied.append({"name": r["name"], "side": r["side"], "kind": r["kind"], "rate": r["rate"], "amount": amount})
    return {"salary": salary, "bonus": bonus, "absence": absence, "gross": gross, "deductions": sums["deduction"],
            "employer": sums["employer"], "net": gross - sums["deduction"],
            "employee": json.dumps({k: emp[k] for k in ("name", "job", "id_no", "bank")}, ensure_ascii=False),
            "lines": json.dumps(applied, ensure_ascii=False)}


def run(db: Database, run_id: int):
    return db.one("SELECT r.*, EXISTS(SELECT 1 FROM biz_payroll_runs x WHERE x.reverses_id=r.id) AS reversed "
                  "FROM biz_payroll_runs r WHERE r.id=?", (run_id,))


def runs(db: Database) -> list:
    return db.q("SELECT r.*, EXISTS(SELECT 1 FROM biz_payroll_runs x WHERE x.reverses_id=r.id) AS reversed "
                "FROM biz_payroll_runs r ORDER BY r.month DESC, r.id DESC")


def slips(db: Database, run_id: int) -> list:
    return db.q("SELECT * FROM biz_payslips WHERE run_id=? ORDER BY json_extract(employee, '$.name')", (run_id,))


def start_run(db: Database, month: str) -> int:
    """A draft payroll for a month, with one payslip per person who worked in it and the bonuses they won."""
    first, last = month_bounds(month)
    if any(r["month"] == month and not r["reversed"] and not r["reverses_id"] for r in runs(db)):
        raise ValueError(_("This month already has a payroll."))
    who = [e for e in employees(db, None) if e["start_date"] <= d2s(last) and (not e["end_date"] or e["end_date"] >= d2s(first))]
    if not who:
        raise ValueError(_("Nobody worked in this month."))
    with db.tx() as c:
        rid = c.execute("INSERT INTO biz_payroll_runs(month,date) VALUES(?,?)", (month, d2s(last))).lastrowid
        won = work.take_bonuses(c, rid, last, [e["id"] for e in who])
        for e in who:
            _write(c, rid, e["id"], _slip(db, e, month, won.get(e["id"], 0)))
        _sum(c, rid)
    return rid


def _write(c, run_id: int, employee_id: int, s: dict) -> None:
    d = {"run_id": run_id, "employee_id": employee_id, **s}
    c.execute(f"INSERT INTO biz_payslips({','.join(d)}) VALUES({','.join('?' * len(d))})", tuple(d.values()))


def _sum(c, run_id: int) -> None:
    r = c.execute("SELECT count(*), coalesce(sum(gross),0), coalesce(sum(deductions),0), coalesce(sum(employer),0), "
                  "coalesce(sum(net),0) FROM biz_payslips WHERE run_id=?", (run_id,)).fetchone()
    c.execute("UPDATE biz_payroll_runs SET line_count=?, gross=?, deductions=?, employer=?, net=? WHERE id=?", (*r, run_id))


def _draft(db: Database, run_id: int):
    r = run(db, run_id)
    if r is None or r["status"] != "draft":
        raise ValueError(_("Only a draft can be edited."))
    return r


def recompute(db: Database, run_id: int, bonuses: Optional[dict[int, int]] = None) -> None:
    """Calculate the payslips of a draft again (salaries, leave or rules changed, bonuses won since).
    bonuses: employee id -> the amount to set instead."""
    r = _draft(db, run_id)
    keep = {s["employee_id"]: s["bonus"] for s in slips(db, run_id)}
    keep.update(bonuses or {})
    if any(v < 0 for v in keep.values()):
        raise ValueError(_("Not a valid number"))
    for eid, bonus in (bonuses or {}).items():   # rewards already in this payroll must stay paid
        won = db.scalar("SELECT coalesce(sum(value), 0) FROM biz_reward_claims WHERE run_id=? AND employee_id=? AND "
                        "kind='bonus' AND status='given'", (run_id, eid), 0)
        if bonus < won:
            e = employee(db, eid)
            raise ValueError(_("{0}: the bonus can't be less than the rewards it pays ({1}).", e["name"] if e else "",
                               core.currency(db).fmt(won)))
    with db.tx() as c:
        if bonuses is None:
            for eid, won in work.take_bonuses(c, run_id, month_bounds(r["month"])[1], list(keep)).items():
                keep[eid] += won
        c.execute("DELETE FROM biz_payslips WHERE run_id=?", (run_id,))
        for eid, bonus in keep.items():
            e = employee(db, eid)
            if e is not None:
                _write(c, run_id, eid, _slip(db, e, r["month"], bonus))
        _sum(c, run_id)


def delete_run(db: Database, run_id: int) -> None:
    _draft(db, run_id)
    with db.tx() as c:
        work.release_bonuses(c, run_id)
        c.execute("DELETE FROM biz_payslips WHERE run_id=?", (run_id,))
        c.execute("DELETE FROM biz_payroll_runs WHERE id=?", (run_id,))


def issue_run(db: Database, run_id: int) -> None:
    _draft(db, run_id)
    bad = next((s for s in slips(db, run_id) if s["net"] < 0), None)
    if bad:
        raise ValueError(_("{0}: the deductions are more than the pay.", json.loads(bad["employee"])["name"]))
    db.x("UPDATE biz_payroll_runs SET status='issued' WHERE id=?", (run_id,))


def due(db: Database, run_id: int) -> tuple[int, int]:
    """(salaries still to pay, contributions still to pay)."""
    r = run(db, run_id)
    paid = {x["account"]: x["s"] for x in db.q("SELECT account, sum(amount) s FROM biz_expenses WHERE run_id=? GROUP BY account",
                                              (run_id,))}
    return r["net"] - paid.get(core.SALARIES_DUE, 0), r["deductions"] + r["employer"] - paid.get(core.CONTRIBUTIONS_DUE, 0)


def pay_run(db: Database, run_id: int, part: str, cash_id: int, amount: int, day: Optional[date] = None) -> int:
    """part: 'salaries' or 'contributions'."""
    r = run(db, run_id)
    if r is None or r["status"] != "issued" or r["reversed"] or r["reverses_id"]:
        raise ValueError(_("Issue the payroll first."))
    left = due(db, run_id)[0 if part == "salaries" else 1]
    if amount > left:
        raise ValueError(_("This is more than what is left to pay."))
    return ledger.add_expense(db, cash_id, core.SALARIES_DUE if part == "salaries" else core.CONTRIBUTIONS_DUE, amount, day=day,
                              description=r["month"], run_id=run_id)


def reverse_run(db: Database, run_id: int) -> int:
    """Cancel an issued payroll with an opposite one. Its payments must be reversed first."""
    r = run(db, run_id)
    if r is None or r["status"] != "issued" or r["reversed"] or r["reverses_id"]:
        raise ValueError(_("This was already reversed."))
    if due(db, run_id) != (r["net"], r["deductions"] + r["employer"]):
        raise ValueError(_("Reverse the payments of this payroll first."))
    day = max(date.today(), s2d(r["date"]))
    with db.tx() as c:
        new = c.execute("INSERT INTO biz_payroll_runs(month,date,reverses_id) VALUES(?,?,?)", (r["month"], d2s(day), run_id)).lastrowid
        for s in slips(db, run_id):
            _write(c, new, s["employee_id"], {"employee": s["employee"], "lines": "[]", **{
                k: -s[k] for k in ("salary", "bonus", "absence", "gross", "deductions", "employer", "net")}})
        _sum(c, new)
        work.release_bonuses(c, run_id)
        c.execute("UPDATE biz_payroll_runs SET status='issued' WHERE id=?", (new,))
    return new
