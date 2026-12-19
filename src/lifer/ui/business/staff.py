"""Staff: employees, leave, monthly payroll and its rules."""
from __future__ import annotations

import json
from datetime import date, timedelta

import flet as ft

from ...business import core, hr, money, pdf
from ...db import d2s, s2d
from ...i18n import _, dt
from ..components import card, dropdown, empty, field, ghost_btn, icon_btn, muted, pill, primary_btn, section, segmented
from .common import (amount, attempt, cash_picker, date_pick, form, iso, line, listing, need, number, pair, read_money,
                     save_file, table, tabs)
from . import points


def days_text(half: int) -> str:
    """Half days as days: 3 -> '1.5'."""
    return money.plain(half * 5, 10)


def month_name(month: str) -> str:
    return dt(date.fromisoformat(month + "-01"), "%B %Y")


# ---------------------------------------------------------------- employees
def employee_form(app, row=None) -> None:
    P, db = app.P, app.db
    cur = core.currency(db)
    val = lambda k, d="": row[k] if row else d  # noqa: E731
    st = {"start": s2d(val("start_date", None)) or date.today(), "end": s2d(val("end_date", None))}
    name, job = field(P, _("Name"), val("name"), autofocus=True), field(P, _("Job"), val("job"))
    email, phone = field(P, _("Email"), val("email")), field(P, _("Phone"), val("phone"))
    id_no, bank = field(P, _("Social security or ID number"), val("id_no")), field(P, _("Bank account number"), val("bank"))
    salary = number(P, _("Gross salary per month ({0})", cur.code), cur.plain(row["salary"]) if row else "")
    leave = number(P, _("Paid leave days per year"), days_text(row["leave_days"]) if row else "")
    note = field(P, _("Note"), val("note"), multiline=True, min_lines=1, max_lines=4)
    left = ft.Switch(label=_("Has left or will leave"), value=bool(st["end"]), active_color=P.accent)
    last = ft.Row([])

    def show(e=None):
        last.visible = bool(left.value)
        st["end"] = (st["end"] or date.today()) if left.value else None
        last.controls = [date_pick(app, _("Last day"), st, "end")] if left.value else []
        if e:
            app.update()
    left.on_change = show
    show()

    def save():
        text = lambda c: (c.value or "").strip()  # noqa: E731
        hr.save_employee(db, {
            "name": name.value, "job": text(job), "email": text(email), "phone": text(phone), "id_no": text(id_no),
            "bank": text(bank), "note": text(note), "salary": read_money(app, salary, 0), "start_date": d2s(st["start"]),
            "end_date": d2s(st["end"]) if st["end"] else None,
            "leave_days": need(money.parse(leave.value or "0", 2))}, row["id"] if row else None)

    def remove(e):
        app.close_dialog()
        app.confirm(_("Remove “{0}”?", row["name"]), _("Use this for an employee added by mistake. For someone who leaves, set "
                                                       "the last day."),
                    lambda: attempt(app, lambda: hr.remove_employee(db, row["id"]), _("Deleted")), yes=_("Remove"), danger=True)
    form(app, _("Edit employee") if row else _("New employee"), [
        pair(name, job), pair(email, phone), pair(salary, leave), pair(id_no, bank),
        ft.Row([date_pick(app, _("First day"), st, "start")])] + ([left, last] if row else []) + [note], save,
        icon=ft.Icons.BADGE_ROUNDED, extra=[ft.TextButton(_("Remove"), on_click=remove)] if row else None)


