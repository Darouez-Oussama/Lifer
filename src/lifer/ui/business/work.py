"""Tasks given to employees: what is left, what is late, and the points they bring."""
from __future__ import annotations

from datetime import date

import flet as ft

from ...business import hr, work
from ...db import d2s, s2d
from ...i18n import _
from ...tasks import PRIORITIES
from ..components import card, dropdown, empty, field, icon_btn, muted, pill, primary_btn, section, segmented
from ..dialogs import prio_icon
from .common import attempt, date_pick, form, iso, line, listing, need, number, pair, tabs

NOBODY, ALL = "0", "all"


def read_points(ctl) -> int:
    text = (ctl.value or "").strip()
    return need(int(text) if text.isdecimal() else None) if text else 0


def task_form(app, row=None) -> None:
    P, db = app.P, app.db
    val = lambda k, d="": row[k] if row else d  # noqa: E731
    who = hr.employees(db)
    if row and row["employee_id"] and row["employee_id"] not in {e["id"] for e in who}:
        who.append(hr.employee(db, row["employee_id"]))
    chosen = str(val("employee_id", None) or (app.state.get("work_who") if not row else "") or NOBODY)
    st = {"due": s2d(val("due_date", None)), "status": val("status", "todo"),
          "done": s2d(val("done_at", None))}
    title = field(P, _("Task"), val("title"), autofocus=not row)
    emp = dropdown(P, _("Given to"), [(NOBODY, _("Nobody yet"))] + [(str(e["id"]), e["name"]) for e in who],
                   chosen if chosen in {str(e["id"]) for e in who} else NOBODY)
    prio = dropdown(P, _("Priority"), [(str(i), _(n)) for i, n in enumerate(PRIORITIES)], str(val("priority", 2)))
    points = number(P, _("Points"), str(val("points", 10)))
    note = field(P, _("Details"), val("description"), multiline=True, min_lines=2, max_lines=6)
    dated = ft.Switch(label=_("Has a due date"), value=bool(st["due"]), active_color=P.accent)
    when = ft.Row([])

    def show(e=None):
        st["due"] = (st["due"] or date.today()) if dated.value else None
        when.controls = [date_pick(app, _("Due date"), st, "due")] if dated.value else []
        when.visible = bool(dated.value)
        if e:
            app.update()
    dated.on_change = show
    show()

    def save():
        work.save_task(db, {
            "title": title.value, "description": note.value, "employee_id": int(emp.value or 0) or None,
            "due_date": d2s(st["due"]) if st["due"] else None, "priority": int(prio.value), "points": read_points(points),
            "status": st["status"], "done_at": d2s(st["done"]) if st["done"] else None}, row["id"] if row else None)

    def remove(e):
        app.close_dialog()
        attempt(app, lambda: work.delete_task(db, row["id"]), _("Deleted"))
    state = [segmented(P, [(k, _(work.STATES[k])) for k in ("todo", "doing")], st["status"],
                       lambda e: st.update(status=next(iter(e.control.selected))))] if st["status"] != "done" else [
        ft.Row([date_pick(app, _("Done on"), st, "done")])]
    form(app, _("Edit task") if row else _("New task"), [title, pair(emp, prio), dated, when, points, muted(P, _(
        "The employee earns the points when the task is done: all of them on time, half when it is late."), 12)] + state + [note],
        save, icon=ft.Icons.TASK_ALT_ROUNDED, extra=[ft.TextButton(_("Delete"), on_click=remove)] if row else None)


def finish(app, t) -> None:
    db = app.db
    got = work.finish(db, t["id"])
    app.refresh()
    app.toast(_("Done: {0} earns {1} points", t["name"], got) if got else _("Task done"), "good", lambda: work.reopen(db, t["id"]))


def task_line(app, t) -> ft.Control:
    P, db = app.P, app.db
    done = t["status"] == "done"
    sub = [t["name"] or _("Nobody yet")]
    if done:
        sub.append(_("done on {0}", iso(t["done_at"])))
    elif t["due_date"]:
        sub.append(_("due {0}", iso(t["due_date"])))
    tail: list[ft.Control] = []
    if t["status"] == "doing":
        tail.append(pill(P, _("In progress"), P.accent))
    if done or not app.mobile:
        n = t["earned"] if done else t["points"]
        tail.append(muted(P, _("{0} points", n), 12.5) if n else ft.Container())
    if done:
        tail.append(icon_btn(P, ft.Icons.UNDO_ROUNDED, lambda e: attempt(app, lambda: work.reopen(db, t["id"]), _("Reopened")),
                             _("Reopen")))
    else:
        tail.insert(0, prio_icon(P, t["priority"]))
    lead = ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, size=20, color=P.good) if done else \
        icon_btn(P, ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED, lambda e: finish(app, t), _("Mark as done"))
    return line(P, t["title"], " · ".join(sub), lead, tail, lambda e: task_form(app, t))


def view(app) -> ft.Control:
    P, db = app.P, app.db
    tab, bar = tabs(app, "work_tab", [("todo", _("To do")), ("done", _("Done"))])
    people = hr.employees(db)
    who = app.state.get("work_who") or ALL
    if who not in {ALL, NOBODY} | {str(e["id"]) for e in people}:
        who = ALL

    def pick(e):
        app.state["work_who"] = e.control.value or ALL
        app.refresh()
    body: list[ft.Control] = [bar]
    if people:
        body.append(ft.Row([dropdown(P, _("Employee"), [(ALL, _("Everyone")), (NOBODY, _("Nobody yet"))] + [
            (str(e["id"]), e["name"]) for e in people], who, pick, width=260)]))
    rows = work.tasks(db, tab == "done", None if who == ALL else int(who))
    if tab == "done":
        nothing = empty(P, ft.Icons.TASK_ALT_ROUNDED, _("Nothing finished yet"))
    else:
        nothing = empty(P, ft.Icons.TASK_ALT_ROUNDED, _("No tasks to do"), _(
            "Give work to your employees. Finished tasks earn them points, and points buy rewards such as leave days or a bonus."))
    groups = [("", rows)]
    if tab == "todo" and rows:
        today = d2s(date.today())
        groups = [(_("Late"), [t for t in rows if t["due_date"] and t["due_date"] < today]),
                  (_("Today"), [t for t in rows if t["due_date"] == today]),
                  (_("Coming up"), [t for t in rows if t["due_date"] and t["due_date"] > today]),
                  (_("No date"), [t for t in rows if not t["due_date"]])]
        groups = [g for g in groups if g[1]]
    for i, (name, ts) in enumerate(groups):
        box = listing(app, [lambda t=t: task_line(app, t) for t in ts], card(P, nothing, hover=False), key=f"work{i}")
        body.append(ft.Column([section(P, name), box], spacing=6) if name else box)
    return app.scaffold(app.header(_("Tasks"), actions=[
        primary_btn(P, _("New task"), lambda e: task_form(app), ft.Icons.ADD_ROUNDED)]), body)
