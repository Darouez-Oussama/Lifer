"""Locked work schedule: weekly sessions for a period of at least one week."""
from __future__ import annotations

from datetime import date, time, timedelta

import flet as ft

from ... import coach, tracking
from ...db import s2d
from ...planner import fmt_min, time_of
from ..components import (card, date_button, empty, field, fmt_date, ghost_btn, icon_btn, muted, pill, primary_btn,
                          reveal, section)
from ..features import exception_dialog, schedule_banner
from ...i18n import _, N_, dt, day_name, plural, arrow


TEMPLATE_NAMES = [N_("Student / office"), N_("Evenings"), N_("Early bird"), N_("Clear")]  # for the catalogs
TEMPLATES = {
    "Student / office": {i: [[9 * 60, 12 * 60, N_("Morning")], [14 * 60, 17 * 60, N_("Afternoon")]] for i in range(5)},
    "Evenings": {i: [[19 * 60, 22 * 60, N_("Evening")]] for i in range(5)} | {5: [[10 * 60, 13 * 60, N_("Weekend")]]},
    "Early bird": {i: [[6 * 60, 8 * 60, N_("Early")], [18 * 60, 20 * 60, N_("Evening")]] for i in range(6)},
}


def week_board(P, slots_by_wd: dict, height=260, compact=False) -> ft.Control:
    allv = [v for lst in slots_by_wd.values() for s in lst for v in (s[0], s[1])]
    lo = (min(allv) // 60) * 60 if allv else 8 * 60
    hi = ((max(allv) + 59) // 60) * 60 if allv else 18 * 60
    span = max(60, hi - lo)
    cols = []
    for wd in range(7):
        blocks = []
        for s in slots_by_wd.get(wd, []):
            a, b, lbl = s[0], s[1], s[2] if len(s) > 2 else ""
            if b <= a:
                continue
            blocks.append(ft.Container(
                ft.Column([ft.Text(time_of(a), size=10, color="#ffffff", weight=ft.FontWeight.W_600, no_wrap=True),
                           ft.Text(arrow() + " " + time_of(b), size=9.5, color="#ffffff", no_wrap=True),
                           ft.Text(lbl, size=9.5, color=ft.Colors.with_opacity(0.8, "#ffffff"), no_wrap=True)]
                          if not compact else [], spacing=0, tight=True),
                top=height * (a - lo) / span, left=0, right=0, height=max(8, height * (b - a) / span - 2),
                padding=4, border_radius=6,
                gradient=ft.LinearGradient(begin=ft.Alignment.TOP_CENTER, end=ft.Alignment.BOTTOM_CENTER,
                                           colors=[P.accent, P.accent2]),
                tooltip=f"{day_name(wd)} {time_of(a)}–{time_of(b)} {lbl}"))
        total = sum(max(0, s[1] - s[0]) for s in slots_by_wd.get(wd, []))
        cols.append(ft.Column([
            ft.Text(day_name(wd, True), size=12, color=P.text, weight=ft.FontWeight.W_600),
            muted(P, fmt_min(total) if total else _("off"), 10.5),
            ft.Container(ft.Stack(blocks, height=height), height=height, bgcolor=P.surface2, border_radius=8),
        ], spacing=4, expand=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER))
    hours = list(range(lo // 60, hi // 60 + 1))
    step = 1 if len(hours) <= 8 else 2
    axis = ft.Container(ft.Stack([
        ft.Container(muted(P, f"{h:02d}:00", 9.5), top=8 + height * (h * 60 - lo) / span - 6, right=0)
        for i, h in enumerate(hours) if i % step == 0], height=height + 16), width=38, height=height + 16,
        margin=ft.Margin.only(top=30))
    return ft.Row([axis] + cols, spacing=6, vertical_alignment=ft.CrossAxisAlignment.START)


def view(app) -> ft.Control:
    if app.state.get("sched_edit"):
        return editor(app)
    P, db = app.P, app.db
    today = date.today()
    plans = tracking.schedule_plans(db)
    current = next(((p, s) for p, s in plans if s2d(p["start_date"]) <= today <= s2d(p["end_date"])), None)
    upcoming = [(p, s) for p, s in plans if s2d(p["start_date"]) > today]
    past = [(p, s) for p, s in plans if s2d(p["end_date"]) < today]

    def to_map(slots):
        m = {}
        for s in slots:
            m.setdefault(s["weekday"], []).append([s["start_min"], s["end_min"], s["label"]])
        return m

    def start_editor(e=None):
        last = plans[0][1] if plans else None
        app.state["sched_edit"] = {
            "start": tracking.next_plan_start(db), "weeks": 1,
            "slots": to_map(last) if last else {k: [[x0, x1, _(lb)] for x0, x1, lb in v] for k, v in
                                                TEMPLATES["Student / office"].items()},
            "note": "",
        }
        app.refresh(animate=True)

    def edit_queued(p, s):
        start, end = s2d(p["start_date"]), s2d(p["end_date"])
        app.state["sched_edit"] = {"pid": p["id"], "start": start, "weeks": ((end - start).days + 1) // 7,
                                   "slots": to_map(s), "note": p["note"]}
        app.refresh(animate=True)

    def delete_queued(p):
        def go():
            try:
                tracking.delete_schedule(db, p["id"])
            except Exception as ex:
                app.toast(str(ex), "bad")
                return
            app.refresh()
            app.toast(_("Queued schedule deleted"), "info")
        app.confirm(_("Delete this queued schedule?"),
                    _('{0} → {1}. It has not started yet, so it can still be removed.',
                      fmt_date(s2d(p['start_date']), True), fmt_date(s2d(p['end_date']), True)), go, _("Delete"))

    blocks = []
    if current:
        p, s = current
        end = s2d(p["end_date"])
        weekly = sum(x["end_min"] - x["start_min"] for x in s)
        blocks.append(reveal(card(P, ft.Column([
            ft.Row([ft.Icon(ft.Icons.LOCK_ROUNDED, color=P.good),
                    ft.Text(_("Current schedule"), size=17, weight=ft.FontWeight.W_700, color=P.text, expand=True),
                    pill(P, _('locked until {0}', fmt_date(end)), P.good, ft.Icons.VERIFIED_ROUNDED)], spacing=10),
            ft.Row([pill(P, f"{fmt_date(s2d(p['start_date']))} {arrow()} {fmt_date(end)}", P.accent, ft.Icons.DATE_RANGE_ROUNDED),
                    pill(P, _('{0} per week', fmt_min(weekly)), P.info, ft.Icons.SCHEDULE_ROUNDED),
                    pill(P, _('ends in {0} days', (end - today).days + 1), P.muted, ft.Icons.HOURGLASS_BOTTOM_ROUNDED)],
                   spacing=6, wrap=True),
            muted(P, p["note"], 13) if p["note"] else ft.Container(),
            week_board(P, to_map(s), 280 if not app.mobile else 200, compact=app.mobile),
        ], spacing=14), padding=20, hover=False), 0))
    else:
        blocks.append(reveal(card(P, empty(
            P, ft.Icons.LOCK_CLOCK_ROUNDED, _("No locked schedule right now"),
            _("Define the start and end time of each work session for at least one week. Once it starts it cannot be "
            "modified — that is the deal you make with yourself. Your daily plans and reports use it."),
            primary_btn(P, _("Create schedule"), start_editor, ft.Icons.ADD_ROUNDED) if not upcoming else None),
            hover=False), 0))

    for i, (p, s) in enumerate(upcoming):
        blocks.append(reveal(card(P, ft.Column([
            ft.Row([ft.Icon(ft.Icons.UPCOMING_ROUNDED, color=P.accent),
                    ft.Text(_('Queued: {0} → {1}', fmt_date(s2d(p['start_date'])), fmt_date(s2d(p['end_date']))), size=15,
                            weight=ft.FontWeight.W_600, color=P.text, expand=True),
                    pill(P, _('locks on {0}', fmt_date(s2d(p['start_date']))), P.warn, ft.Icons.LOCK_OPEN_ROUNDED),
                    icon_btn(P, ft.Icons.EDIT_ROUNDED, lambda e, p=p, s=s: edit_queued(p, s), _("Edit"), size=18),
                    icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e, p=p: delete_queued(p), _("Delete"),
                             size=18)]),
            week_board(P, to_map(s), 160, compact=True),
        ], spacing=12), hover=False), i + 1))

    if past:
        hist = [ft.Row([ft.Icon(ft.Icons.HISTORY_ROUNDED, size=16, color=P.muted),
                        ft.Text(f"{fmt_date(s2d(p['start_date']), True)} {arrow()} {fmt_date(s2d(p['end_date']), True)}",
                                size=13, color=P.text, expand=True),
                        muted(P, _('{0}/week', fmt_min(sum(x['end_min'] - x['start_min'] for x in s))), 12.5)])
                for p, s in past[:12]]
        blocks.append(reveal(card(P, ft.Column([section(P, _("Past schedules"))] + hist, spacing=10), hover=False), 5))

    # exception days
    exc = coach.list_exceptions(db, today)
    lim = coach.exception_limit(db)
    used = coach.exceptions_used(db, today)

    def cancel_exc(d):
        try:
            coach.remove_exception(db, d)
        except ValueError as ex:
            app.toast(str(ex), "warn")
            return
        app.refresh()
        app.toast(_('{0} is a normal work day again', dt(d, '%a %b %d')), "info")

    exc_rows = []
    for x in exc:
        d = s2d(x["day"])
        lab, ic = coach.EXCEPTION_KINDS.get(x["kind"], coach.EXCEPTION_KINDS["other"])
        lab = _(lab)
        exc_rows.append(ft.Row([ft.Icon(getattr(ft.Icons, ic), size=18, color=P.info),
                                ft.Text('{0} · {1}'.format(dt(d, '%a %b %d'), lab) + (f" — {x['note']}" if x["note"] else ""), size=13,
                                        color=P.text, expand=True),
                                icon_btn(P, ft.Icons.CLOSE_ROUNDED, lambda e, d=d: cancel_exc(d), _("Cancel"), size=16)],
                               spacing=10))
    blocks.insert(1, reveal(card(P, ft.Column([
        section(P, _("Exception days"), icon=ft.Icons.EVENT_BUSY_ROUNDED,
                action=ft.TextButton(_("Take one"), icon=ft.Icons.ADD_ROUNDED, on_click=lambda e: exception_dialog(app))),
        muted(P, _('Sick, holiday or exam: no sessions, not scored, streak kept. {0} of {1} used this month.', used, lim),
              12.5),
    ] + exc_rows, spacing=10), hover=False), 1))
    warn = schedule_banner(app, with_action=False)
    if warn:
        blocks.insert(0, reveal(warn, 0))

    nxt = tracking.next_plan_start(db)
    header = app.header(_("Work schedule"), _("Your committed work sessions. Locked once they start (minimum one week)."), [
        primary_btn(P, _('Plan from {0}', fmt_date(nxt)), start_editor, ft.Icons.ADD_ROUNDED)])
    rules = card(P, ft.Column([
        section(P, _("How it works"), icon=ft.Icons.INFO_OUTLINE_ROUNDED),
        *[ft.Row([ft.Icon(ic, size=16, color=P.accent), ft.Text(t, size=13, color=P.text, expand=True)], spacing=10,
                 vertical_alignment=ft.CrossAxisAlignment.START) for ic, t in [
            (ft.Icons.LOCK_ROUNDED, _("A schedule covers 1+ full weeks. You can fix a queued one until it starts; "
                                    "from its first day on it can never be edited or deleted.")),
            (ft.Icons.QUEUE_ROUNDED, _("You can queue the next period only after the current one; it starts the day "
                                     "after the last one ends.")),
            (ft.Icons.AUTO_AWESOME_ROUNDED, _("Session length per day = the time the planner distributes over your tasks.")),
            (ft.Icons.FACT_CHECK_ROUNDED, _("Each day you are scored on attendance (checked in during sessions), "
                                          "punctuality (started within 10 min) and plan completion.")),
        ]]], spacing=10), hover=False)
    return app.scaffold(header, blocks + [reveal(rules, 6)])


def editor(app) -> ft.Control:
    P, db = app.P, app.db
    ed = app.state["sched_edit"]
    slots: dict = ed["slots"]
    pid = ed.get("pid")
    min_start = date.today() if pid else tracking.next_plan_start(db)
    preview_holder = ft.Container()
    total_txt = ft.Text("", size=14, weight=ft.FontWeight.W_700, color=P.text)
    err = ft.Text("", color=P.bad, size=13)

    def redraw_preview():
        preview_holder.content = week_board(P, slots, 220 if not app.mobile else 160, compact=app.mobile)
        weekly = sum(max(0, s[1] - s[0]) for lst in slots.values() for s in lst)
        total_txt.value = _('{0} per week · {1} in total', fmt_min(weekly), fmt_min(weekly * ed['weeks']))

    def full_refresh():
        app.refresh()

    def time_chip(wd, idx, which):
        v = slots[wd][idx][which]

        def picked(e):
            t = e.control.value
            if t is None:
                return
            slots[wd][idx][which] = t.hour * 60 + t.minute
            full_refresh()

        def open_(e):
            app.page.show_dialog(ft.TimePicker(value=time(min(23, v // 60), v % 60), on_change=picked,
                                               hour_format=ft.TimePickerHourFormat.H24,
                                               help_text=_("Start") if which == 0 else _("End")))

        return ft.Container(ft.Row([ft.Icon(ft.Icons.SCHEDULE_ROUNDED, size=14, color=P.muted),
                                    ft.Text(time_of(v), size=14, color=P.text, weight=ft.FontWeight.W_600)],
                                   spacing=6, tight=True),
                            padding=ft.Padding.symmetric(horizontal=12, vertical=9), bgcolor=P.surface2,
                            border_radius=10, border=ft.Border.all(1, P.border), on_click=open_)

    def add_slot(wd):
        lst = slots.setdefault(wd, [])
        if lst:
            a = min(23 * 60, lst[-1][1] + 60)
            lst.append([a, min(24 * 60, a + 120), ""])
        else:
            lst.append([9 * 60, 11 * 60, ""])
        full_refresh()

    def del_slot(wd, i):
        slots[wd].pop(i)
        full_refresh()

    def copy_monday(e):
        for wd in range(1, 5):
            slots[wd] = [list(s) for s in slots.get(0, [])]
        full_refresh()

    def use_template(name):
        if name == "Clear":
            slots.clear()
        else:
            slots.clear()
            slots.update({k: [[a, b, _(lbl)] for a, b, lbl in v] for k, v in TEMPLATES[name].items()})
        full_refresh()

    day_rows = []
    for wd in range(7):
        lst = slots.get(wd, [])
        slot_ctrls = []
        for i, s in enumerate(lst):
            lab = field(P, _("Label"), s[2] if len(s) > 2 else "", width=140, dense=True)
            lab.on_change = lambda e, wd=wd, i=i: slots[wd][i].__setitem__(2, e.control.value)
            bad = s[1] <= s[0]
            slot_ctrls.append(ft.Row([
                time_chip(wd, i, 0), muted(P, arrow(), 14), time_chip(wd, i, 1),
                ft.Container(lab, visible=not app.mobile),
                pill(P, fmt_min(max(0, s[1] - s[0])) if not bad else "invalid", P.bad if bad else P.muted),
                icon_btn(P, ft.Icons.CLOSE_ROUNDED, lambda e, wd=wd, i=i: del_slot(wd, i), _("Remove"), size=18),
            ], spacing=8, wrap=True))
        day_label = ft.Column([ft.Text(day_name(wd), size=14, weight=ft.FontWeight.W_600, color=P.text),
                               muted(P, fmt_min(sum(max(0, s[1] - s[0]) for s in lst)) if lst else _("day off"), 12)],
                              width=110, spacing=2)
        day_slots = ft.Column(slot_ctrls + [ft.TextButton(_("Add session"), icon=ft.Icons.ADD_ROUNDED,
                                                          on_click=lambda e, wd=wd: add_slot(wd))], spacing=8,
                              expand=not app.mobile)
        day_rows.append(ft.Container(
            ft.Column([day_label, day_slots], spacing=6) if app.mobile else
            ft.Row([day_label, day_slots], vertical_alignment=ft.CrossAxisAlignment.START),
            padding=ft.Padding.symmetric(vertical=10),
            border=ft.Border.only(bottom=ft.BorderSide(1, P.border))))

    def set_start(d):
        ed["start"] = d

    def set_weeks(e):
        ed["weeks"] = int(e.control.value)
        redraw_preview()
        total_txt.update()

    note = field(P, _("Note (optional) — e.g. 'Exam period'"), ed.get("note", ""))
    note.on_change = lambda e: ed.update(note=e.control.value)

    def lock(e):
        flat = [(wd, s[0], s[1], s[2] if len(s) > 2 else "") for wd, lst in slots.items() for s in lst]
        if not flat:
            err.value = _("Add at least one session.")
            err.update()
            return
        if any(b <= a for _w, a, b, _l in flat):
            err.value = _("A session ends before it starts.")
            err.update()
            return
        if ed["start"] < min_start:
            err.value = _('Start must be on or after {0}.', fmt_date(min_start, True))
            err.update()
            return
        end = ed["start"] + timedelta(days=7 * ed["weeks"] - 1)

        def go():
            try:
                if pid:
                    tracking.update_schedule(db, pid, ed["start"], ed["weeks"], flat, ed.get("note", ""))
                else:
                    tracking.create_schedule(db, ed["start"], ed["weeks"], flat, ed.get("note", ""))
            except Exception as ex:
                app.toast(str(ex), "bad")
                return
            app.state["sched_edit"] = None
            app.refresh(animate=True)
            app.celebrate(_("Schedule locked"), f"{fmt_date(ed['start'])} → {fmt_date(end)}", ft.Icons.LOCK_ROUNDED)

        if ed["start"] > date.today():
            msg = _('From {0} to {1} — {2}.\n\nYou can still change it until {0}. From that day on, these sessions CANNOT be modified or deleted. You will be evaluated against them every day.', fmt_date(ed['start'], True), fmt_date(end, True), total_txt.value)
        else:
            msg = _('From {0} to {1} — {2}.\n\nOnce locked, these sessions CANNOT be modified or deleted. You will be evaluated against them every day.', fmt_date(ed['start'], True), fmt_date(end, True), total_txt.value)
        app.confirm(_("Lock this schedule?"), msg, go, _("Lock it"))

    redraw_preview()
    weeks_dd = ft.Dropdown(label=_("Duration"), value=str(ed["weeks"]), width=170, border_radius=10, filled=True,
                           fill_color=P.surface2, border_color=P.border,
                           options=[ft.DropdownOption(key=str(i), text=plural(i, '{0} week', '{0} weeks'))
                                    for i in range(1, 13)], on_select=set_weeks)
    period = card(P, ft.Column([
        section(P, _("Period"), icon=ft.Icons.DATE_RANGE_ROUNDED),
        ft.Row([date_button(P, app.page, _("Starts on"), ed["start"], set_start, first=min_start), weeks_dd],
               spacing=12),
        note,
        ft.Row([muted(P, _("Templates:"), 12.5)] + [
            ft.TextButton(_(n), on_click=lambda e, n=n: use_template(n)) for n in list(TEMPLATES) + ["Clear"]
        ], wrap=True, spacing=0),
    ], spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH), hover=False)
    days_card = card(P, ft.Column([
        section(P, _("Sessions per weekday"), icon=ft.Icons.VIEW_WEEK_ROUNDED,
                action=ft.TextButton(_("Copy Monday → Tue–Fri"), icon=ft.Icons.CONTENT_COPY_ROUNDED,
                                     on_click=copy_monday)),
    ] + day_rows, spacing=4), hover=False)
    preview = card(P, ft.Column([section(P, _("Preview"), icon=ft.Icons.PREVIEW_ROUNDED), total_txt, preview_holder],
                                spacing=12), hover=False)

    def cancel(e):
        app.state["sched_edit"] = None
        app.refresh(animate=True)

    header = app.header(_("Edit queued schedule") if pid else _("New schedule period"),
                        _("Define your sessions, then lock them."), [
        ghost_btn(P, _("Cancel"), cancel),
        primary_btn(P, _("Lock schedule"), lock, ft.Icons.LOCK_ROUNDED),
    ], back=cancel)
    return app.scaffold(header, [err, ft.ResponsiveRow([
        ft.Column([reveal(period, 0), reveal(days_card, 1)], spacing=16, col={"xs": 12, "lg": 7}),
        ft.Column([reveal(preview, 2)], col={"xs": 12, "lg": 5}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)])
