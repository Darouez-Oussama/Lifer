"""Dashboard screen: today's numbers, focus, grand tasks with health, insights, habits, deadlines and the last 7 days."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import flet as ft

from ... import planner, stats, tracking
from ...planner import fmt_min
from ...tasks import Tree
from .. import charts
from ..components import (bar, card, empty, fmt_date, health_pill, kpi, muted, primary_btn, rel_day, reveal, ring,
                          section)
from ..dialogs import log_dialog, task_dialog
from ..features import (capture_button, estimate_card, exception_banner, focus_button, focus_strip, habits_mini,
                        review_banner, savings_card, schedule_banner)
from ...i18n import _, dt, arrow


def greeting() -> str:
    h = datetime.now().hour
    return _("Good morning") if h < 12 else (_("Good afternoon") if h < 18 else _("Good evening"))


def view(app) -> ft.Control:
    P, db = app.P, app.db
    tree = Tree(db)
    proj = planner.project(db, tree)
    today = date.today()
    plan = planner.ensure_plan(db, today, tree)
    logged_today = {r["task_id"]: r["m"] for r in db.q(
        "SELECT task_id, SUM(minutes) m FROM work_logs WHERE day=? GROUP BY task_id", (today.isoformat(),))}
    planned_total = sum(plan.values())
    worked_total = sum(logged_today.values())
    k = stats.kpis(db)
    bal = tracking.balance(db)
    name = db.get_setting("user_name")

    # ---------------- KPI row
    delta = k["this_week"] - k["last_week_same"]
    kpis = ft.ResponsiveRow([
        reveal(kpi(P, ft.Icons.TODAY_ROUNDED, P.accent, _("Worked today"), fmt_min(worked_total),
                   _('of {0} planned', fmt_min(planned_total)), col={"xs": 6, "xl": 3}, compact=app.mobile,
                   trailing=ring(P, worked_total / planned_total if planned_total else 0, 46, P.accent, 5)), 0),
        reveal(kpi(P, ft.Icons.SCHEDULE_ROUNDED, P.info, _("This week"), fmt_min(k["this_week"]),
                   (_('{0}{1} vs last week', '+' if delta >= 0 else '−', fmt_min(abs(delta))) if k["last_week_same"] or
                    k["this_week"] else _("no work logged yet")), col={"xs": 6, "xl": 3}, compact=app.mobile,
                   sub_color=(P.good if delta > 0 else P.warn if delta < 0 else None)
                   if k["last_week_same"] or k["this_week"] else None), 1),
        reveal(kpi(P, ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED, P.warn, _("Streak"), _('{0} days', k['streak']),
                   _('avg score {0}', k['avg_score']) if k["avg_score"] is not None else _("days scoring 75+"),
                   col={"xs": 6, "xl": 3}, compact=app.mobile), 2),
        reveal(kpi(P, ft.Icons.REDEEM_ROUNDED, P.good, _("Reward credits"), str(bal), _("1 credit = 1 min of fun"),
                   col={"xs": 6, "xl": 3}, compact=app.mobile), 3),
    ], spacing=14, run_spacing=14)

    # ---------------- today's focus
    focus_rows = []
    for tid, m in sorted(plan.items(), key=lambda x: -x[1])[:5]:
        t = tree.get(tid)
        if not t:
            continue
        w = logged_today.get(tid, 0)
        done_part = w >= m or t.done
        focus_rows.append(ft.Container(ft.Row([
            ft.Container(width=4, height=36, bgcolor=P.c(t.color), border_radius=2),
            ft.Column([
                ft.Text(t.title, size=14, weight=ft.FontWeight.W_600, color=P.text, max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS),
                muted(P, " › ".join(t.path) or _("Grand task"), 12, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ], spacing=1, expand=True, tight=True),
            ft.Column([ft.Text(f"{fmt_min(w)} / {fmt_min(m)}", size=12.5, color=P.text, weight=ft.FontWeight.W_600),
                       ft.Container(bar(P, 1 if t.done else (w / m if m else 0), P.good if done_part else P.c(t.color), 5), width=90)],
                      spacing=4, horizontal_alignment=ft.CrossAxisAlignment.END, tight=True),
            focus_button(app, tid, 20) if not t.done else ft.Container(width=40),
            ft.IconButton(icon=ft.Icons.CHECK_CIRCLE_ROUNDED if done_part else ft.Icons.CHECK_CIRCLE_OUTLINE_ROUNDED,
                          icon_color=P.good, tooltip=_("Log work / done"),
                          on_click=lambda e, tid=tid: log_dialog(app, tid)),
        ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(vertical=6)))
    if not focus_rows:
        cap = proj.capacity.cap(today)
        msg = _("No work session scheduled today — enjoy the rest.") if cap == 0 else _("Nothing planned for today.")
        focus_rows = [empty(P, ft.Icons.SELF_IMPROVEMENT_ROUNDED, msg,
                            _("Add grand tasks and the planner fills your day automatically."))]
    focus = reveal(card(P, ft.Column([
        section(P, _("Today's focus"), icon=ft.Icons.CENTER_FOCUS_STRONG_ROUNDED,
                action=ft.TextButton(_("Open Today"), icon=ft.Icons.ARROW_FORWARD_ROUNDED,
                                     on_click=lambda e: app.navigate("today"))),
        ft.Column(focus_rows, spacing=2),
    ], spacing=10)), 4)

    # ---------------- grand tasks
    goal_rows = []
    for r in tree.roots:
        state, slack = proj.health(r)
        f = proj.finish_of(r)
        sub = f"{fmt_date(r.start)} {arrow()} {fmt_date(r.due)}"
        if state == "on_track" and slack > 0:
            sub += _('  ·  {0}d ahead', slack)
        elif state == "at_risk" and f:
            sub += _('  ·  ends {0}', fmt_date(f))
        goal_rows.append(ft.Container(ft.Column([
            ft.Row([ft.Container(width=10, height=10, bgcolor=P.c(r.color), border_radius=3),
                    ft.Text(r.title, size=14, weight=ft.FontWeight.W_600, color=P.text, expand=True, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    health_pill(P, state)], spacing=10),
            ft.Row([ft.Container(bar(P, r.progress, P.c(r.color), 7), expand=True),
                    ft.Text(f"{round(r.progress * 100)}%", size=12.5, color=P.text, weight=ft.FontWeight.W_600,
                            width=40, text_align=ft.TextAlign.RIGHT)], spacing=10),
            muted(P, sub, 12),
        ], spacing=6), padding=ft.Padding.symmetric(vertical=6), on_click=lambda e, rid=r.id: _open_goal(app, rid),
            border_radius=8))
    goals = reveal(card(P, ft.Column([
        section(P, _("Grand tasks"), icon=ft.Icons.FLAG_ROUNDED,
                action=ft.TextButton(_("New"), icon=ft.Icons.ADD_ROUNDED, on_click=lambda e: task_dialog(app))),
        ft.Column(goal_rows, spacing=8) if goal_rows else empty(
            P, ft.Icons.FLAG_ROUNDED, _("No grand tasks yet"), _("A grand task has a start and a deadline; "
            "split it into sub tasks and Lifer plans your days."),
            primary_btn(P, _("Create grand task"), lambda e: task_dialog(app), ft.Icons.ADD_ROUNDED)),
    ], spacing=10)), 5)

    # ---------------- insights
    ins = stats.insights(db, tree, proj)
    color_of = {"good": P.good, "warn": P.warn, "bad": P.bad, "info": P.info}
    ins_rows = [ft.Container(ft.Row([
        ft.Icon(getattr(ft.Icons, icon, ft.Icons.INFO_ROUNDED), color=color_of[kind], size=20),
        ft.Text(text, size=13, color=P.text, expand=True),
    ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START),
        padding=12, border_radius=10, bgcolor=P.soft(color_of[kind], 0.08),
        border=ft.Border.only(left=ft.BorderSide(3, color_of[kind]))) for kind, icon, text in ins[:6]]
    insights = reveal(card(P, ft.Column([
        section(P, _("Smart insights"), icon=ft.Icons.AUTO_AWESOME_ROUNDED),
        ft.Column(ins_rows or [muted(P, _("All good — nothing to flag."))], spacing=8),
    ], spacing=10)), 6)

    # ---------------- upcoming deadlines
    upcoming = []
    for r in tree.roots:
        for t in r.walk():
            if not t.done and t.due and today <= t.due <= today + timedelta(days=14) and (t.is_root or t.is_leaf):
                upcoming.append(t)
    overdue = [t for r in tree.roots for t in r.walk() if not t.done and t.due and t.due < today and t.is_leaf]
    upcoming.sort(key=lambda t: t.due)
    up_rows = []
    for t in (overdue[:3] + upcoming[:7]):
        late = t.due < today
        up_rows.append(ft.Row([
            ft.Container(ft.Column([ft.Text(t.due.strftime("%d"), size=15, weight=ft.FontWeight.W_700,
                                            color=P.bad if late else P.text),
                                    ft.Text(dt(t.due, "%b").upper(), size=9.5, color=P.muted)],
                                   spacing=-2, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
                         width=42, height=42, border_radius=10, bgcolor=P.surface2, alignment=ft.Alignment.CENTER),
            ft.Column([ft.Text(t.title, size=13.5, color=P.text, weight=ft.FontWeight.W_500, max_lines=1,
                               overflow=ft.TextOverflow.ELLIPSIS),
                       muted(P, (t.root.title if not t.is_root else _("Grand task deadline")) + " · " + rel_day(t.due),
                             11.5, max_lines=1)], spacing=1, expand=True, tight=True),
            ft.Container(width=8, height=8, border_radius=4, bgcolor=P.c(t.color)),
        ], spacing=12))
    deadlines = reveal(card(P, ft.Column([
        section(P, _("Upcoming deadlines"), icon=ft.Icons.EVENT_ROUNDED,
                action=ft.TextButton(_("Calendar"), on_click=lambda e: app.navigate("calendar"))),
        ft.Column(up_rows or [muted(P, _("No deadline in the next two weeks."))], spacing=10),
    ], spacing=12)), 7)

    # ---------------- week chart
    series = stats.daily_series(db, 7)
    week_chart = reveal(card(P, ft.Column([
        section(P, _("Last 7 days"), icon=ft.Icons.BAR_CHART_ROUNDED),
        charts.legend(P, [(_("Planned"), P.soft(P.muted, 0.5)), (_("Worked"), P.accent)]),
        charts.column_chart(P, [dt(d["day"], "%a") for d in series], [
            {"name": _("Planned"), "color": P.muted, "values": [d["planned"] for d in series], "outline": True},
            {"name": _("Worked"), "color": P.accent, "values": [d["worked"] for d in series]},
        ], height=130),
    ], spacing=12)), 8)

    sub = '{0}  ·  '.format(dt(today, '%A, %B %d')) + (
        _('{0} planned today', fmt_min(planned_total)) if planned_total else _("free day"))
    header = app.header((_("{0}, {1}", greeting(), name) if name else greeting()), sub, [
        *([] if app.mobile else [capture_button(app)]),  # phones have the floating capture button
        primary_btn(P, _("New grand task"), lambda e: task_dialog(app), ft.Icons.ADD_ROUNDED),
    ])
    hab = habits_mini(app)
    saving = savings_card(app)
    side = [insights] + ([reveal(hab, 6)] if hab else []) + ([reveal(saving, 7)] if saving else []) + [deadlines]
    body = ft.ResponsiveRow([
        ft.Column([focus, goals, week_chart], spacing=16, col={"xs": 12, "lg": 7}),
        ft.Column(side, spacing=16, col={"xs": 12, "lg": 5}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)
    reminder = app.today_banner(compact=True)
    banners = [b for b in (exception_banner(app), focus_strip(app), review_banner(app), reminder,
                           schedule_banner(app), estimate_card(app, tree)) if b]
    return app.scaffold(header, [reveal(b, 0) for b in banners] + [kpis, body])


def _open_goal(app, rid):
    app.state.update(goal=rid, goal_open=True)
    app.navigate("tasks")
