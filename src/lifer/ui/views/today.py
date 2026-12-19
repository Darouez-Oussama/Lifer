"""Today screen: clock, check in/out, the frozen plan of the day with time blocks, logging, focus timer and sessions."""
from __future__ import annotations

from datetime import date, datetime

import flet as ft

from ... import coach, notes, planner, tracking
from ...planner import Capacity, fmt_min, time_of
from ... import tasks
from ...tasks import Tree
from .. import charts
from ..components import (bar, card, empty, icon_btn, muted, pill, primary_btn, reveal, ring, section)
from ..dialogs import reopen_with_feedback, complete_with_feedback, log_dialog
from ..features import (capture_button, exception_banner, exception_dialog, energy_prompt, focus_button,
                        focus_strip, habits_mini, notes_dialog, schedule_banner, swipeable, toggle_focus)
from ..theme import EASE
from ...i18n import _, dt


def view(app) -> ft.Control:
    P, db = app.P, app.db
    today = date.today()
    tree = Tree(db)
    cap = Capacity(db)
    plan = planner.ensure_plan(db, today, tree, cap)
    logs = tracking.logs_of(db, today)
    worked = {}
    for l in logs:
        worked[l["task_id"]] = worked.get(l["task_id"], 0) + l["minutes"]
    # auto-plan if the stored plan is empty but there is now work to do
    if not plan and not logs and cap.cap(today) > 0 and any(not t.done for t in tree.leaves()):
        plan = planner.replan_today(db)
    planned_total = sum(plan.values())
    worked_total = sum(worked.values())
    slots = cap.slots(today)
    sess = tracking.sessions_of(db, today)
    open_s = tracking.open_session(db)
    rep = tracking.build_report(db, today, capacity=cap)
    exc = coach.exception_of(db, today)
    blocks: dict[int, list[str]] = {}
    for b in coach.time_blocks(db, today, tree, cap, from_now=True):
        blocks.setdefault(b.task.id, []).append(f"{time_of(b.start)}–{time_of(b.end)}")
    note_n = notes.note_counts(db)

    # ---------------------------------------------------------------- hero / check-in
    clock = ft.Text(datetime.now().strftime("%H:%M"), size=46, weight=ft.FontWeight.W_700, color="#ffffff")
    secs = ft.Text(datetime.now().strftime(":%S"), size=20, color=ft.Colors.with_opacity(0.7, "#ffffff"))
    now_m = datetime.now().hour * 60 + datetime.now().minute
    cur = next((s for s in slots if s.start <= now_m < s.end), None)
    nxt = next((s for s in slots if s.start > now_m), None)
    if cur:
        slot_txt = _('In session {0}–{1}', time_of(cur.start), time_of(cur.end)) + (f" · {cur.label}" if cur.label else "")
    elif nxt:
        slot_txt = _('Next session {0}–{1} (in {2})', time_of(nxt.start), time_of(nxt.end), fmt_min(nxt.start - now_m))
    elif slots:
        slot_txt = _("All of today's sessions are over")
    else:
        slot_txt = _("No session scheduled today") if cap.has_plan(today) else \
            _('No locked schedule — default {0} capacity', fmt_min(cap.default))
    session_time = ft.Text("", size=13, color=ft.Colors.with_opacity(0.85, "#ffffff"))

    def session_minutes():
        tot = 0
        for s in sess:
            a = datetime.fromisoformat(s["started_at"])
            b = datetime.fromisoformat(s["ended_at"]) if s["ended_at"] else datetime.now()
            tot += (b - a).total_seconds()
        return tot

    pulse = ft.Container(width=148, height=148, border_radius=74, bgcolor=ft.Colors.with_opacity(0.18, "#ffffff"),
                         scale=1, animate_scale=ft.Animation(900, ft.AnimationCurve.EASE_IN_OUT),
                         visible=bool(open_s))
    btn_label = _("Check out") if open_s else _("Check in")
    btn = ft.Container(
        ft.Column([ft.Icon(ft.Icons.STOP_ROUNDED if open_s else ft.Icons.PLAY_ARROW_ROUNDED, size=40,
                           color=P.bad if open_s else P.accent),
                   ft.Text(btn_label, size=13, weight=ft.FontWeight.W_700, color=P.bad if open_s else P.accent)],
                  spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                  alignment=ft.MainAxisAlignment.CENTER, tight=True),
        width=116, height=116, border_radius=58, bgcolor="#ffffff", alignment=ft.Alignment.CENTER,
        on_click=lambda e: toggle(), animate_scale=ft.Animation(160, EASE),
        shadow=ft.BoxShadow(blur_radius=30, color=ft.Colors.with_opacity(0.35, "#000000")),
        on_hover=lambda e: (setattr(e.control, "scale", 1.05 if e.data else 1), e.control.update()),
        tooltip=_("Register when you start and stop working"),
    )

    def toggle():
        app.haptic("medium")
        if tracking.open_session(db):
            focus = coach.stop_timer(db) if coach.timer_state(db) else None
            m = tracking.check_out(db) or 0
            sess_row = coach.last_closed_session(db)
            app.refresh()
            left = tracking.today_reminder(db)
            app.toast(_('Checked out · {0} session. Now log what you worked on.', fmt_min(m))
                      + (f" {left}" if left else ""), "warn" if left else "good")
            unfinished = [(tid, mm) for tid, mm in plan.items() if worked.get(tid, 0) < mm]

            def after():
                if focus and focus[1] > 0:
                    log_dialog(app, focus[0], suggested=focus[1], title_text=_("Focus done — log it"))
                elif unfinished and m >= 5:
                    log_dialog(app, unfinished[0][0], title_text=_("What did you work on?"))

            if sess_row and m >= 5:
                energy_prompt(app, sess_row["id"], after)
            else:
                after()
        else:
            tracking.check_in(db)
            app.refresh()
            app.toast(_("Checked in — focus time!"), "good")

    app.state["checkin_toggle"] = toggle  # Ctrl+I
    tick_state = {"n": 0}

    def tick():
        n = datetime.now()
        clock.value = n.strftime("%H:%M")
        secs.value = n.strftime(":%S")
        sm = int(session_minutes() // 60)
        session_time.value = _('Checked in today: {0}', fmt_min(sm)) + (_("  ·  running") if open_s else "")
        if open_s:
            tick_state["n"] += 1
            pulse.scale = 1.16 if tick_state["n"] % 2 else 1

    tick()
    app.add_ticker(tick)

    over = bool(slots) and not cur and not nxt and not open_s  # the day's sessions are behind us
    if app.mobile:
        # one compact row on a phone, so the plan is visible without scrolling
        btn.width = btn.height = 76
        btn.border_radius = 38
        btn.content.controls[0].size = 28
        btn.content.controls[1].size = 11
        pulse.width = pulse.height = 96
        pulse.border_radius = 48
        clock.size = 34
    if over:
        live = rep["score"]
        hero_body = ft.Row([
            ft.Column([
                ft.Row([ft.Icon(ft.Icons.NIGHTLIGHT_ROUND, color="#ffffff", size=18),
                        ft.Text(dt(today, "%A, %B %d"), color="#ffffff", size=14, weight=ft.FontWeight.W_600)],
                       spacing=8),
                ft.Text(_("Sessions are over for today"), color="#ffffff", size=18, weight=ft.FontWeight.W_700),
                ft.Text(_('Worked {0} of {1} · live score {2}', fmt_min(worked_total), fmt_min(planned_total),
                          live if live is not None else "—"),
                        color=ft.Colors.with_opacity(0.9, "#ffffff"), size=13.5),
                ft.Row([
                    ft.Button(content=_("Log work"), icon=ft.Icons.TIMER_OUTLINED, on_click=lambda e: log_dialog(app),
                              style=ft.ButtonStyle(bgcolor="#ffffff", color=P.accent, icon_color=P.accent,
                                                   shape=ft.RoundedRectangleBorder(radius=10))),
                    ft.TextButton(_("Check in anyway"), icon=ft.Icons.PLAY_ARROW_ROUNDED, on_click=lambda e: toggle(),
                                  style=ft.ButtonStyle(color="#ffffff", icon_color="#ffffff")),
                ], spacing=8, wrap=True),
            ], spacing=6, expand=True),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)
    elif app.mobile:
        hero_body = ft.Row([
            ft.Column([
                ft.Text(dt(today, "%a %d %b"), color="#ffffff", size=12.5, weight=ft.FontWeight.W_600),
                ft.Row([clock, secs], spacing=0, vertical_alignment=ft.CrossAxisAlignment.END),
                ft.Text(slot_txt, color="#ffffff", size=12.5),
                session_time,
            ], spacing=3, expand=True),
            ft.Stack([ft.Container(pulse, alignment=ft.Alignment.CENTER, width=100, height=100),
                      ft.Container(btn, alignment=ft.Alignment.CENTER, width=100, height=100)], width=100, height=100),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER)
    else:
        hero_body = None
    hero = ft.Container(
        hero_body or ft.ResponsiveRow([
            ft.Column([
                ft.Row([ft.Icon(ft.Icons.WB_SUNNY_ROUNDED, color="#ffffff", size=18),
                        ft.Text(dt(today, "%A, %B %d"), color="#ffffff", size=14, weight=ft.FontWeight.W_600)],
                       spacing=8),
                ft.Row([clock, secs], spacing=0, vertical_alignment=ft.CrossAxisAlignment.END),
                ft.Text(slot_txt, color="#ffffff", size=14),
                session_time,
            ], spacing=6, col={"xs": 12, "md": 7}),
            ft.Container(ft.Stack([ft.Container(pulse, alignment=ft.Alignment.CENTER, width=160, height=160),
                                   ft.Container(btn, alignment=ft.Alignment.CENTER, width=160, height=160)],
                                  width=160, height=160),
                         alignment=ft.Alignment.CENTER, col={"xs": 12, "md": 5}),
        ], vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=16 if app.mobile or over else 26, border_radius=20,
        gradient=ft.LinearGradient(begin=ft.Alignment.TOP_LEFT, end=ft.Alignment.BOTTOM_RIGHT,
                                   colors=[P.accent, P.accent2] if not open_s else ["#0f9f6e", "#2563eb"]),
        shadow=ft.BoxShadow(blur_radius=40, color=P.soft(P.accent, 0.25), offset=ft.Offset(0, 10)),
    )

    # ---------------------------------------------------------------- day status
    live_score = rep["score"]
    status_card = card(P, ft.Row([
        ring(P, worked_total / planned_total if planned_total else 0, 92, P.good, 9,
             sub=_("of plan")),
        ft.Column([
            muted(P, _("Today so far"), 12),
            ft.Text(_('{0} of {1}', fmt_min(worked_total), fmt_min(planned_total)), size=20, weight=ft.FontWeight.W_700,
                    color=P.text),
            ft.Row([pill(P, _('Live score {0}', live_score if live_score is not None else '—'), P.accent,
                         ft.Icons.SPEED_ROUNDED),
                    pill(P, _('{0}/{1} done', len([i for i in rep['items'] if i['status'] == 'done']), len(plan)), P.good,
                         ft.Icons.TASK_ALT_ROUNDED)], spacing=6, wrap=True),
        ], spacing=6, expand=True),
    ], spacing=18, vertical_alignment=ft.CrossAxisAlignment.CENTER), padding=20)

    # ---------------------------------------------------------------- timeline
    iv = [tuple(x) for x in rep["sessions"]]
    timeline = card(P, ft.Column([
        section(P, _("Sessions"), icon=ft.Icons.VIEW_TIMELINE_ROUNDED),
        charts.legend(P, [(_("Scheduled (locked)"), P.soft(P.accent, 0.5)), (_("Actually worked"), P.good)]),
        charts.timeline_strip(P, [(s.start, s.end) for s in slots], iv, now_m),
        ft.Row([pill(P, f"{time_of(s.start)}–{time_of(s.end)}" + (f" {s.label}" if s.label else ""),
                     P.accent, ft.Icons.LOCK_ROUNDED) for s in slots] or
               [muted(P, _("No locked sessions for today."), 12.5)], wrap=True, spacing=6),
    ], spacing=10))

    # ---------------------------------------------------------------- plan list
    rows = []
    order = coach.plan_sort_key(db, today, tree)
    plan_ids = sorted((tid for tid in plan if tree.get(tid)), key=lambda tid: order(tree.get(tid)))
    can_drag = len(plan_ids) > 1
    for i, tid in enumerate(plan_ids):
        m = plan[tid]
        t = tree.get(tid)
        w = worked.get(tid, 0)
        part_done = w >= m * 0.9 or t.done
        left_today = max(0, m - w)
        due_txt = _('due {0}', dt(t.due, '%b %d')) if t.due else ""
        when = blocks.get(tid, [])
        when_pills = [pill(P, w, P.accent2, ft.Icons.ACCESS_TIME_ROUNDED) for w in when[:2]]
        if note_n.get(tid):
            when_pills.append(ft.Container(pill(P, str(note_n[tid]), P.muted, ft.Icons.STICKY_NOTE_2_OUTLINED),
                                           on_click=lambda e, tid=tid: notes_dialog(app, tid), tooltip=_("Notes & links")))
        effort = ([pill(P, f"{fmt_min(w)} / {fmt_min(m)}", P.good if part_done else P.accent, ft.Icons.TIMER_OUTLINED)]
                  if app.mobile else  # one pill on a phone: worked / planned
                  [pill(P, _('planned {0}', fmt_min(m)), P.accent, ft.Icons.SCHEDULE_ROUNDED),
                   pill(P, _('worked {0}', fmt_min(w)), P.good if part_done else P.muted, ft.Icons.TIMER_OUTLINED)])
        info = ft.Column([
            muted(P, " › ".join(t.path) if t.path else _("Grand task"), 11.5, max_lines=1,
                  overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(t.title, size=15, weight=ft.FontWeight.W_600, color=P.text, max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                    style=ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH if t.done
                                       else ft.TextDecoration.NONE)),
            ft.Row(when_pills + effort +
                   ([pill(P, due_txt, P.warn if t.due and (t.due - today).days <= 1 else P.muted,
                          ft.Icons.FLAG_ROUNDED)] if due_txt else []), spacing=6, wrap=True, run_spacing=6),
            ft.Container(bar(P, 1 if t.done else (w / m if m else 0), P.good if part_done else P.c(t.color), 5),
                         margin=ft.Margin.only(top=4)),
        ], spacing=5, expand=True)
        done_btn = ft.Button(content=_("Done") if not part_done else _("Logged"), icon=ft.Icons.CHECK_ROUNDED,
                             on_click=lambda e, tid=tid: log_dialog(app, tid,
                                                                    title_text=_("Done — how long did you work?")),
                             style=ft.ButtonStyle(
                                 bgcolor=P.surface2 if part_done else P.soft(P.good, 0.15) if P.dark else P.good,
                                 color=P.good if part_done or P.dark else "#ffffff",
                                 icon_color=P.good if part_done or P.dark else "#ffffff", elevation=0,
                                 shape=ft.RoundedRectangleBorder(radius=10)))
        menu = ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ_ROUNDED, icon_color=P.muted, items=[
            ft.PopupMenuItem(content=_("Reopen (not finished)"), icon=ft.Icons.UNDO_ROUNDED,
                             on_click=lambda e, tid=tid: reopen_with_feedback(app, tid)) if t.done else
            ft.PopupMenuItem(content=_("Mark whole task finished"), icon=ft.Icons.TASK_ALT_ROUNDED,
                             on_click=lambda e, tid=tid: complete_with_feedback(app, tid)),
            ft.PopupMenuItem(content=_("Notes & links"), icon=ft.Icons.STICKY_NOTE_2_OUTLINED,
                             on_click=lambda e, tid=tid: notes_dialog(app, tid)),
            ft.PopupMenuItem(content=_("Open in Grand tasks"), icon=ft.Icons.OPEN_IN_NEW_ROUNDED,
                             on_click=lambda e, rid=t.root.id: (app.state.update(goal=rid, goal_open=True),
                                                               app.navigate("tasks"))),
        ])
        focus = [focus_button(app, tid, 22)] if not t.done else []
        stripe = ft.Container(width=5, bgcolor=P.c(t.color), border_radius=3, height=58)
        handle = [ft.ReorderableDragHandle(
            content=ft.Container(ft.Icon(ft.Icons.DRAG_INDICATOR_ROUNDED, size=18, color=P.faint),
                                 padding=ft.Padding.symmetric(vertical=6)),
            mouse_cursor=ft.MouseCursor.GRAB, tooltip=_("Drag to set the order you'll work in"))] if can_drag else []
        if app.mobile:  # actions under the text, so the title and pills get the full width
            body = ft.Column([
                ft.Row([stripe, info], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Row(handle + focus + [ft.Container(expand=True), done_btn, menu], spacing=4),
            ], spacing=6)
        else:
            body = ft.Row(handle + [stripe, info, ft.Column([ft.Row(focus, spacing=0), done_btn, menu],
                                                            horizontal_alignment=ft.CrossAxisAlignment.END,
                                                            spacing=2)],
                          spacing=14 if not handle else 10, vertical_alignment=ft.CrossAxisAlignment.CENTER)
        c = card(P, body, padding=14)
        if not t.done:  # phone: swipe right = Done (log it), swipe left = focus timer
            c = swipeable(app, c,
                          right=(ft.Icons.CHECK_ROUNDED, _("Done"), P.good,
                                 lambda tid=tid: log_dialog(app, tid, title_text=_("Done — how long did you work?")),
                                 True),
                          left=(ft.Icons.TIMER_OUTLINED, _("Focus"), P.accent,
                                lambda tid=tid: toggle_focus(app, tid), True))
        rows.append(ft.Container(reveal(c, i + 2), key=f"p{tid}", padding=ft.Padding.only(bottom=10)))

    if len(rows) > 1:
        def reorder_plan(e):
            new = tasks.move_item(plan_ids, e.old_index, e.new_index)
            if new != plan_ids:
                coach.set_day_order(db, today, new)
                app.haptic("click")
                app.refresh()
                app.toast(_("Order saved — your time blocks follow it"), "info",
                          undo=lambda: coach.set_day_order(db, today, plan_ids))
        rows = [ft.ReorderableListView(rows, show_default_drag_handles=False, spacing=0, on_reorder=reorder_plan)]

    if not rows and exc:
        lab = coach.EXCEPTION_KINDS.get(exc["kind"], coach.EXCEPTION_KINDS["other"])[0]
        lab = _(lab)
        rows = [card(P, empty(P, ft.Icons.SPA_ROUNDED, _('{0} — nothing planned', lab),
                              _("Take care of yourself. Your work moved to the next days.")))]
    if not rows:
        rows = [card(P, empty(P, ft.Icons.EVENT_AVAILABLE_ROUNDED,
                              _("Nothing planned today") if cap.cap(today) else _("No work session today"),
                              _("Create grand tasks with sub tasks; the planner spreads them over your sessions."),
                              primary_btn(P, _("Go to Grand tasks"), lambda e: app.navigate("tasks"),
                                          ft.Icons.FLAG_ROUNDED)))]

    def replan(e):
        def go():
            planner.replan_today(db)
            app.refresh()
            app.toast(_("Today's plan was recomputed"), "good")
        app.confirm(_("Re-plan today?"), _("Today's plan will be recomputed from your current tasks. "
                    "Work already logged today is kept."), go, _("Re-plan"))

    plan_section = ft.Column([
        section(P, _('Plan of the day · {0}', fmt_min(planned_total)), icon=ft.Icons.CHECKLIST_ROUNDED,
                action=ft.Row([
                    icon_btn(P, ft.Icons.ADD_ROUNDED, lambda e: log_dialog(app), _("Log other work"))
                    if app.mobile else
                    ft.TextButton(_("Log other work"), icon=ft.Icons.ADD_ROUNDED, on_click=lambda e: log_dialog(app)),
                    icon_btn(P, ft.Icons.REFRESH_ROUNDED, replan, _("Re-plan today")),
                ], spacing=0)),
    ] + rows, spacing=10)

    # ---------------------------------------------------------------- logs of the day
    def remove_log(lid):
        try:
            row = tracking.delete_log(db, lid)
        except Exception as ex:
            app.toast(str(ex), "bad")
            return
        app.refresh()
        app.toast(_("Log removed"), "info", undo=lambda: tracking.restore_log(db, row))

    log_rows = []
    for l in reversed(logs):
        t = tree.get(l["task_id"])
        log_rows.append(ft.Row([
            ft.Container(width=8, height=8, border_radius=4, bgcolor=P.c(t.color) if t else P.muted),
            ft.Text(l["title"], size=13, color=P.text, expand=True, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
            ft.Text(fmt_min(l["minutes"]), size=13, color=P.text, weight=ft.FontWeight.W_600),
            muted(P, l["created_at"][11:16], 11.5),
            icon_btn(P, ft.Icons.UNDO_ROUNDED, lambda e, lid=l["id"]: remove_log(lid),
                     _("Remove this entry"), size=16),
        ], spacing=10))
    for s in sess:
        a = s["started_at"][11:16]
        b = s["ended_at"][11:16] if s["ended_at"] else "now"
        log_rows.append(ft.Row([
            ft.Icon(ft.Icons.LOGIN_ROUNDED, size=14, color=P.good),
            muted(P, _('Session {0} → {1}', a, b), 12.5, expand=True),
        ], spacing=10))
    journal = card(P, ft.Column([
        section(P, _("Today's journal"), icon=ft.Icons.HISTORY_ROUNDED),
        ft.Column(log_rows or [muted(P, _("Nothing logged yet. Check in, work, then press Done on a task."), 12.5)],
                  spacing=8),
    ], spacing=10))

    top = [b for b in (exception_banner(app), focus_strip(app)) if b]
    later = [b for b in (app.today_banner(), schedule_banner(app)) if b]
    header = app.header(_("Today"), _("Check in when you start, check out when you stop, press Done on what you worked on."),
                        [*([] if app.mobile else [capture_button(app)]),  # phones: floating button
                         ft.IconButton(icon=ft.Icons.EVENT_BUSY_ROUNDED, icon_color=P.muted,
                                       tooltip=_("Take an exception day (sick, holiday, exam)"),
                                       on_click=lambda e: exception_dialog(app))])
    hab = habits_mini(app)
    # on a phone the plan comes right after the clock; reminders follow it
    left = ([reveal(b, 0) for b in top] + [reveal(hero, 0), plan_section] + [reveal(b, 1) for b in later]
            if app.mobile else
            [reveal(b, 0) for b in top + later] + [reveal(hero, 0), plan_section])
    body = ft.ResponsiveRow([
        ft.Column(left, spacing=16, col={"xs": 12, "lg": 7}),
        ft.Column([reveal(status_card, 1), reveal(timeline, 2)] + ([reveal(hab, 3)] if hab else []) +
                  [reveal(journal, 3)], spacing=16, col={"xs": 12, "lg": 5}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)
    return app.scaffold(header, [body])
