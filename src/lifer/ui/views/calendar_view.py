"""Calendar screen: month view with goal bars, loads and scores, a day panel, and the Gantt timeline with draggable deadlines."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from ... import coach, planner, tracking
from ...db import d2s, s2d
from ...planner import fmt_min
from ...tasks import Tree
from ..components import (card, empty, field, fmt_date, health_pill, icon_btn, muted, pill, reveal, ring, section,
                          score_color, segmented)
from ..theme import EASE
from ...i18n import _, dt, arrow, month_name


def view(app) -> ft.Control:
    P, db = app.P, app.db
    mode = app.state.get("cal_mode", "month")
    tree = Tree(db)
    proj = planner.project(db, tree)

    def set_mode(e):
        app.state["cal_mode"] = e.control.selected[0]
        app.refresh(animate=True)

    toggle = segmented(P, [("month", _("Month")), ("timeline", _("Timeline"))], mode, set_mode)
    header = app.header(_("Calendar"), _("Objectives, deadlines, planned work and results."), [toggle])
    body = month(app, tree, proj) if mode == "month" else timeline(app, tree, proj)
    return app.scaffold(header, [body])


# ---------------------------------------------------------------------------
def month(app, tree, proj) -> ft.Control:
    P, db = app.P, app.db
    today = date.today()
    ym = app.state.get("cal_month", (today.year, today.month))
    y, m = ym
    sel = app.state.get("cal_sel", today)
    first = date(y, m, 1)
    grid_start = first - timedelta(days=first.weekday())
    weeks = 6
    days = [grid_start + timedelta(days=i) for i in range(weeks * 7)]
    lo, hi = d2s(days[0]), d2s(days[-1])

    worked = {s2d(r["day"]): r["m"] for r in db.q(
        "SELECT day, SUM(minutes) m FROM work_logs WHERE day BETWEEN ? AND ? GROUP BY day", (lo, hi))}
    scores = {s2d(r["day"]): r["score"] for r in db.q(
        "SELECT day, score FROM daily_reports WHERE day BETWEEN ? AND ?", (lo, hi))}
    cap = proj.capacity

    deadlines: dict[date, list] = {}
    for r in tree.roots:
        for t in r.walk():
            if t.due and (t.is_root or t.is_leaf):
                deadlines.setdefault(t.due, []).append(t)

    def nav(delta):
        yy, mm = y, m + delta
        if mm == 0:
            yy, mm = y - 1, 12
        elif mm == 13:
            yy, mm = y + 1, 1
        app.state["cal_month"] = (yy, mm)
        app.refresh(animate=True)

    def go_today(e):
        app.state["cal_month"] = (today.year, today.month)
        app.state["cal_sel"] = today
        app.refresh(animate=True)

    def pick(d):
        app.state["cal_sel"] = d
        if d.month != m:
            app.state["cal_month"] = (d.year, d.month)
        app.refresh()

    cell_h = 112 if not app.mobile else 64
    cells = []
    for d in days:
        in_month = d.month == m
        is_today = d == today
        is_sel = d == sel
        goals = [r for r in tree.roots if r.start and r.due and r.start <= d <= r.due]
        bars = []
        if not app.mobile:
            for r in goals[:3]:
                starts = d == r.start or d.weekday() == 0
                ends = d == r.due
                bars.append(ft.Container(
                    ft.Text(r.title if starts else "", size=10, color="#ffffff", max_lines=1, no_wrap=True,
                            overflow=ft.TextOverflow.CLIP, weight=ft.FontWeight.W_600),
                    height=13, bgcolor=P.soft(P.c(r.color), 0.45 if r.done else 0.95),
                    padding=ft.Padding.only(left=5),
                    border_radius=ft.BorderRadius.only(top_left=5 if d == r.start else 0,
                                                       bottom_left=5 if d == r.start else 0,
                                                       top_right=5 if ends else 0, bottom_right=5 if ends else 0),
                    margin=ft.Margin.only(left=0 if d != r.start else 3, right=0 if not ends else 3),
                    tooltip=f"{r.title}: {fmt_date(r.start)} {arrow()} {fmt_date(r.due)}"))
        else:
            bars.append(ft.Row([ft.Container(width=6, height=6, border_radius=3, bgcolor=P.c(r.color))
                                for r in goals[:4]], spacing=2))

        dl = [t for t in deadlines.get(d, []) if not t.done]
        foot = []
        if not app.mobile and len(goals) > 3:
            foot.append(muted(P, f"+{len(goals) - 3}", 10))
        if dl:
            foot.append(ft.Row([ft.Icon(ft.Icons.FLAG_ROUNDED, size=12, color=P.bad if d < today else P.warn),
                                ft.Text(str(len(dl)), size=10.5, color=P.text)], spacing=1, tight=True,
                               ))
        if d <= today:
            w = worked.get(d, 0)
            if w:
                foot.append(ft.Text(fmt_min(w), size=10.5, color=P.good, weight=ft.FontWeight.W_600))
        else:
            load = proj.load(d)
            if load and not app.mobile:
                foot.append(ft.Text(fmt_min(load), size=10.5, color=P.muted))
        sc = scores.get(d)
        num = ft.Container(
            ft.Text(str(d.day), size=12.5, weight=ft.FontWeight.W_700 if is_today else ft.FontWeight.W_500,
                    color="#ffffff" if is_today else (P.text if in_month else P.faint)),
            width=24, height=24, border_radius=12, alignment=ft.Alignment.CENTER,
            bgcolor=P.accent if is_today else None)
        top = [num, ft.Container(expand=True)]
        exk = cap.exceptions.get(d)
        if exk:
            lab, ic = coach.EXCEPTION_KINDS.get(exk, coach.EXCEPTION_KINDS["other"])
            lab = _(lab)
            top.append(ft.Icon(getattr(ft.Icons, ic), size=13, color=P.info, tooltip=_('{0} (exception day)', lab)))
        elif sc is not None and sc >= 0 and not app.mobile:
            col = score_color(P, sc)
            top.append(ft.Container(ft.Text(str(sc), size=9.5, weight=ft.FontWeight.W_700, color=col),
                                    padding=ft.Padding.symmetric(horizontal=5, vertical=1), border_radius=6,
                                    bgcolor=P.soft(col, 0.15), tooltip=_("Daily score")))
        elif cap.cap(d) == 0 and not app.mobile:
            top.append(ft.Icon(ft.Icons.NIGHTLIGHT_ROUND, size=11, color=P.faint, tooltip=_("No session")))

        def hover(e, is_sel=is_sel):
            if not is_sel:
                e.control.bgcolor = P.surface2 if e.data else (P.surface if e.control.data else P.bg)
                e.control.update()

        cells.append(ft.Container(
            ft.Column([ft.Row(top, spacing=2),
                       ft.Column(bars, spacing=2, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                       ft.Container(expand=True),
                       ft.Row(foot, spacing=6, alignment=ft.MainAxisAlignment.SPACE_BETWEEN)],
                      spacing=3, expand=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
            height=cell_h, expand=True, padding=ft.Padding.only(left=4, right=4, top=4, bottom=4),
            bgcolor=P.soft(P.accent, 0.12) if is_sel else (P.surface if in_month else P.bg), data=in_month,
            border=ft.Border.all(1, P.accent if is_sel else P.border), border_radius=8,
            on_click=lambda e, d=d: pick(d), on_hover=hover, animate=ft.Animation(150, EASE),
        ))
    week_rows = [ft.Row(cells[i * 7:(i + 1) * 7], spacing=4) for i in range(weeks)]
    dow = ft.Row([ft.Container(muted(P, n if not app.mobile else n[0], 11.5), expand=True,
                               alignment=ft.Alignment.CENTER) for n in
                  [_("Mon"), _("Tue"), _("Wed"), _("Thu"), _("Fri"), _("Sat"), _("Sun")]], spacing=4)
    nav_row = ft.Row([
        ft.Text(f"{month_name(m).capitalize()} {y}", size=20, weight=ft.FontWeight.W_700, color=P.text, expand=True),
        icon_btn(P, ft.Icons.CHEVRON_LEFT_ROUNDED, lambda e: nav(-1), _("Previous month")),
        ft.TextButton(_("Today"), on_click=go_today),
        icon_btn(P, ft.Icons.CHEVRON_RIGHT_ROUNDED, lambda e: nav(1), _("Next month")),
    ])
    legend = ft.Row([
        ft.Row([ft.Icon(ft.Icons.FLAG_ROUNDED, size=13, color=P.warn), muted(P, _("deadlines"), 11.5)], spacing=4, tight=True),
        ft.Row([ft.Text(fmt_min(120), size=11, color=P.good, weight=ft.FontWeight.W_600), muted(P, _("worked"), 11.5)], spacing=4, tight=True),
        ft.Row([ft.Text("2h", size=11, color=P.muted), muted(P, _("planned (projection)"), 11.5)], spacing=4, tight=True),
        ft.Row([ft.Container(ft.Text("85", size=9.5, color=P.good, weight=ft.FontWeight.W_700),
                             bgcolor=P.soft(P.good, 0.15), border_radius=5,
                             padding=ft.Padding.symmetric(horizontal=4)), muted(P, _("daily score"), 11.5)], spacing=4, tight=True),
    ], spacing=16, wrap=True)
    grid = reveal(card(P, ft.Column([nav_row, dow] + week_rows + [legend], spacing=4), padding=14, hover=False), 0)
    side = reveal(day_panel(app, tree, proj, sel, deadlines), 1)
    return ft.ResponsiveRow([
        ft.Container(grid, col={"xs": 12, "xl": 8}),
        ft.Container(side, col={"xs": 12, "xl": 4}),
    ], spacing=16, run_spacing=16, vertical_alignment=ft.CrossAxisAlignment.START)


def day_panel(app, tree, proj, d: date, deadlines) -> ft.Control:
    P, db = app.P, app.db
    today = date.today()
    items: list[ft.Control] = [
        ft.Text(dt(d, "%A"), size=13, color=P.muted),
        ft.Text(dt(d, "%B %d, %Y"), size=20, weight=ft.FontWeight.W_700, color=P.text),
    ]
    cap = proj.capacity
    slots = cap.slots(d)
    exk = cap.exceptions.get(d)
    if exk:
        lab, ic = coach.EXCEPTION_KINDS.get(exk, coach.EXCEPTION_KINDS["other"])
        lab = _(lab)
        items.append(pill(P, _('{0} — exception day, not scored', lab), P.info, getattr(ft.Icons, ic)))
    elif slots:
        items.append(ft.Row([pill(P, f"{s.start // 60:02d}:{s.start % 60:02d}–{s.end // 60:02d}:{s.end % 60:02d}",
                                  P.accent, ft.Icons.LOCK_ROUNDED) for s in slots], wrap=True, spacing=6))
    else:
        items.append(pill(P, _("No locked session") if cap.has_plan(d) else _('Default capacity {0}', fmt_min(cap.cap(d))),
                          P.muted, ft.Icons.SCHEDULE_ROUNDED))

    if d < today:
        rep = tracking.get_report(db, d)
        if rep.get("score") is not None:
            items.append(ft.Container(ft.Row([
                ring(P, (rep["score"] or 0) / 100, 64, P.good if rep["score"] >= 80 else P.warn, 6,
                     label=str(rep["score"])),
                ft.Column([ft.Text(tracking.verdict_text(rep), size=13, color=P.text),
                           muted(P, _('{0} worked of {1} planned', fmt_min(rep['worked']), fmt_min(rep['planned'])), 12)],
                          spacing=4, expand=True)], spacing=14), padding=ft.Padding.symmetric(vertical=6)))
        items.append(ft.TextButton(_("Open full report"), icon=ft.Icons.SUMMARIZE_ROUNDED,
                                   on_click=lambda e: (app.state.update(report_day=d), app.navigate("reports"))))

    dl = deadlines.get(d, [])
    if dl:
        items.append(section(P, _("Deadlines"), icon=ft.Icons.FLAG_ROUNDED))
        for t in dl:
            st, _slack = proj.health(t)
            items.append(ft.Row([ft.Container(width=8, height=8, border_radius=4, bgcolor=P.c(t.color)),
                                 ft.Text(t.title + (_("  (grand task)") if t.is_root else ""), size=13, color=P.text,
                                         expand=True), health_pill(P, st)], spacing=8))

    if d <= today:
        plan = planner.get_plan(db, d) or {}
        label = _("Planned (frozen)")
    else:
        plan = proj.daily.get(d, {})
        label = _("Planned (projection)")
    if plan:
        items.append(section(P, f"{label} · {fmt_min(sum(plan.values()))}", icon=ft.Icons.CHECKLIST_ROUNDED))
        for tid, mm in sorted(plan.items(), key=lambda x: -x[1]):
            t = tree.get(tid)
            if not t:
                continue
            items.append(ft.Row([ft.Container(width=4, height=26, border_radius=2, bgcolor=P.c(t.color)),
                                 ft.Column([ft.Text(t.title, size=13, color=P.text, max_lines=1,
                                                    overflow=ft.TextOverflow.ELLIPSIS),
                                            muted(P, t.root.title, 11, max_lines=1)], spacing=0, expand=True),
                                 ft.Text(fmt_min(mm), size=13, color=P.text, weight=ft.FontWeight.W_600)], spacing=10))
    logs = tracking.logs_of(db, d)
    if logs:
        items.append(section(P, _('Worked · {0}', fmt_min(sum(l['minutes'] for l in logs))), icon=ft.Icons.TIMER_OUTLINED))
        agg = {}
        for l in logs:
            agg[l["title"]] = agg.get(l["title"], 0) + l["minutes"]
        for k, v in agg.items():
            items.append(ft.Row([ft.Icon(ft.Icons.CHECK_ROUNDED, size=14, color=P.good),
                                 ft.Text(k, size=13, color=P.text, expand=True), muted(P, fmt_min(v), 12.5)],
                                spacing=8))
    if not (dl or plan or logs):
        items.append(empty(P, ft.Icons.EVENT_AVAILABLE_ROUNDED, _("Free day"), _("Nothing planned or due.")))
    if d >= today:
        from ..features import exception_dialog
        from ..dialogs import task_dialog
        items.append(ft.TextButton(_("New grand task starting here"), icon=ft.Icons.ADD_ROUNDED,
                                   on_click=lambda e: task_dialog(app, initial_start=d)))

        def cancel(e):
            try:
                coach.remove_exception(db, d)
            except ValueError as ex:
                app.toast(str(ex), "warn")
                return
            app.refresh()

        items.append(ft.TextButton(_("Cancel the exception day"), icon=ft.Icons.EVENT_AVAILABLE_ROUNDED, on_click=cancel)
                     if exk else
                     ft.TextButton(_("Take this day off (exception)"), icon=ft.Icons.EVENT_BUSY_ROUNDED,
                                   on_click=lambda e: exception_dialog(app, d)))
    return card(P, ft.Column(items, spacing=10), padding=18, hover=False)


# ---------------------------------------------------------------------------
def deadline_grip(app, t, xs: float, width: float, color: str, dw: int, row_h: int) -> list[ft.Control]:
    """Drag the end of a goal's bar to move its deadline (recorded with a reason, like any extension)."""
    P, db = app.P, app.db
    st = {"dx": 0.0}
    bar_w = width
    tag = ft.Container(ft.Text("", size=11, color="#ffffff", weight=ft.FontWeight.W_700),
                       left=xs + width + 6, top=6, padding=ft.Padding.symmetric(horizontal=6, vertical=3),
                       border_radius=6, bgcolor=P.accent, visible=False)
    ghost = ft.Container(left=xs, top=7, width=width, height=row_h - 14, border_radius=6,
                         border=ft.Border.all(1.5, P.accent), visible=False)

    def days():
        return round(st["dx"] / dw)

    def new_due():
        return max(t.start or date.today(), t.due + timedelta(days=days()))

    def down(e):  # measure from where the pointer went down (drag updates start only after a few pixels)
        st["x0"] = e.global_position.x if e.global_position else None
        st["dx"] = 0.0

    def update(e):
        if st.get("x0") is not None and e.global_position:
            st["dx"] = e.global_position.x - st["x0"]
        else:
            st["dx"] += e.primary_delta or 0
        w = max(dw * 0.6, bar_w + days() * dw)
        ghost.width, ghost.visible = w, True
        grip.left = xs + w - 10
        tag.left, tag.visible = xs + w + 6, True
        tag.content.value = fmt_date(new_due())
        app.update()

    def end(e):
        nd = new_due()
        if nd == t.due:
            ghost.visible = tag.visible = False
            grip.left = xs + bar_w - 10
            app.update()
            return
        reason = field(P, _("Why? (kept in the goal's history)"), "", autofocus=True)

        def save(e=None):
            coach.extend_deadline(db, t.id, nd, (reason.value or "").strip())
            app.close_dialog()
            app.refresh()
            app.toast(_('Deadline of “{0}” moved to {1}', t.title, fmt_date(nd)), "good")
        reason.on_submit = save

        def cancel(e=None):
            app.close_dialog()
            app.refresh()
        app.dialog(_("Move the deadline?"), ft.Column([
            ft.Text(f"{t.title}:  {fmt_date(t.due)} {arrow()} {fmt_date(nd)}", size=14, color=P.text,
                    weight=ft.FontWeight.W_600),
            muted(P, _("Later than before: the plan spreads the remaining work over more days.") if nd > t.due else
                  _("Earlier than before: expect more work per day."), 12.5),
            reason], spacing=12, tight=True), [
            ft.TextButton(_("Cancel"), on_click=cancel),
            ft.Button(content=_("Move deadline"), on_click=save,
                      style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff",
                                           shape=ft.RoundedRectangleBorder(radius=10))),
        ], icon=ft.Icons.EVENT_REPEAT_ROUNDED)

    grip = ft.GestureDetector(
        content=ft.Container(ft.Container(width=3, height=12, bgcolor="#ffffff", border_radius=2, opacity=0.8),
                             width=10, height=row_h - 14, border_radius=5, bgcolor=P.soft(color, 0.95),
                             alignment=ft.Alignment.CENTER, tooltip=_("Drag to move the deadline")),
        left=xs + width - 10, top=7, mouse_cursor=ft.MouseCursor.RESIZE_LEFT_RIGHT, drag_interval=40,
        on_horizontal_drag_down=down, on_horizontal_drag_update=update, on_horizontal_drag_end=end)
    return [ghost, grip, tag]


