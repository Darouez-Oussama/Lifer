"""Weekly review screen: the week's scores, goals, habits and credits, and the next-week checklist."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from ... import coach
from ...planner import fmt_min
from .. import charts
from ..components import bar, card, icon_btn, kpi, muted, pill, primary_btn, reveal, section
from ...i18n import _, dt


def view(app) -> ft.Control:
    P, db = app.P, app.db
    today = date.today()
    this_week = coach.week_start(today)
    ws: date = app.state.get("review_week") or coach.review_due(db) or (
        this_week if today.weekday() == 6 else this_week - timedelta(days=7))
    ws = min(ws, this_week)
    rv = coach.week_review(db, ws)
    can_complete = today >= ws + timedelta(days=6) and not rv["done"]

    def go(delta):
        app.state["review_week"] = min(this_week, ws + timedelta(days=7 * delta))
        app.refresh(animate=True)

    def complete(e):
        n = coach.complete_review(db, ws)
        app.refresh()
        if n:
            app.celebrate(_('+{0} credits', n), _("Weekly review done. Have a great week!"), ft.Icons.AUTO_GRAPH_ROUNDED)

    nav = ft.Row([
        icon_btn(P, ft.Icons.CHEVRON_LEFT_ROUNDED, lambda e: go(-1), _("Previous week")),
        ft.Text('{0} – {1}'.format(dt(ws, '%b %d'), dt(rv['end'], '%b %d')), size=14, weight=ft.FontWeight.W_600, color=P.text),
        icon_btn(P, ft.Icons.CHEVRON_RIGHT_ROUNDED, lambda e: go(1), _("Next week")) if ws < this_week else
        ft.Container(width=40),
    ], spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    header = app.header(_("Weekly review"), _("Look back for two minutes, then plan the next week."), [nav])

    worked, planned = rv["worked"], rv["planned"]
    avg = rv["avg_score"]
    best = rv["best"]
    kpis = ft.ResponsiveRow([
        reveal(kpi(P, ft.Icons.TIMER_ROUNDED, P.accent, _("Worked"), fmt_min(worked),
                   _('of {0} planned', fmt_min(planned)) if planned else _("nothing planned"), col={"xs": 6, "xl": 3},
                   compact=app.mobile), 0),
        reveal(kpi(P, ft.Icons.SPEED_ROUNDED, P.info, _("Average score"), str(avg) if avg is not None else "—",
                   _('best: {0} ({1})', dt(best['day'], '%A'), best['score']) if best else _("no scored day"), col={"xs": 6, "xl": 3},
                   compact=app.mobile), 1),
        reveal(kpi(P, ft.Icons.TASK_ALT_ROUNDED, P.good, _("Tasks finished"), str(rv["tasks_finished"]), "",
                   col={"xs": 6, "xl": 3}, compact=app.mobile), 2),
        reveal(kpi(P, ft.Icons.REDEEM_ROUNDED, P.warn, _("Credits"), f"+{rv['earned']}",
                   _('{0} spent', rv['spent']) if rv["spent"] else _("none spent"), col={"xs": 6, "xl": 3},
                   compact=app.mobile), 3),
    ], spacing=14, run_spacing=14)

    days = rv["days"]
    chart = card(P, ft.Column([
        section(P, _("Day by day"), icon=ft.Icons.BAR_CHART_ROUNDED),
        charts.legend(P, [(_("Planned"), P.soft(P.muted, 0.5)), (_("Worked"), P.accent)]),
        charts.column_chart(P, [dt(d["day"], "%a") for d in days], [
            {"name": _("Planned"), "color": P.muted, "values": [d["planned"] for d in days], "outline": True},
            {"name": _("Worked"), "color": P.accent, "values": [d["worked"] for d in days]},
        ], height=150),
        ft.Row([ft.Container(ft.Column([
            muted(P, dt(d["day"], "%a"), 11),
            ft.Text(_("off") if d.get("exception") else ("–" if d["score"] in (None, -1) else str(d["score"])),
                    size=14, weight=ft.FontWeight.W_700,
                    color=P.info if d.get("exception") else P.text)],
            spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True), expand=True)
            for d in days]),
    ], spacing=10), hover=False)

    goal_rows = []
    for g in rv["goals"][:8]:
        t = g["task"]
        goal_rows.append(ft.Column([
            ft.Row([ft.Container(width=10, height=10, border_radius=3, bgcolor=P.c(t.color)),
                    ft.Text(t.title, size=13.5, color=P.text, expand=True, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    muted(P, fmt_min(g["minutes"]), 12.5)] +
                   ([pill(P, _('{0} finished', g['finished']), P.good, ft.Icons.TASK_ALT_ROUNDED)] if g["finished"] else []),
                   spacing=10),
            ft.Container(bar(P, t.progress, P.c(t.color), 4)),
        ], spacing=4))
    goals = card(P, ft.Column([section(P, _("Grand tasks this week"), icon=ft.Icons.FLAG_ROUNDED)] +
                              (goal_rows or [muted(P, _("No goal worked on."), 12.5)]), spacing=12), hover=False)

    hab_rows = [ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED if h["done"] >= h["target"] else
                                ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED, size=18,
                                color=P.good if h["done"] >= h["target"] else P.muted),
                        ft.Text(h["title"], size=13, color=P.text, expand=True),
                        muted(P, f"{h['done']}/{h['target']}", 12.5)], spacing=10) for h in rv["habits"]]
    habits_card = card(P, ft.Column([section(P, _("Habits"), icon=ft.Icons.REPEAT_ROUNDED)] +
                                    (hab_rows or [muted(P, _("No habits yet."), 12.5)]), spacing=10), hover=False)

    nxt_ok = rv["next_week_locked"]
    steps = card(P, ft.Column([
        section(P, _("Plan next week"), icon=ft.Icons.EVENT_NOTE_ROUNDED),
        ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED if nxt_ok else ft.Icons.ERROR_OUTLINE_ROUNDED,
                        color=P.good if nxt_ok else P.warn, size=18),
                ft.Text(_("Next week's sessions are locked") if nxt_ok else _("Next week isn't fully locked yet"),
                        size=13, color=P.text, expand=True),
                ft.TextButton(_("Schedule"), on_click=lambda e: app.navigate("schedule"))], spacing=10),
        ft.Row([ft.Icon(ft.Icons.FLAG_ROUNDED, color=P.accent, size=18),
                ft.Text(_("Check your deadlines and adjust what's at risk"), size=13, color=P.text, expand=True),
                ft.TextButton(_("Grand tasks"), on_click=lambda e: app.navigate("tasks"))], spacing=10),
        ft.Row([ft.Icon(ft.Icons.INBOX_ROUNDED, color=P.accent2, size=18),
                ft.Text(_("Empty your inbox"), size=13, color=P.text, expand=True),
                ft.TextButton(_("Inbox"), on_click=lambda e: app.navigate("inbox"))], spacing=10),
        ft.Divider(height=8, color=P.border),
        (pill(P, _("Review done — +15 credits earned"), P.good, ft.Icons.VERIFIED_ROUNDED) if rv["done"] else
         primary_btn(P, _("Complete review (+15 credits)"), complete, ft.Icons.CHECK_ROUNDED, color=P.good)
         if can_complete else muted(P, _("You can complete this review from Sunday."), 12.5)),
    ], spacing=10), hover=False)

    body = ft.ResponsiveRow([
        ft.Column([reveal(chart, 4), reveal(goals, 5)], spacing=16, col={"xs": 12, "lg": 7}),
        ft.Column([reveal(steps, 6), reveal(habits_card, 7)], spacing=16, col={"xs": 12, "lg": 5}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)
    return app.scaffold(header, [kpis, body])
