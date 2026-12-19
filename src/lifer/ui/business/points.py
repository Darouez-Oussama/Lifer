"""Staff > Rewards: the points of the team, the rewards they can buy, and the ones already given."""
from __future__ import annotations

from datetime import date

import flet as ft

from ...business import core, hr, money, work
from ...i18n import _
from ..components import card, dropdown, empty, field, ghost_btn, icon_btn, muted, pill, primary_btn, section, segmented
from .common import amount, attempt, date_pick, form, iso, line, listing, need, number, pair, read_money
from .work import read_points

ICONS = {"leave": ft.Icons.BEACH_ACCESS_ROUNDED, "bonus": ft.Icons.PAYMENTS_ROUNDED, "other": ft.Icons.CARD_GIFTCARD_ROUNDED}


def gives(app, r) -> str:
    """What a reward (or a given one) brings."""
    if r["kind"] == "leave":
        return _("Days of leave: {0}", money.plain(r["value"] * 5, 10))
    return _("bonus {0}", core.currency(app.db).fmt(r["value"])) if r["kind"] == "bonus" else ""


def give_form(app, employee_id=None) -> None:
    P, db = app.P, app.db
    people, rows = hr.employees(db), work.rewards(db)
    if not people:
        app.toast(_("Add an employee first."), "info")
        return
    if not rows:
        reward_form(app)
        return
    st = {"day": date.today()}
    left = {e["id"]: work.balance(db, e["id"]) for e in people}
    emp = dropdown(P, _("Employee"), [(str(e["id"]), f"{e['name']} · {_('{0} points', left[e['id']])}") for e in people],
                   str(employee_id or max(left, key=left.get)))
    pick = dropdown(P, _("Reward"), [(str(r["id"]), f"{r['name']} · {_('{0} points', r['cost'])}") for r in rows], str(rows[0]["id"]))

    def save():
        work.give(db, int(emp.value), int(pick.value), st["day"])
        return _("Reward given")
    form(app, _("Give a reward"), [emp, pick, ft.Row([date_pick(app, _("Date"), st, "day")]), muted(P, _(
        "Leave is added to the days of that year. A bonus is added to the next payroll you prepare."), 12)], save, ok=_("Give"),
        icon=ft.Icons.CARD_GIFTCARD_ROUNDED, width=460)


def points_form(app, employee_id: int) -> None:
    """Give or take points by hand."""
    P, db = app.P, app.db
    st = {"sign": 1}
    n = number(P, _("Points"), autofocus=True)
    why = field(P, _("Reason"))

    def save():
        work.add_points(db, employee_id, st["sign"] * read_points(n), why.value or "")
    form(app, hr.employee(db, employee_id)["name"], [
        segmented(P, [("1", _("Give points")), ("-1", _("Take points"))], "1",
                  lambda e: st.update(sign=int(next(iter(e.control.selected))))), n, why], save, icon=ft.Icons.STARS_ROUNDED, width=420)


def person_dialog(app, employee_id: int) -> None:
    """Where the points of one person come from."""
    P, db = app.P, app.db
    icons = {"task": ft.Icons.TASK_ALT_ROUNDED, "points": ft.Icons.STARS_ROUNDED, "reward": ft.Icons.CARD_GIFTCARD_ROUNDED}
    rows = [line(P, h["text"] or _("Points by hand"), iso(h["date"]), ft.Icon(icons[h["what"]], size=18, color=P.muted),
                 [amount(P, f"{money.LTR}{'−' if h['points'] < 0 else '+'}{abs(h['points'])}", P.bad if h["points"] < 0 else P.good)])
            for h in work.history(db, employee_id)]

    def then(fn):
        def h(e):
            app.close_dialog()
            fn(app, employee_id)
        return h
    app.dialog(hr.employee(db, employee_id)["name"], ft.Column([
        section(P, _("{0} points", work.balance(db, employee_id)))] + (rows or [muted(P, _("No points yet."), 13)]), spacing=2,
        tight=True), [ft.TextButton(_("Give or take points"), on_click=then(points_form)),
                      ft.TextButton(_("Close"), on_click=app.close_dialog),
                      primary_btn(P, _("Give a reward"), then(give_form))], icon=ft.Icons.STARS_ROUNDED, width=480)