def timeline(app, tree, proj) -> ft.Control:
    P = app.P
    today = date.today()
    roots = [r for r in tree.roots if r.start and r.due and (not r.done or (r.due >= today - timedelta(days=14)))]
    if not roots:
        return card(P, empty(P, ft.Icons.VIEW_TIMELINE_ROUNDED, _("Nothing to show"),
                             _("Grand tasks with a start and a deadline appear here as a Gantt timeline.")))
    start = min(min(r.start for r in roots), today) - timedelta(days=2)
    end = max(max(r.due for r in roots), today) + timedelta(days=3)
    if (end - start).days > 150:
        end = start + timedelta(days=150)
    ndays = (end - start).days + 1
    dw = 26 if not app.mobile else 18
    W = ndays * dw
    row_h = 36
    label_w = 230 if not app.mobile else 140

    rows = []
    for r in roots:
        for t in r.walk():
            if t.depth > 2:
                continue
            rows.append(t)

    def x_of(d):
        return max(0, (d - start).days) * dw

    # background: weekends + today line
    bg = []
    for i in range(ndays):
        d = start + timedelta(days=i)
        if d.weekday() >= 5:
            bg.append(ft.Container(left=i * dw, top=0, width=dw, height=row_h * len(rows) + 40,
                                   bgcolor=P.soft(P.muted, 0.06)))
    bg.append(ft.Container(left=x_of(today) + dw / 2, top=0, width=2, height=row_h * len(rows) + 40,
                           bgcolor=P.soft(P.bad, 0.8), tooltip=_("Today")))
    # header (dates)
    head = []
    for i in range(ndays):
        d = start + timedelta(days=i)
        head.append(ft.Container(
            ft.Column([ft.Text(dt(d, "%b") if d.day == 1 or i == 0 else "", size=9.5, color=P.accent,
                               weight=ft.FontWeight.W_700),
                       ft.Text(str(d.day), size=10.5, color=P.text if d == today else P.muted,
                               weight=ft.FontWeight.W_700 if d == today else None)],
                      spacing=0, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True),
            left=i * dw, top=0, width=dw, height=36, alignment=ft.Alignment.CENTER))
    bar_rows = []
    for t in rows:
        s_, e_ = t.start or t.eff_start, t.due or t.eff_due
        items = []
        if s_ and e_:
            xs, xe = x_of(max(s_, start)), x_of(min(e_, end)) + dw
            width = max(dw * 0.6, xe - xs)
            color = P.c(t.color)
            st, slack = proj.health(t)
            items.append(ft.Container(
                ft.Stack([
                    ft.Container(width=width * max(0.0, min(1.0, t.progress)), height=row_h - 14,
                                 bgcolor=color, border_radius=6),
                ]),
                left=xs, top=7, width=width, height=row_h - 14, border_radius=6,
                bgcolor=P.soft(color, 0.30 if not t.done else 0.18),
                border=ft.Border.all(1.5, P.bad if st in ("at_risk", "overdue") and not t.done else P.soft(color, 0.9)),
                tooltip=f"{t.title}\n{fmt_date(s_)} {arrow()} {fmt_date(e_)} · {round(t.progress * 100)}% · "
                        f"{fmt_min(t.total_est)}" + (_('\nprojected finish {0}', fmt_date(proj.finish_of(t)))
                                                     if not t.done and proj.finish_of(t) else ""),
            ))
            if t.is_root and not t.done and t.due and t.due <= end:
                items += deadline_grip(app, t, xs, width, color, dw, row_h)
            f = proj.finish_of(t)
            if f and not t.done and start <= f <= end:
                items.append(ft.Container(left=x_of(f) + dw / 2 - 5, top=row_h / 2 - 5, width=10, height=10,
                                          rotate=0.785, bgcolor=P.text if f <= e_ else P.bad,
                                          tooltip=_('Projected finish {0}', fmt_date(f))))
        bar_rows.append(ft.Container(ft.Stack(items, width=W, height=row_h), height=row_h,
                                     border=ft.Border.only(bottom=ft.BorderSide(1, P.soft(P.border, 0.5)))))
    chart = ft.Stack(bg + [ft.Column([ft.Stack(head, width=W, height=36)] + bar_rows, spacing=0)], width=W)
    labels = [ft.Container(height=36)]
    for t in rows:
        labels.append(ft.Container(ft.Row([
            ft.Container(width=t.depth * 14),
            ft.Container(width=8, height=8, border_radius=2 if t.is_root else 4, bgcolor=P.c(t.color)),
            ft.Text(t.title, size=12.5 if t.depth else 13.5, color=P.text if not t.done else P.muted,
                    weight=ft.FontWeight.W_600 if t.is_root else None, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS, expand=True)], spacing=6),
            height=row_h, border=ft.Border.only(bottom=ft.BorderSide(1, P.soft(P.border, 0.5)))))
    legend = ft.Row([
        ft.Row([ft.Container(width=18, height=8, bgcolor=P.c(0), border_radius=3), muted(P, _("progress"), 11.5)], spacing=5, tight=True),
        ft.Row([ft.Container(width=8, height=8, bgcolor=P.text, rotate=0.785), muted(P, _("projected finish"), 11.5)],
               spacing=6, tight=True),
        ft.Row([ft.Container(width=18, height=8, border=ft.Border.all(1.5, P.bad), border_radius=3),
                muted(P, _("at risk"), 11.5)], spacing=5, tight=True),
        ft.Row([ft.Container(width=2, height=12, bgcolor=P.bad), muted(P, _("today"), 11.5)], spacing=5, tight=True),
    ], spacing=18, wrap=True)
    return reveal(card(P, ft.Column([
        legend,
        ft.Row([
            ft.Column(labels, spacing=0, width=label_w),
            ft.Row([chart], scroll=ft.ScrollMode.AUTO, expand=True),
        ], vertical_alignment=ft.CrossAxisAlignment.START, spacing=8),
    ], spacing=12), padding=16, hover=False), 0)
