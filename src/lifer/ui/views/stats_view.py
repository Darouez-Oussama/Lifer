"""Statistics screen: planned vs. worked, daily scores, time per goal, energy, weekday profile, heat map and goal health."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from ... import coach, planner, stats
from ...planner import fmt_min
from ...tasks import Tree
from .. import charts
from ..components import bar, card, health_pill, kpi, muted, reveal, score_color, section, segmented
from ...i18n import _, dt, day_name


def view(app) -> ft.Control:
    P, db = app.P, app.db
    rng = int(app.state.get("stats_range", 14))
    k = stats.kpis(db)
    series = stats.daily_series(db, rng)
    total_w = sum(d["worked"] for d in series)
    total_p = sum(d["planned"] for d in series)
    active_days = sum(1 for d in series if d["worked"])

    def set_range(e):
        app.state["stats_range"] = int(e.control.selected[0])
        app.refresh(animate=True)

    header = app.header(_("Statistics"), _("How you really spend your work time."), [
        segmented(P, [("7", _("7 days")), ("14", _("14 days")), ("30", _("30 days"))], str(rng), set_range)])

    ratio = k["estimate_ratio"]
    kpis = ft.ResponsiveRow([
        reveal(kpi(P, ft.Icons.TIMER_ROUNDED, P.accent, _('Worked ({0}d)', rng), fmt_min(total_w),
                   _('{0} per active day', fmt_min(total_w / max(1, active_days))), col={"xs": 6, "xl": 3}, compact=app.mobile), 0),
        reveal(kpi(P, ft.Icons.FACT_CHECK_ROUNDED, P.good, _("Plan completion"),
                   f"{round(100 * min(total_w, total_p) / total_p)}%" if total_p else "—",
                   _('{0} planned', fmt_min(total_p)), col={"xs": 6, "xl": 3}, compact=app.mobile), 1),
        reveal(kpi(P, ft.Icons.SPEED_ROUNDED, P.info, _("Average score (7d)"),
                   str(k["avg_score"]) if k["avg_score"] is not None else "—",
                   _('streak {0} days', k['streak']), col={"xs": 6, "xl": 3}, compact=app.mobile), 2),
        reveal(kpi(P, ft.Icons.STRAIGHTEN_ROUNDED, P.warn, _("Estimate accuracy"),
                   f"{ratio:.2f}×" if ratio else "—",
                   (_("real time / estimated") if ratio else _("finish tasks to measure")), col={"xs": 6, "xl": 3}, compact=app.mobile),
               3),
    ], spacing=14, run_spacing=14)

    labels = [d["day"].strftime("%d") if rng > 7 else dt(d["day"], "%a") for d in series]
    idle = [d for d in series if not d["worked"] and not d["planned"] and d["day"] < date.today()]
    work_chart = card(P, ft.Column([
        section(P, _("Planned vs. worked"), icon=ft.Icons.BAR_CHART_ROUNDED),
        charts.legend(P, [(_("Planned"), P.soft(P.muted, 0.9)), (_("Worked"), P.accent)]),
        charts.column_chart(P, labels, [
            {"name": _("Planned"), "color": P.muted, "values": [d["planned"] for d in series], "outline": True},
            {"name": _("Worked"), "color": P.accent, "values": [d["worked"] for d in series]},
        ], height=200, rest=[d in idle for d in series]),
    ], spacing=12), hover=False)

    score_vals = [max(0, d["score"] or 0) for d in series]
    score_chart = card(P, ft.Column([
        section(P, _("Daily score"), icon=ft.Icons.SPEED_ROUNDED),
        charts.legend(P, [("80+", P.good), ("55–79", P.warn), (_("below 55"), P.bad)]),
        charts.column_chart(P, labels, [{"name": _("Score"), "color": P.good, "values": score_vals,
                                         "colors": [score_color(P, d["score"]) for d in series]}], height=150,
                            unit="pts", rest=[d["score"] is None and d in idle for d in series]),
    ], spacing=12), hover=False)

    since = date.today() - timedelta(days=rng - 1)
    goals = stats.minutes_by_goal(db, since)
    by_goal = card(P, ft.Column([
        section(P, _("Time per grand task"), icon=ft.Icons.DONUT_SMALL_ROUNDED),
        charts.hbars(P, [{"label": g["title"] + (_(" (deleted)") if g["archived"] else ""), "value": g["minutes"],
                          "color": P.c(g["color"])} for g in goals]),
    ], spacing=14), hover=False)

    wd = stats.weekday_profile(db)
    weekday = card(P, ft.Column([
        section(P, _("Average by weekday (8 weeks)"), icon=ft.Icons.CALENDAR_VIEW_WEEK_ROUNDED),
        charts.column_chart(P, [_("Mon"), _("Tue"), _("Wed"), _("Thu"), _("Fri"), _("Sat"), _("Sun")],
                            [{"name": _("Avg worked"), "color": P.accent2, "values": wd}], height=130),
    ], spacing=12), hover=False)

    start, vals = stats.heatmap(db, 20 if not app.mobile else 12)
    heat = card(P, ft.Column([
        section(P, _("Consistency"), icon=ft.Icons.GRID_VIEW_ROUNDED),
        charts.heatmap(P, start, vals, 20 if not app.mobile else 12),
    ], spacing=12), hover=False)

    tree = Tree(db)
    proj = planner.project(db, tree)
    goal_rows = []
    for r in tree.roots:
        st, slack = proj.health(r)
        goal_rows.append(ft.Row([
            ft.Container(width=10, height=10, bgcolor=P.c(r.color), border_radius=3),
            ft.Text(r.title, size=13, color=P.text, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            muted(P, f"{fmt_min(r.total_logged)} / {fmt_min(r.total_est)}", 12),
            ft.Container(health_pill(P, st), width=112, alignment=ft.Alignment.CENTER_RIGHT),
        ], spacing=10))
    health = card(P, ft.Column([section(P, _("Goal health"), icon=ft.Icons.MONITOR_HEART_ROUNDED)] +
                               (goal_rows or [muted(P, _("No grand tasks yet."))]), spacing=10), hover=False)

    en = coach.energy_profile(db)

    def en_row(label, v):
        col = P.muted if v is None else (P.good if v >= 3.8 else (P.warn if v >= 2.8 else P.bad))
        return ft.Row([ft.Text(label, size=13, color=P.text, width=84),
                       ft.Container(bar(P, (v or 0) / 5, col, 8), expand=True),
                       ft.Text("—" if v is None else f"{v:.1f}", size=13, weight=ft.FontWeight.W_600,
                               color=P.text, width=34, text_align=ft.TextAlign.RIGHT)], spacing=10)

    if en["count"] >= 3:
        parts = {k: v for k, v in en["parts"].items() if v is not None}
        best = max(parts, key=parts.get) if parts else None
        wds = [(day_name(i), v) for i, v in enumerate(en["weekdays"]) if v is not None]
        best_wd = max(wds, key=lambda x: x[1])[0] if len(wds) >= 2 else None
        best_txt = {"Morning": _("You feel best in the morning"), "Afternoon": _("You feel best in the afternoon"),
                    "Evening": _("You feel best in the evening")}
        tip = (best_txt.get(best, "") + (_(" and on {0}", best_wd) if best_wd else "") +
               _(". Lock your hardest sessions there.")) if best else ""
        en_body = [en_row(_(k), v) for k, v in en["parts"].items()] + \
                  [muted(P, _('{0} Based on {1} check-outs (1 = drained, 5 = great).', tip, en['count']), 12)]
    else:
        en_body = [muted(P, _("Rate your energy when you check out (one tap). After a few sessions this shows when "
                            "you work best."), 12.5)]
    energy = card(P, ft.Column([section(P, _("Energy"), icon=ft.Icons.BATTERY_CHARGING_FULL_ROUNDED)] + en_body,
                               spacing=10), hover=False)

    body = ft.ResponsiveRow([
        ft.Column([reveal(work_chart, 4), reveal(score_chart, 6), reveal(heat, 8)], spacing=16,
                  col={"xs": 12, "lg": 7}),
        ft.Column([reveal(by_goal, 5), reveal(energy, 6), reveal(weekday, 7), reveal(health, 9)], spacing=16,
                  col={"xs": 12, "lg": 5}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)
    return app.scaffold(header, [kpis, body])