def reward_form(app, row=None) -> None:
    P, db = app.P, app.db
    cur = core.currency(db)
    st = {"kind": row["kind"] if row else "leave"}
    name = field(P, _("Reward"), row["name"] if row else "", autofocus=True)
    cost = number(P, _("Costs (points)"), str(row["cost"]) if row else "")
    value = number(P, "", "" if not row or row["kind"] == "other" else cur.plain(row["value"]) if row["kind"] == "bonus"
                   else money.plain(row["value"] * 5, 10))

    def label():
        value.label = _("Amount ({0})", cur.code) if st["kind"] == "bonus" else _("Days of leave")
        value.visible = st["kind"] != "other"

    def pick(e):
        st["kind"] = next(iter(e.control.selected))
        value.value = ""
        label()
        app.update()
    label()

    def save():
        v = {"leave": lambda: need(money.parse(value.value, 2)), "bonus": lambda: read_money(app, value), "other": lambda: 0}
        work.save_reward(db, name.value, st["kind"], read_points(cost), v[st["kind"]](), row["id"] if row else None)
    form(app, _("Edit reward") if row else _("New reward"), [
        segmented(P, [(k, _(n)) for k, n in work.REWARD_KINDS.items()], st["kind"], pick), name, pair(cost, value)], save,
        icon=ft.Icons.CARD_GIFTCARD_ROUNDED, width=480)


def usual(app) -> None:
    """Two leave rewards to start from."""
    work.save_reward(app.db, _("Half a day of leave"), "leave", 50, 1)
    work.save_reward(app.db, _("A day of leave"), "leave", 100, 2)


def tab(app) -> list[ft.Control]:
    P, db = app.P, app.db
    team, rows, given = work.board(db, hr.employees(db)), work.rewards(db), work.claims(db)

    def person(r):
        return line(P, r["name"], _("This month: {0} points · tasks done: {1}", r["month"], r["done"]),
                    ft.Icon(ft.Icons.PERSON_ROUNDED, size=20, color=P.muted), [amount(P, _("{0} points", r["balance"]))],
                    lambda e: person_dialog(app, r["id"]))

    def off(r):
        work.set_reward_active(db, r["id"], False)
        app.refresh()
        app.toast(_("Removed"), "info", lambda: work.set_reward_active(db, r["id"], True))

    def reward(r):
        return line(P, r["name"], gives(app, r), ft.Icon(ICONS[r["kind"]], size=20, color=P.accent), [
            amount(P, _("{0} points", r["cost"])), icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: off(r), _("Remove"))],
            lambda e: reward_form(app, r))

    def ask(c):
        app.confirm(_("Cancel this reward?"), _("{0} gets {1} points back.", c["employee"], c["cost"]),
                    lambda: attempt(app, lambda: work.cancel(db, c["id"]), _("Cancelled")), yes=_("Cancel the reward"), danger=True)

    def claim(c):
        gone, sub = c["status"] != "given", [c["name"], iso(c["date"])]
        tail: list[ft.Control] = []
        if gone:
            tail.append(pill(P, _("Cancelled"), P.muted))
        elif c["kind"] == "bonus":
            tail.append(pill(P, _("In the payroll"), P.good) if c["run_id"] else pill(P, _("Next payroll"), P.warn))
        if not app.mobile:
            tail.append(muted(P, gives(app, c), 12.5))
        if not gone and not c["run_id"]:
            tail.append(icon_btn(P, ft.Icons.CLOSE_ROUNDED, lambda e: ask(c), _("Cancel the reward")))
        return line(P, c["employee"], " · ".join(sub), ft.Icon(ICONS[c["kind"]], size=20, color=P.muted), tail, faded=gone)

    if not team:
        return [card(P, empty(P, ft.Icons.STARS_ROUNDED, _("No employees yet"), _(
            "Add employees, give them tasks, and reward the points they earn.")), hover=False)]
    out = [card(P, ft.Column([section(P, _("Points of the team"), icon=ft.Icons.STARS_ROUNDED)] + [person(r) for r in team], spacing=2),
                hover=False),
           card(P, ft.Column([section(P, _("Rewards to buy"), icon=ft.Icons.CARD_GIFTCARD_ROUNDED)] + ([reward(r) for r in rows] or [
               empty(P, ft.Icons.CARD_GIFTCARD_ROUNDED, _("No rewards yet"), _(
                   "Decide what points can buy: a day of leave, a bonus on the salary, a lunch."),
                   ghost_btn(P, _("Add leave rewards"), lambda e: attempt(app, lambda: usual(app), _("Saved"))))]) + [
               ft.Row([ghost_btn(P, _("New reward"), lambda e: reward_form(app), ft.Icons.ADD_ROUNDED)])], spacing=4), hover=False)]
    if given:
        out += [section(P, _("Rewards given")), listing(app, [lambda c=c: claim(c) for c in given], ft.Container(), key="claims")]
    return out
