"""Dialogs shared by several views: create/edit task, log work."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Optional

import flet as ft

from .. import planner, tasks, tracking
from ..planner import fmt_min
from ..tasks import PRIORITIES, Task, Tree
from .components import date_button, field, muted, segmented
from .theme import SERIES_NAMES
from ..i18n import _, N_, dt

PRIO_ICON_COLORS = ["bad", "warn", "info", "faint"]


def prio_icon(P, p: int, size=16) -> ft.Control:
    """A small flag for urgent / high, a faint arrow for low, nothing for medium (the usual case)."""
    p = max(0, min(3, p))
    if p == 2:
        return ft.Container(visible=False)
    color = getattr(P, PRIO_ICON_COLORS[p])
    icon = [ft.Icons.FLAG_ROUNDED, ft.Icons.OUTLINED_FLAG_ROUNDED, None, ft.Icons.SOUTH_ROUNDED][p]
    return ft.Icon(icon, size=size - 1 if p == 3 else size, color=color,
                   tooltip=_('{0} priority', _(PRIORITIES[p])))


def _parse_hours(s: str) -> Optional[int]:
    s = (s or "").strip().lower().replace(",", ".")
    if not s:
        return None
    try:
        if "h" in s:
            h, _sep, m = s.partition("h")
            return int(round(float(h or 0) * 60 + float(m or 0)))
        if s.endswith("m"):
            return int(float(s[:-1]))
        return int(round(float(s) * 60))
    except ValueError:
        return None


def task_dialog(app, task: Optional[Task] = None, parent_id: Optional[int] = None,
                on_saved: Optional[Callable[[int], None]] = None, initial_title: str = "",
                initial_start: Optional[date] = None):
    P, db = app.P, app.db
    tree = Tree(db)
    parent = tree.get(parent_id) if parent_id else (task.parent if task else None)
    is_root = parent is None
    has_children = bool(task and task.children)
    st = {
        "color": task.color if task else (len(tree.roots) % 8),
        "priority": task.priority if task else 2,
        "start": task.start if task else ((initial_start or date.today()) if is_root else None),
        "due": task.due if task else None,
        "manual": task.manual if task else False,
        "mode": task.mode if task else ("seq" if is_root else "par"),
    }
    title = field(P, _("Title"), task.title if task else initial_title, autofocus=True)
    desc = field(P, _("Description (optional)"), task.description if task else "", multiline=True, min_lines=1,
                 max_lines=4)
    est_default = "" if not task else (f"{task.est_minutes / 60:g}")
    est = field(P, _("Estimated effort (hours)") if not is_root else _("Total effort estimate (hours)"), est_default,
                hint_text=_("e.g. 1.5  or  1h30"), keyboard_type=ft.KeyboardType.NUMBER)
    est_chips = ft.Row([
        ft.TextButton(t, on_click=lambda e, v=v: (setattr(est, "value", v), est.update()),
                      style=ft.ButtonStyle(color=P.muted, padding=6))
        for t, v in ((fmt_min(30), "0.5"), (fmt_min(60), "1"), (fmt_min(120), "2"), (fmt_min(300), "5"),
                     (fmt_min(600), "10"))
    ], spacing=0, wrap=True)
    est_box = ft.Column([est, est_chips], visible=not has_children, spacing=4,
                        horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
    if has_children:
        est_info = muted(P, _('Effort = sum of sub tasks: {0}', fmt_min(task.total_est)), 12.5)
    else:
        est_info = ft.Container()

    # colour (grand tasks only)
    swatches = ft.Row(spacing=8, wrap=True)

    def draw_swatches():
        swatches.controls = [
            ft.Container(width=28, height=28, border_radius=14, bgcolor=P.c(i), tooltip=_(SERIES_NAMES[i]),
                         border=ft.Border.all(3, P.text) if st["color"] == i else None,
                         on_click=lambda e, i=i: pick_color(i), animate=ft.Animation(150))
            for i in range(8)]

    def pick_color(i):
        st["color"] = i
        draw_swatches()
        swatches.update()

    draw_swatches()

    prio = segmented(P, [(str(i), _(n)) for i, n in enumerate(PRIORITIES)], str(st["priority"]),
                     on_change=lambda e: st.update(priority=int(e.control.selected[0])))
    mode = segmented(P, [("seq", _("Phases one after another")), ("par", _("In parallel"))], st["mode"],
                     on_change=lambda e: st.update(mode=e.control.selected[0]))

    due_holder = ft.Container()
    hint = muted(P, "", 12)

    def set_start(d):
        st["start"] = d

    def set_due(d):
        st["due"] = d

    def draw_dates():
        due_holder.content = ft.Row([
            date_button(P, app.page, _("Start"), st["start"], set_start),
            date_button(P, app.page, _("Deadline"), st["due"], set_due),
        ], spacing=10)

    def auto_due(e):
        m = _parse_hours(est.value) or (task.total_est if task else 0)
        if not m:
            hint.value = _("Enter an effort estimate first, then I can compute a realistic deadline.")
            hint.color = P.warn
        else:
            d = planner.suggest_due(db, st["start"] or date.today(), m)
            st["due"] = d
            draw_dates()
            hint.value = (_('Fits your current workload and schedule (+15% buffer): {0}. Sub-task deadlines are computed from it.', dt(d, '%a %b %d')))
            hint.color = P.good
        due_holder.update()
        hint.update()

    draw_dates()
    manual_sw = ft.Switch(label=_("Fixed dates (otherwise computed automatically)"), value=st["manual"],
                          active_color=P.accent, label_text_style=ft.TextStyle(color=P.text, size=13))

    def toggle_manual(e):
        st["manual"] = manual_sw.value
        due_holder.visible = st["manual"]
        auto_info.visible = not st["manual"]
        due_holder.update()
        auto_info.update()

    manual_sw.on_change = toggle_manual

    auto_text = _("Deadline computed from the parent window and its effort share.")
    if task and task.start and task.due:
        auto_text = _('Auto: {0} → {1}. {2}', dt(task.start, '%b %d'), dt(task.due, '%b %d'), auto_text)
    auto_info = ft.Row([ft.Icon(ft.Icons.AUTO_AWESOME_ROUNDED, size=16, color=P.accent2),
                        muted(P, auto_text, 12.5, expand=True)], spacing=8)

    body: list[ft.Control] = [title, desc]
    if is_root:
        body += [muted(P, _("Colour"), 12), swatches,
                 ft.Column([due_holder,
                            ft.Row([ft.TextButton(_("Compute deadline for me"), icon=ft.Icons.AUTO_AWESOME_ROUNDED,
                                                  on_click=auto_due)], spacing=0), hint], spacing=4)]
        if not has_children:
            body += [est_box]
        else:
            body += [est_info]
    else:
        body += [est_box, est_info, manual_sw, auto_info, due_holder]
        due_holder.visible = st["manual"]
        auto_info.visible = not st["manual"]
    body += [muted(P, _("Priority"), 12), prio, muted(P, _("Sub tasks are done…"), 12), mode]

    err = ft.Text("", color=P.bad, size=12.5)
    body.append(err)

    def save(e):
        t = (title.value or "").strip()
        if not t:
            err.value = _("Give it a title.")
            err.update()
            return
        m = _parse_hours(est.value)
        if not has_children and (m is None or m <= 0):
            if is_root and est.value.strip() == "":
                m = 60
            else:
                err.value = _("Effort must be a positive number of hours (e.g. 1.5).")
                err.update()
                return
        if is_root or st["manual"]:
            if not st["start"] or not st["due"]:
                if is_root and st["start"] and not st["due"]:
                    st["due"] = planner.suggest_due(db, st["start"], m or 60)
                else:
                    err.value = _("Pick both a start and a deadline.")
                    err.update()
                    return
            if st["due"] < st["start"]:
                err.value = _("The deadline is before the start.")
                err.update()
                return
        kw = dict(description=desc.value or "", priority=st["priority"], mode=st["mode"])
        if m is not None and not has_children:
            kw["est_minutes"] = m
        if is_root:
            kw.update(color=st["color"], start=st["start"], due=st["due"])
        else:
            kw["manual"] = st["manual"]
            if st["manual"]:
                kw.update(start=st["start"], due=st["due"])
        try:
            if task:
                if not is_root and not st["manual"]:
                    kw.update(start=None, due=None)
                tasks.update_task(db, task.id, title=t, **kw)
                tid = task.id
            else:
                tid = tasks.create_task(db, t, parent_id, **kw)
        except Exception as ex:
            err.value = str(ex)
            err.update()
            return
        app.close_dialog()
        app.toast(_("Saved") if task else (_("Grand task created") if is_root else _("Sub task added")), "good")
        if on_saved:
            on_saved(tid)
        else:
            app.refresh()

    title.on_submit = est.on_submit = save  # Enter saves
    heading = ((_("Edit grand task") if is_root else _("Edit sub task")) if task
               else (_("New grand task") if is_root else _("New sub task")))
    if parent and not task:
        heading += _(' in “{0}”', parent.title)
    app.dialog(heading, ft.Column(body, spacing=12, tight=True,
                                  horizontal_alignment=ft.CrossAxisAlignment.STRETCH), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        ft.Button(content=_("Save"), icon=ft.Icons.CHECK_ROUNDED, on_click=save,
                  style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff", icon_color="#ffffff",
                                       shape=ft.RoundedRectangleBorder(radius=10))),
    ], icon=ft.Icons.FLAG_ROUNDED if is_root else ft.Icons.SUBDIRECTORY_ARROW_RIGHT_ROUNDED, width=560)


def log_dialog(app, task_id: Optional[int] = None, suggested: Optional[int] = None, finish_default: bool = False,
               title_text: str = N_("Log work"), day: Optional[date] = None):
    """Register how long you worked on a task (and optionally finish it).

    The minutes are never pre-filled from the plan or the estimate: only real data is suggested
    (time checked in but not yet logged, or the session that was just closed)."""
    P, db = app.P, app.db
    tree = Tree(db)
    leaves = [t for t in tree.leaves() if not t.done]
    today = date.today()
    st = {"task": task_id, "day": today}
    if day and day < today and tracking.log_open_day() <= day:  # opened for yesterday (morning recap)
        st["day"] = day
    t0 = tree.get(task_id) if task_id else None

    picker = None
    if not task_id:
        picker = ft.Dropdown(
            label=_("Task"), options=[ft.DropdownOption(key=str(t.id), text=" › ".join(t.path + [t.title]))
                                   for t in leaves],
            on_select=lambda e: st.update(task=int(e.control.value)), border_radius=10, filled=True,
            fill_color=P.surface2, border_color=P.border, menu_height=320, expand=True, enable_filter=True,
            editable=True)

    auto_suggested = suggested is None
    if suggested is None:
        suggested = tracking.unlogged_minutes(db)
    hint = (_('Pre-filled with your checked-in time not logged yet ({0}). Change it if needed.', fmt_min(suggested))
            if suggested else _("How long did you really work on it? (0 if you only want to mark it finished)"))
    minutes = field(P, _("Minutes you really worked"), str(min(suggested, 960)) if suggested else "",
                    keyboard_type=ft.KeyboardType.NUMBER, suffix=ft.Text(_("min"), color=P.muted),
                    hint_text=_("e.g. 45"), hint_style=ft.TextStyle(color=P.faint))
    minutes_hint = muted(P, hint, 12)
    chips = ft.Row([ft.TextButton(fmt_min(v), on_click=lambda e, v=v: (setattr(minutes, "value", str(v)),
                                                                     minutes.update()),
                                  style=ft.ButtonStyle(color=P.muted, padding=6))
                    for v in (15, 30, 45, 60, 90, 120, 180)], spacing=0, wrap=True)
    finished = ft.Checkbox(label=_("This task is completely finished"), value=finish_default, active_color=P.good,
                           label_style=ft.TextStyle(color=P.text, size=13.5))
    blocker = tracking.finish_blocker(db, task_id) if task_id else None
    if blocker:
        finished.value, finished.disabled = False, True
        finished.label = _("Can't be finished yet: finish “{0}” first (the phase before)", blocker.title)
    note = field(P, _("Note (optional)"), "")
    err = ft.Text("", color=P.bad, size=12.5)

    # Until noon, forgotten work of yesterday can still be logged.
    day_pick = None
    yesterday = today - timedelta(days=1)
    if tracking.log_open_day() <= yesterday:
        def pick_day(e):
            st["day"] = yesterday if e.control.selected[0] == "y" else today
            if auto_suggested:
                m = tracking.unlogged_minutes(db, st["day"])
                minutes.value = str(min(m, 960)) if m else ""
                minutes.update()
        day_pick = ft.Column([
            segmented(P, [("t", _("Today")), ("y", _("Yesterday"))], "y" if st["day"] != today else "t", pick_day),
            muted(P, _("Forgot something? Yesterday stays open until 12:00."), 12)], spacing=4, tight=True)

    info = []
    if t0:
        left = max(0, t0.est_minutes - t0.own_logged)
        info = [ft.Container(ft.Column([
            ft.Text(t0.title, size=15, weight=ft.FontWeight.W_600, color=P.text),
            muted(P, (" › ".join(t0.path) + "  ·  " if t0.path else "") +
                  _('estimated {0}, logged {1}, ~{2} left', fmt_min(t0.est_minutes), fmt_min(t0.own_logged), fmt_min(left)), 12.5),
        ], spacing=2, tight=True), padding=12, bgcolor=P.surface2, border_radius=10)]

    def save(e):
        tid = st["task"]
        if not tid:
            err.value = _("Choose a task.")
            err.update()
            return
        raw = (minutes.value or "").strip()
        if raw == "":
            err.value = _("Enter the minutes you really worked (0 if none).")
            err.update()
            return
        try:
            m = int(float(raw))
        except ValueError:
            m = -1
        if m < 0 or m > 16 * 60:
            err.value = _("Minutes must be between 0 and 960.")
            err.update()
            return
        if m == 0 and not finished.value:
            err.value = _("Enter the time you worked.")
            err.update()
            return
        if m > 0 or note.value:
            try:
                tracking.log_work(db, tid, m, day=st["day"], note=note.value or "")
            except ValueError as ex:  # noon passed while the dialog was open
                err.value = str(ex)
                err.update()
                return
        app.haptic("medium" if finished.value else "light")
        earned, blocked = [], ""
        if finished.value:
            try:
                earned = tracking.complete_task(db, tid)
            except tracking.OrderError as ex:
                blocked = str(ex)
        app.close_dialog()
        app.refresh()
        if earned:
            app.rewards_feedback(earned)
        if blocked:
            app.toast(_('Logged {0}, but not marked finished. {1}', fmt_min(m), blocked), "warn")
        elif not _planned_today(db, tid) and tracking.open_today(db):
            app.toast(_('Logged {0}. ', fmt_min(m)) + tracking.today_reminder(db), "warn")
        elif not earned:
            app.toast(_('Logged {0}', fmt_min(m)) + (_(" · task finished") if finished.value else ""), "good")

    minutes.on_submit = note.on_submit = save  # Enter saves
    body = info + ([ft.Row([picker])] if picker else []) + ([day_pick] if day_pick else []) + [minutes, minutes_hint, chips, finished, note, err]
    app.dialog(_(title_text), ft.Column(body, spacing=10, tight=True,
                                     horizontal_alignment=ft.CrossAxisAlignment.STRETCH), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        ft.Button(content=_("Save"), icon=ft.Icons.CHECK_ROUNDED, on_click=save,
                  style=ft.ButtonStyle(bgcolor=P.good, color="#ffffff", icon_color="#ffffff",
                                       shape=ft.RoundedRectangleBorder(radius=10))),
    ], icon=ft.Icons.TIMER_OUTLINED, width=480)


def reopen_with_feedback(app, task_id: int):
    n = tracking.reopen_task(app.db, task_id)
    app.refresh()
    app.toast(_("Reopened") + (_(' ({0} tasks, including sub tasks / parents)', n) if n > 1 else "")
              + _(". Any reward for finishing it was taken back.") if n else _("Already open"), "info")


def _planned_today(db, task_id: int) -> bool:
    from datetime import date as _date
    from ..planner import get_plan
    return task_id in (get_plan(db, _date.today()) or {})


def complete_with_feedback(app, task_id: int):
    try:
        earned = tracking.complete_task(app.db, task_id)
    except tracking.OrderError as ex:
        app.toast(str(ex), "warn")
        return
    app.refresh()
    if earned:
        app.rewards_feedback(earned)
    if not _planned_today(app.db, task_id) and tracking.open_today(app.db):
        app.remind_today()
    elif not earned:
        app.toast(_("Marked as done"), "good", undo=lambda: tracking.reopen_task(app.db, task_id))
