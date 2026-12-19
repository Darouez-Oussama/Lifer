"""Morning recap: on the first open of a new day, a short look back at yesterday and ahead at today."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from .. import achievements, planner, tracking
from ..db import d2s
from ..planner import fmt_min
from .components import muted, ring, score_color
from ..i18n import _, dt, plural


def maybe_recap(app) -> bool:
    """Show the recap once per day and device. Returns True if it was shown."""
    db = app.db
    today = date.today()
    if db.get_setting("onboarded") != "1" or db.get_setting("device_recap_day") == d2s(today):
        return False
    db.set_setting("device_recap_day", d2s(today))
    y = today - timedelta(days=1)
    rep = tracking.get_report(db, y)
    worked, planned = rep.get("worked") or 0, rep.get("planned") or 0
    if not worked and not planned and rep.get("score") is None:
        return False  # nothing happened yesterday: no recap
    show_recap(app, y, rep)
    return True


def show_recap(app, y: date, rep: dict):
    P, db = app.P, app.db
    today = date.today()
    score = rep.get("score")
    worked, planned = rep.get("worked") or 0, rep.get("planned") or 0
    earned = int(db.scalar("SELECT SUM(amount) FROM reward_ledger WHERE day=? AND amount>0", (d2s(y),), 0) or 0)
    streak = tracking.streak(db, y)
    plan = planner.get_plan(db, today) or {}
    lvl = achievements.level_of(tracking.earned_total(db))
    still_open = tracking.log_open_day() <= y  # before noon: yesterday can still be logged

    def stat(icon, color, value, label):
        return ft.Container(ft.Column([ft.Icon(icon, color=color, size=20),
                                       ft.Text(value, size=17, weight=ft.FontWeight.W_700, color=P.text),
                                       muted(P, label, 11.5)], spacing=2, tight=True,
                                      horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                            expand=True, padding=10, border_radius=12, bgcolor=P.surface2)

    def go_today(e):
        app.close_dialog()
        app.navigate("today")

    def log_more(e):
        app.close_dialog()
        from .dialogs import log_dialog
        log_dialog(app, day=y)

    content = ft.Column([
        ft.Row([
            ring(P, (score or 0) / 100 if score is not None else 0, 84,
                 score_color(P, score) if score is not None else P.muted, 8,
                 label=str(score) if score is not None else "—"),
            ft.Column([muted(P, dt(y, "%A, %B %d"), 12),
                       ft.Text(tracking.verdict_text(rep), size=14.5, color=P.text, weight=ft.FontWeight.W_600),
                       muted(P, _('{0} worked of {1} planned', fmt_min(worked), fmt_min(planned)), 12.5)],
                      spacing=3, expand=True)], spacing=16),
        ft.Row([stat(ft.Icons.TOLL_ROUNDED, P.good, f"+{earned}", _("credits earned")),
                stat(ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED, P.warn, str(streak), _("day streak")),
                stat(ft.Icons.MILITARY_TECH_ROUNDED, P.accent, _('Level {0}', lvl["level"]),
                     _('{0} credits to the next', lvl["left"]))], spacing=8),
        ft.Container(ft.Row([ft.Icon(ft.Icons.TODAY_ROUNDED, color=P.accent, size=20),
                             ft.Text(plural(len(plan), 'Today: {0} task', 'Today: {0} tasks') + f" · {fmt_min(sum(plan.values()))}"
                                     if plan else _("Today: nothing planned"), size=13.5, color=P.text)],
                            spacing=10),
                     padding=12, border_radius=12, bgcolor=P.soft(P.accent, 0.1)),
    ] + ([muted(P, _("Forgot something yesterday? You can still log it until 12:00."), 12)] if still_open else []),
        spacing=14, tight=True)
    actions = ([ft.TextButton(_("Log yesterday's work"), icon=ft.Icons.HISTORY_ROUNDED, on_click=log_more)]
               if still_open else []) + [
        ft.Button(content=_("Start my day"), icon=ft.Icons.ARROW_FORWARD_ROUNDED, on_click=go_today,
                  style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff", icon_color="#ffffff",
                                       shape=ft.RoundedRectangleBorder(radius=10)))]
    app.dialog(_("Good morning — here's yesterday"), content, actions, icon=ft.Icons.WB_SUNNY_ROUNDED, width=480)