def employees(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur, year = core.currency(db), date.today().year

    def one(e, gone=False):
        sub = [e["job"]]
        if gone:
            sub.append(_("left on {0}", iso(e["end_date"])))
        elif e["leave_days"]:
            sub.append(_("{0} days of leave left this year", days_text(hr.leave_left(db, e, year))))
        return line(P, e["name"], " · ".join(x for x in sub if x), ft.Icon(ft.Icons.PERSON_ROUNDED, size=20, color=P.muted),
                    [amount(P, cur.fmt(e["salary"]))], lambda _e: employee_form(app, e), faded=gone)
    out = [listing(app, [lambda e=e: one(e) for e in hr.employees(db)], card(P, empty(
        P, ft.Icons.BADGE_ROUNDED, _("No employees yet"), _("Add the people you pay a salary to, then make their payslips every "
                                                           "month.")), hover=False), key="staff")]
    gone = hr.employees(db, False)
    if gone:
        out.append(card(P, ft.Column([section(P, _("Former employees"))] + [one(e, True) for e in gone], spacing=2), hover=False))
    return out


# ---------------------------------------------------------------- leave
def leave_form(app, row=None) -> None:
    P, db = app.P, app.db
    who = hr.employees(db)
    if row and row["employee_id"] not in {e["id"] for e in who}:
        who.append(hr.employee(db, row["employee_id"]))
    if not who:
        app.toast(_("Add an employee first."), "info")
        return
    st = {"a": s2d(row["start_date"]) if row else date.today(), "b": s2d(row["end_date"]) if row else date.today()}
    emp = dropdown(P, _("Employee"), [(str(e["id"]), e["name"]) for e in who], str(row["employee_id"] if row else who[0]["id"]))
    type_ = dropdown(P, _("Type"), [(k, _(n)) for k, n in hr.LEAVE_NAMES.items()], row["type"] if row else "paid")
    state = dropdown(P, _("Decision"), [(k, _(n)) for k, n in hr.LEAVE_STATES.items()], row["status"] if row else "approved")
    days = number(P, _("Working days taken"), days_text(row["half_days"] if row else 2 * hr.workdays(st["a"], st["b"], core.workdays_set(db))))
    note = field(P, _("Note"), row["note"] if row else "")
    ends = ft.Row(spacing=10)

    def dates():
        ends.controls = [date_pick(app, _("First day"), st, "a", after=moved), date_pick(app, _("Last day"), st, "b", after=moved)]

    def moved(_d):
        st["b"] = max(st["a"], st["b"])
        days.value = days_text(2 * hr.workdays(st["a"], st["b"], core.workdays_set(db)))
        dates()
        app.update()
    dates()

    def save():
        hr.save_leave(db, int(emp.value), type_.value, st["a"], st["b"], need(money.parse(days.value, 2)), state.value,
                      note.value or "", row["id"] if row else None)

    def remove(e):
        app.close_dialog()
        attempt(app, lambda: hr.delete_leave(db, row["id"]), _("Deleted"))
    form(app, _("Edit leave") if row else _("New leave"), [
        pair(emp, type_), ends, pair(days, state), note, muted(P, _(
            "Monday to Friday are counted. Change the number for a half day, a holiday or another working week."), 12)],
        save, icon=ft.Icons.BEACH_ACCESS_ROUNDED, extra=[ft.TextButton(_("Delete"), on_click=remove)] if row else None)


def leave(app) -> list[ft.Control]:
    P, db = app.P, app.db
    colors = {"requested": P.warn, "approved": P.good, "refused": P.muted}

    def decide(lv, status):
        attempt(app, lambda: hr.save_leave(db, lv["employee_id"], lv["type"], s2d(lv["start_date"]), s2d(lv["end_date"]),
                                           lv["half_days"], status, lv["note"], lv["id"]), _("Saved"))

    def one(lv):
        when = iso(lv["start_date"]) + (f" – {iso(lv['end_date'])}" if lv["end_date"] != lv["start_date"] else "")
        tail = [muted(P, _("{0} days", days_text(lv["half_days"])), 12.5)]
        if lv["status"] == "requested":
            tail += [icon_btn(P, ft.Icons.CHECK_ROUNDED, lambda e: decide(lv, "approved"), _("Approve"), P.good),
                     icon_btn(P, ft.Icons.CLOSE_ROUNDED, lambda e: decide(lv, "refused"), _("Refuse"), P.bad)]
        else:
            tail.append(pill(P, _(hr.LEAVE_STATES[lv["status"]]), colors[lv["status"]]))
        return line(P, lv["name"], f"{_(hr.LEAVE_NAMES[lv['type']])} · {when}", trailing=tail,
                    on_click=lambda e: leave_form(app, lv), faded=lv["status"] == "refused")
    return [listing(app, [lambda x=x: one(x) for x in hr.leaves(db)], card(P, empty(
        P, ft.Icons.BEACH_ACCESS_ROUNDED, _("No leave yet"), _("Holidays and sick days are counted per person. Unpaid leave "
                                                              "lowers that month's pay.")), hover=False), key="leave")]


# ---------------------------------------------------------------- payroll
def run_form(app) -> None:
    """Choose the month of a new payroll."""
    P, db = app.P, app.db
    first, months = date.today().replace(day=1), []
    for _i in range(13):
        months.append(f"{first:%Y-%m}")
        first = (first - timedelta(days=1)).replace(day=1)
    used = {r["month"] for r in hr.runs(db) if not r["reversed"] and not r["reverses_id"]}
    free = [m for m in months if m not in used]
    if not free:
        app.toast(_("Every month of the last year already has a payroll."), "info")
        return
    pick = dropdown(P, _("Month"), [(m, month_name(m)) for m in free], free[0])

    def save():
        app.state["run"] = hr.start_run(db, pick.value)
        return _("Check the payslips, then issue the payroll.")
    form(app, _("New payroll"), [pick, muted(P, _("A payslip is prepared for everyone who worked in that month. Nothing goes into "
                                                 "the books until you issue it."), 13)], save, ok=_("Prepare"), width=440,
         icon=ft.Icons.REQUEST_QUOTE_ROUNDED)


def payroll(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur = core.currency(db)

    def open_(i):
        app.state["run"] = i
        app.refresh(animate=True)

    def one(r):
        gone = r["reversed"] or r["reverses_id"]
        if r["status"] == "draft":
            tag = pill(P, _("Draft"), P.muted)
        elif gone:
            tag = pill(P, _("Cancelled"), P.muted)
        else:
            tag = pill(P, _("To pay"), P.warn) if any(hr.due(db, r["id"])) else pill(P, _("Paid"), P.good)
        return line(P, month_name(r["month"]), _("{0} payslips", r["line_count"]), trailing=[tag, amount(P, cur.fmt(r["net"]))],
                    on_click=lambda e: open_(r["id"]), faded=bool(gone))
    return [listing(app, [lambda r=r: one(r) for r in hr.runs(db)], card(P, empty(
        P, ft.Icons.REQUEST_QUOTE_ROUNDED, _("No payroll yet"), _("Each month: prepare it, check the payslips, issue it, then "
                                                                 "record what you paid.")), hover=False), key="runs")]


def slip_dialog(app, r, s) -> None:
    """One payslip in detail."""
    P, db = app.P, app.db
    cur, who = core.currency(db), json.loads(s["employee"])
    rows = [[_("Salary"), cur.fmt(s["salary"], False)]]
    rows += [[_("Bonus"), cur.fmt(s["bonus"], False)]] if s["bonus"] else []
    rows += [[_("Unpaid leave"), cur.fmt(-s["absence"], False)]] if s["absence"] else []
    rows.append([_("Gross pay"), cur.fmt(s["gross"], False)])
    rules = json.loads(s["lines"])
    rows += [[x["name"], cur.fmt(-x["amount"], False)] for x in rules if x["side"] == "deduction"]
    body = [table(P, ["", cur.code], rows, [None, 130], [_("Net pay"), cur.fmt(s["net"], False)])]
    extra = [[x["name"], cur.fmt(x["amount"], False)] for x in rules if x["side"] == "employer"]
    if extra:
        body.append(table(P, [_("Paid by the business on top"), ""], extra, [None, 130]))

    def bonus(e):
        app.close_dialog()
        amt = number(P, _("Bonus of this month ({0})", cur.code), cur.plain(s["bonus"]) if s["bonus"] else "", autofocus=True)
        form(app, who["name"], [amt], lambda: hr.recompute(db, r["id"], {s["employee_id"]: read_money(app, amt, 0)}), width=400)
    app.dialog(who["name"], ft.Column(body, spacing=10, tight=True), (
        [ft.TextButton(_("Bonus"), icon=ft.Icons.ADD_ROUNDED, on_click=bonus)] if r["status"] == "draft" else []) + [
        ft.TextButton("PDF", icon=ft.Icons.PICTURE_AS_PDF_ROUNDED, on_click=lambda e: slip_pdf(app, r, s)),
        ft.TextButton(_("Close"), on_click=app.close_dialog)], icon=ft.Icons.BADGE_ROUNDED, width=460)


def slip_pdf(app, r, s) -> None:
    try:
        data = pdf.payslip(app.db, s["id"])
    except Exception as ex:  # noqa: BLE001
        app.toast(_('Export failed: {0}', ex), "bad")
        return
    name = "".join(c if c.isalnum() else "-" for c in json.loads(s["employee"])["name"])
    app.page.run_task(save_file, app, f"{r['month']}-{name}.pdf", data, "application/pdf")


def pay_form(app, run_id: int, part: str) -> None:
    P, db = app.P, app.db
    cur = core.currency(db)
    st = {"day": date.today()}
    amt = number(P, _("Amount ({0})", cur.code), cur.plain(hr.due(db, run_id)[0 if part == "salaries" else 1]), autofocus=True)
    cash = cash_picker(app)

    def save():
        hr.pay_run(db, run_id, part, int(cash.value or 0), read_money(app, amt), st["day"])
        return _("Payment recorded")
    form(app, _("Pay the salaries") if part == "salaries" else _("Pay the contributions"), [
        pair(amt, cash), ft.Row([date_pick(app, _("Date"), st, "day")])], save, width=440, icon=ft.Icons.PAYMENTS_ROUNDED)


def run_page(app, r) -> ft.Control:
    """One month's payroll."""
    P, db = app.P, app.db
    cur, rid = core.currency(db), r["id"]

    def back(e=None):
        app.state.pop("run", None)
        app.refresh(animate=True)

    def one(s):
        who = json.loads(s["employee"])
        sub = [who["job"]] + ([_("bonus {0}", cur.fmt(s["bonus"]))] if s["bonus"] else []) + (
            [_("unpaid leave {0}", cur.fmt(-s["absence"]))] if s["absence"] else [])
        tail = [] if app.mobile else [muted(P, _("gross {0}", cur.fmt(s["gross"], False)), 12.5)]
        return line(P, who["name"], " · ".join(x for x in sub if x), trailing=tail + [
            amount(P, cur.fmt(s["net"])), icon_btn(P, ft.Icons.PICTURE_AS_PDF_ROUNDED, lambda e: slip_pdf(app, r, s), "PDF",
                                                   size=18)], on_click=lambda e: slip_dialog(app, r, s))
    sums = [[_("Gross pay"), cur.fmt(r["gross"], False)], [_("Taken from the salaries"), cur.fmt(-r["deductions"], False)],
            [_("To pay to the employees"), cur.fmt(r["net"], False)],
            [_("Paid by the business on top"), cur.fmt(r["employer"], False)]]
    body: list[ft.Control] = [
        card(P, ft.Column([section(P, _("Payslips"), icon=ft.Icons.BADGE_ROUNDED)] + [one(s) for s in hr.slips(db, rid)], spacing=2),
             hover=False),
        card(P, table(P, ["", cur.code], sums, [None, 130], [_("Cost for the business"), cur.fmt(r["gross"] + r["employer"], False)]),
             hover=False)]
    actions: list[ft.Control] = []
    if r["status"] == "draft":
        def drop():
            hr.delete_run(db, rid)
            app.state.pop("run", None)

        def delete(e):
            app.confirm(_("Delete this draft?"), _("You can prepare it again at any time."),
                        lambda: attempt(app, drop, _("Deleted")), yes=_("Delete"), danger=True)

        def issue(e):
            app.confirm(_("Issue this payroll?"), _("It goes into the books, dated {0}. After that the payslips can't change.",
                                                    iso(r["date"])),
                        lambda: attempt(app, lambda: hr.issue_run(db, rid), _("Issued")), yes=_("Issue"))
        actions = [icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, delete, _("Delete")),
                   ghost_btn(P, _("Calculate again"), lambda e: attempt(app, lambda: hr.recompute(db, rid), _("Up to date")),
                             ft.Icons.REFRESH_ROUNDED), primary_btn(P, _("Issue"), issue, ft.Icons.CHECK_ROUNDED)]
        body.insert(0, muted(P, _("This is a draft. Tap a person to see the details or add a bonus. After changing a salary, a "
                                  "leave or a rule, calculate again."), 13))
    elif r["reversed"] or r["reverses_id"]:
        body.insert(0, muted(P, _("This payroll was cancelled by an opposite one."), 13))
    else:
        todo = [line(P, text, _("{0} left to pay", cur.fmt(left)), trailing=[
            ghost_btn(P, _("Pay"), lambda e, part=part: pay_form(app, rid, part))])
            for text, part, left in zip((_("Salaries"), _("Contributions")), ("salaries", "contributions"), hr.due(db, rid)) if left]
        body.insert(0, card(P, ft.Column([section(P, _("To pay"), icon=ft.Icons.PAYMENTS_ROUNDED)] + todo, spacing=4), hover=False)
                    if todo else ft.Row([pill(P, _("Everything is paid"), P.good, ft.Icons.CHECK_ROUNDED)]))

        def cancel(e):
            app.confirm(_("Cancel this payroll?"), _("An opposite payroll dated today is recorded, and you can prepare the month "
                                                     "again. Its payments must be cancelled first, in Purchases."),
                        lambda: attempt(app, lambda: hr.reverse_run(db, rid), _("Cancelled with an opposite record")),
                        yes=_("Cancel the payroll"), danger=True)
        actions = [ghost_btn(P, _("Cancel the payroll"), cancel, ft.Icons.UNDO_ROUNDED)]
    return app.scaffold(app.header(_("Payroll of {0}", month_name(r["month"])), actions=actions, back=back), body)


# ---------------------------------------------------------------- rules
def rule_form(app, row=None) -> None:
    P, db = app.P, app.db
    cur = core.currency(db)
    st = {"side": row["side"] if row else "deduction", "kind": row["kind"] if row else "percent"}
    name = field(P, _("Name on the payslip"), row["name"] if row else "", autofocus=True)
    rate = number(P, "", (money.plain(row["rate"], money.RATE) if row["kind"] == "percent" else cur.plain(row["rate"])) if row else "")

    def label():
        rate.label = _("% of the gross pay") if st["kind"] == "percent" else _("Amount per month ({0})", cur.code)

    def pick(key):
        def h(e):
            st[key] = next(iter(e.control.selected))
            label()
            app.update()
        return h
    label()

    def save():
        v = money.parse(rate.value, money.RATE) if st["kind"] == "percent" else cur.parse(rate.value)
        hr.save_rule(db, name.value, st["side"], st["kind"], v, row["id"] if row else None)
    form(app, _("Edit rule") if row else _("New pay rule"), [
        segmented(P, [("deduction", _("Taken from the salary")), ("employer", _("Paid on top"))], st["side"], pick("side")), name,
        segmented(P, [("percent", _("Percentage")), ("fixed", _("Fixed amount"))], st["kind"], pick("kind")), rate], save,
        icon=ft.Icons.RULE_ROUNDED, width=460)


def week_card(app) -> ft.Control:
    """The days people work: payroll for part of a month, unpaid leave and the length of a leave count them."""
    P, db = app.P, app.db
    on = core.workdays_set(db)
    monday = date(2024, 1, 1)

    def flip(day: int):
        def h(e):
            attempt(app, lambda: core.set_workdays(db, on ^ {day}))
        return h

    def quick(e):
        attempt(app, lambda: core.set_workdays(db, core.WEEKS[e.control.data]))
    chips = [ft.Chip(label=ft.Text(dt(monday + timedelta(days=i), "%a"), size=12.5), selected=i in on, on_select=flip(i),
                     selected_color=P.accent2) for i in range(7)]
    presets = [ghost_btn(P, label, quick) for label in (_("Monday to Friday"), _("Sunday to Thursday"), _("Monday to Saturday"))]
    for b, key in zip(presets, core.WEEKS):
        b.data = key
    return card(P, ft.Column([section(P, _("Working week")),
                              muted(P, _("Payroll for part of a month, unpaid leave and the length of a leave count these days."),
                                    12.5),
                              ft.Row(chips, spacing=6, wrap=True, run_spacing=6),
                              ft.Row(presets, spacing=8, wrap=True)], spacing=8), hover=False)


def rules(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur = core.currency(db)
    rows = hr.rules(db)

    def off(r):
        hr.set_rule_active(db, r["id"], False)
        app.refresh()
        app.toast(_("Removed"), "info", lambda: hr.set_rule_active(db, r["id"], True))

    def one(r):
        return line(P, r["name"], trailing=[
            amount(P, money.fmt_rate(r["rate"]) if r["kind"] == "percent" else cur.fmt(r["rate"])),
            icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: off(r), _("Remove"))], on_click=lambda e: rule_form(app, r))

    def group(side, title, text):
        return card(P, ft.Column([section(P, title), muted(P, text, 12.5)] + [one(r) for r in rows if r["side"] == side],
                                 spacing=4), hover=False)
    return [week_card(app),
            group("deduction", _("Taken from the salary"), _("Social security, income tax, insurance: the employee receives less.")),
            group("employer", _("Paid by the business on top"), _("Employer contributions: they add to the cost of the salary.")),
            muted(P, _("Lifer applies the percentages and amounts you set here. It doesn't know your country's payroll rules, so "
                       "check them with your accountant."), 12.5)]


def view(app) -> ft.Control:
    P, db = app.P, app.db
    r = hr.run(db, app.state["run"]) if app.state.get("run") else None
    if r is not None:
        return run_page(app, r)
    tab, bar = tabs(app, "staff_tab", [("people", _("Employees")), ("leave", _("Leave")), ("payroll", _("Payroll")),
                                       ("rules", _("Pay rules")), ("rewards", _("Rewards"))])
    body, text, fn = {"people": (employees, _("New employee"), employee_form), "leave": (leave, _("New leave"), leave_form),
                      "payroll": (payroll, _("New payroll"), run_form), "rules": (rules, _("New pay rule"), rule_form),
                      "rewards": (points.tab, _("Give a reward"), points.give_form)}[tab]
    return app.scaffold(app.header(_("Staff"), actions=[primary_btn(P, text, lambda e: fn(app), ft.Icons.ADD_ROUNDED)]),
                        [bar] + body(app))
