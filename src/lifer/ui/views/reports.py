"""Reports screen: the frozen daily reports with the score breakdown, task statuses, sessions and credits."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from ... import stats, tracking
from ...planner import fmt_min, time_of
from .. import charts
from ..components import (bar, card, date_button, empty, icon_btn, muted, pill, reveal, ring, score_color,
                          section)
from ...i18n import _, N_, dt, stored

STATUS = {
    "done": (N_("Done"), "CHECK_CIRCLE_ROUNDED"),
    "partial": (N_("Partial"), "TIMELAPSE_ROUNDED"),
    "missed": (N_("Missed"), "CANCEL_ROUNDED"),
    "bonus": (N_("Bonus"), "STAR_ROUNDED"),
}


def view(app) -> ft.Control:
    P, db = app.P, app.db
    today = date.today()
    d: date = app.state.get("report_day") or (today - timedelta(days=1)
                                              if db.one("SELECT 1 FROM daily_reports") else today)
    if d > today:
        d = today
    rep = tracking.get_report(db, d)
    finalized = d < today

    def go(delta):
        nd = d + timedelta(days=delta)
        if nd <= today:
            app.state["report_day"] = nd
            app.refresh(animate=True)

    def pick(nd):
        app.state["report_day"] = min(nd, today)
        app.refresh(animate=True)

    nav = ft.Row([
        icon_btn(P, ft.Icons.CHEVRON_LEFT_ROUNDED, lambda e: go(-1), _("Previous day")),
        ft.Container(date_button(P, app.page, _("Day"), d, pick, last=today), width=190),
        icon_btn(P, ft.Icons.CHEVRON_RIGHT_ROUNDED, lambda e: go(1), _("Next day")),
    ], spacing=4)
    header = app.header(_("Daily report"), _("Did you work on each task at its right time?"), [
        nav, ft.TextButton(_("Weekly review"), icon=ft.Icons.AUTO_GRAPH_ROUNDED,
                           on_click=lambda e: (app.state.update(review_week=None), app.navigate("review")))])

    s = rep.get("score")
    sc = score_color(P, s)
    hero = card(P, ft.ResponsiveRow([
        ft.Container(ring(P, (s or 0) / 100, 150, sc, 13, label=str(s) if s is not None else "—", sub="score",
                          label_size=40), alignment=ft.Alignment.CENTER, col={"xs": 12, "md": 4}),
        ft.Column([
            ft.Row(([pill(P, _("Exception day — not scored"), P.info, ft.Icons.EVENT_BUSY_ROUNDED)]
                    if rep.get("exception") else []) +
                   [pill(P, _("Finalized") if finalized else _("Live — day in progress"), P.good if finalized else P.info,
                         ft.Icons.LOCK_ROUNDED if finalized else ft.Icons.FIBER_MANUAL_RECORD_ROUNDED),
                    muted(P, dt(d, "%A %B %d, %Y"), 13)], spacing=10, wrap=True),
            ft.Text(tracking.verdict_text(rep), size=19, weight=ft.FontWeight.W_700, color=P.text),
            metric(P, _("Plan completion"), rep.get("adherence"), "60%",
                   _('{0} worked of {1} planned', fmt_min(rep['worked']), fmt_min(rep['planned']))
                   + (_(' · {0} on other tasks instead (half credit)', fmt_min(rep['other_minutes']))
                      if rep.get("other_credit") else "")),
            metric(P, _("Attendance"), rep.get("attendance"), "25%",
                   _('{0} checked in · {1} scheduled', fmt_min(rep['session_minutes']), fmt_min(rep['scheduled']))),
            metric(P, _("Punctuality"), rep.get("punctuality"), "15%",
                   _('{0}/{1} sessions started on time', sum(1 for x in rep['slots'] if x['on_time']), len(rep['slots']))),
        ], spacing=10, col={"xs": 12, "md": 8}),
    ], vertical_alignment=ft.CrossAxisAlignment.CENTER, spacing=20), padding=22, hover=False)

    # tasks table
    rows = []
    for it in rep["items"]:
        label, icon = STATUS[it["status"]]
        label = _(label)
        col = P.status(it["status"])
        frac = 1 if it["finished"] else (it["worked"] / it["planned"] if it["planned"] else 1)
        rows.append(ft.Container(ft.Row([
            ft.Icon(getattr(ft.Icons, icon), color=col, size=20, tooltip=label),
            ft.Column([ft.Text(it["title"] + (_("  ✓ finished") if it["finished"] else ""), size=13.5, color=P.text,
                               weight=ft.FontWeight.W_500, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                       muted(P, it["path"] or _("Grand task"), 11.5, max_lines=1)], spacing=1, expand=True),
            ft.Column([ft.Text(f"{fmt_min(it['worked'])} / {fmt_min(it['planned'])}", size=12.5, color=P.text,
                               weight=ft.FontWeight.W_600),
                       ft.Container(bar(P, frac, col, 4), width=110)], spacing=4,
                      horizontal_alignment=ft.CrossAxisAlignment.END),
            ft.Container(pill(P, label, col), width=78, alignment=ft.Alignment.CENTER_RIGHT),
        ], spacing=12), padding=ft.Padding.symmetric(vertical=8),
            border=ft.Border.only(bottom=ft.BorderSide(1, P.soft(P.border, 0.6)))))
    tasks_card = card(P, ft.Column([
        section(P, _("Planned vs. done"), icon=ft.Icons.CHECKLIST_ROUNDED),
        ft.Column(rows, spacing=0) if rows else muted(P, _("Nothing was planned or logged this day.")),
    ], spacing=8), hover=False)

    # sessions
    slot_rows = []
    for x in rep["slots"]:
        if x["first_start"] is None:
            st, col, ic = _("not attended"), P.bad, ft.Icons.CANCEL_ROUNDED
        elif x["on_time"]:
            st, col, ic = _('on time ({0})', time_of(x['first_start'])), P.good, ft.Icons.CHECK_CIRCLE_ROUNDED
        else:
            st, col, ic = _('late ({0}, +{1}m)', time_of(x['first_start']), x['first_start'] - x['start']), P.warn, \
                ft.Icons.WATCH_LATER_ROUNDED
        slot_rows.append(ft.Row([
            ft.Icon(ic, color=col, size=18),
            ft.Text(f"{time_of(x['start'])}–{time_of(x['end'])}" + (f"  {x['label']}" if x["label"] else ""),
                    size=13, color=P.text, expand=True),
            muted(P, _('{0} attended', fmt_min(x['attended'])), 12) if not app.mobile else ft.Container(),
            pill(P, st, col),
        ], spacing=10))
    sess_card = card(P, ft.Column([
        section(P, _("Sessions"), icon=ft.Icons.LOCK_CLOCK_ROUNDED),
        charts.legend(P, [(_("Scheduled"), P.soft(P.accent, 0.5)), (_("Checked in"), P.good)]),
        charts.timeline_strip(P, [(x["start"], x["end"]) for x in rep["slots"]], [tuple(x) for x in rep["sessions"]]),
    ] + (slot_rows or [muted(P, _("No locked session on this day."), 12.5)]), spacing=10), hover=False)

    # completions & rewards
    side = []
    if rep["completed"]:
        comp = []
        for c in rep["completed"]:
            a = c["ahead"]
            txt = _("no deadline") if a is None else (_('{0}d early', a) if a > 0 else (_("on time") if a == 0 else _('{0}d late', -a)))
            col = P.good if a is None or a >= 0 else P.bad
            comp.append(ft.Row([ft.Icon(ft.Icons.EMOJI_EVENTS_ROUNDED if c["root"] else ft.Icons.TASK_ALT_ROUNDED,
                                        color=col, size=18),
                                ft.Text(c["title"], size=13, color=P.text, expand=True), pill(P, txt, col)], spacing=10))
        side.append(card(P, ft.Column([section(P, _("Finished this day"), icon=ft.Icons.TASK_ALT_ROUNDED)] + comp,
                                      spacing=10), hover=False))
    rw = rep.get("rewards") or []
    side.append(card(P, ft.Column([
        section(P, _("Rewards earned"), icon=ft.Icons.REDEEM_ROUNDED),
    ] + ([ft.Row([ft.Text(f"{'+' if r['amount'] > 0 else ''}{r['amount']}", size=14, weight=ft.FontWeight.W_700,
                          color=P.good if r["amount"] > 0 else P.muted, width=48),
                  ft.Text(stored(r["reason"]), size=12.5, color=P.text, expand=True)], spacing=8) for r in rw]
         or [muted(P, _("Rewards for the day are added when it is finalized (after midnight).") if not finalized
                   else _("No rewards this day."), 12.5)]), spacing=10), hover=False))

    # history
    hist = stats.report_history(db, 21)
    hist_items = []
    for h in hist:
        col = score_color(P, h["score"])
        hist_items.append(ft.Container(
            ft.Column([ft.Text(dt(h["day"], "%a"), size=10, color=P.muted),
                       ft.Text(str(h["score"]) if h["score"] is not None else "–", size=15,
                               weight=ft.FontWeight.W_700, color=col),
                       ft.Text(h["day"].strftime("%d"), size=10, color=P.muted)],
                      spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
            width=48, padding=ft.Padding.symmetric(vertical=8), border_radius=10,
            bgcolor=P.soft(col, 0.12) if h["day"] != d else P.soft(P.accent, 0.25),
            border=ft.Border.all(1, P.accent) if h["day"] == d else None,
            on_click=lambda e, dd=h["day"]: pick(dd), tooltip=_('{0}: {1} worked', dt(h['day'], '%b %d'), fmt_min(h['worked']))))
    history = card(P, ft.Column([
        section(P, _("Recent days"), icon=ft.Icons.HISTORY_ROUNDED),
        ft.Row(hist_items, wrap=True, spacing=6, run_spacing=6) if hist_items else
        muted(P, _("Reports appear here after your first finished day."), 12.5),
    ], spacing=10), hover=False)

    if not rep["items"] and not rep["slots"] and s is None and not rep.get("exception"):
        body = [reveal(history, 0), reveal(card(P, empty(P, ft.Icons.SUMMARIZE_ROUNDED, _("No report for this day"),
                                                         _("Nothing was scheduled, planned or logged.")), hover=False), 1)]
    else:
        body = [reveal(hero, 0), ft.ResponsiveRow([
            ft.Column([reveal(tasks_card, 1), reveal(sess_card, 2)], spacing=16, col={"xs": 12, "lg": 7}),
            ft.Column([reveal(x, 3 + i) for i, x in enumerate(side)] + [reveal(history, 6)], spacing=16,
                      col={"xs": 12, "lg": 5}),
        ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)]
    return app.scaffold(header, body)


def metric(P, label, value, weight, sub) -> ft.Control:
    if value is None:
        return ft.Row([muted(P, label, 12.5), muted(P, "n/a", 12.5)], spacing=8)
    col = P.good if value >= 0.8 else (P.warn if value >= 0.55 else P.bad)
    return ft.Column([
        ft.Row([ft.Text(label, size=13, color=P.text, weight=ft.FontWeight.W_600, expand=True),
                muted(P, _('weight {0}', weight), 11), ft.Text(f"{round(value * 100)}%", size=13, color=col,
                                                          weight=ft.FontWeight.W_700)], spacing=10),
        bar(P, value, col, 7),
        muted(P, sub, 11.5),
    ], spacing=4)
