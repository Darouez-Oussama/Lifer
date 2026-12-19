"""UI for the planning helpers shared by several views: focus timer, exception days, energy rating,
notes & links, quick-capture inbox, warning banners and helper cards."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Callable, Optional

import flet as ft

from .. import coach, habits, notes, tasks
from ..planner import fmt_min
from ..tasks import Task, Tree
from .components import banner, bar, card, date_button, field, icon_btn, muted, pill, section
from .theme import EASE
from ..i18n import _, N_, dt, plural, arrow, stored


def _btn(P, text, on_click, color=None, icon=None) -> ft.Button:
    return ft.Button(content=text, icon=icon, on_click=on_click,
                     style=ft.ButtonStyle(bgcolor=color or P.accent, color="#ffffff", icon_color="#ffffff",
                                          shape=ft.RoundedRectangleBorder(radius=10), elevation=0))


def _fmt_secs(secs: int) -> str:
    return f"{secs // 3600:d}:{secs % 3600 // 60:02d}:{secs % 60:02d}"


# ---------------------------------------------------------------------------
# focus timer
# ---------------------------------------------------------------------------
def focus_button(app, tid: int, size=18) -> ft.IconButton:
    st = coach.timer_state(app.db)
    here = bool(st and st[0] == tid)
    P = app.P
    return icon_btn(P, ft.Icons.STOP_CIRCLE_ROUNDED if here else ft.Icons.PLAY_CIRCLE_OUTLINE_ROUNDED,
                    lambda e: stop_focus(app) if here else start_focus(app, tid),
                    _("Stop the focus timer and log the time") if here else _("Start a focus timer on this task"),
                    color=P.bad if here else P.accent, size=size)


def toggle_focus(app, tid: int):
    st = coach.timer_state(app.db)
    stop_focus(app) if st and st[0] == tid else start_focus(app, tid)


def swipeable(app, content: ft.Control, right=None, left=None) -> ft.Control:
    """Phone gesture: swipe right / left on a card to run an action; the card snaps back.

    right / left: (icon, label, color, action, keep) — keep=False lets the card fly away (e.g. discard)."""
    if not app.mobile or not (right or left):
        return content
    P = app.P

    def bg(spec, align):
        icon, label, color, _fn, _keep = spec
        row = [ft.Icon(icon, color="#ffffff", size=22), ft.Text(label, color="#ffffff", size=13.5,
                                                                 weight=ft.FontWeight.W_600)]
        return ft.Container(ft.Row(row if align == "start" else row[::-1], spacing=8,
                                   alignment=ft.MainAxisAlignment.START if align == "start" else
                                   ft.MainAxisAlignment.END),
                            bgcolor=color, border_radius=16, padding=ft.Padding.symmetric(horizontal=20))

    async def confirm(e):
        spec = right if e.direction == ft.DismissDirection.START_TO_END else left
        keep = spec[4] if spec else True
        app.haptic()
        await e.control.confirm_dismiss(not keep)
        if spec and keep:
            spec[3]()

    def dismissed(e):
        spec = right if e.direction == ft.DismissDirection.START_TO_END else left
        if spec:
            spec[3]()

    direction = (ft.DismissDirection.HORIZONTAL if right and left else
                 ft.DismissDirection.START_TO_END if right else ft.DismissDirection.END_TO_START)
    return ft.Dismissible(content, dismiss_direction=direction,
                          background=bg(right, "start") if right else ft.Container(),
                          secondary_background=bg(left, "end") if left else ft.Container(),
                          dismiss_thresholds={ft.DismissDirection.START_TO_END: 0.3,
                                              ft.DismissDirection.END_TO_START: 0.3},
                          on_confirm_dismiss=confirm, on_dismiss=dismissed)


def start_focus(app, tid: int):
    db = app.db
    app._notif_dirty = True  # pomodoro break alerts are scheduled with the other reminders
    prev = coach.stop_timer(db) if coach.timer_state(db) else None
    checked_in = coach.start_timer(db, tid)
    t = Tree(db).get(tid)
    app.refresh()
    app.toast(_('Focus timer started: {0}', t.title if t else '') + (_(" · checked in for you") if checked_in else ""),
              "good")
    if prev and prev[1] > 0:
        from .dialogs import log_dialog
        log_dialog(app, prev[0], suggested=prev[1], title_text=_("Log the previous focus timer"))


def stop_focus(app):
    app._notif_dirty = True
    r = coach.stop_timer(app.db)
    app.refresh()
    if r:
        from .dialogs import log_dialog
        log_dialog(app, r[0], suggested=r[1], title_text=_("Focus done — log it"))


def focus_strip(app) -> Optional[ft.Control]:
    """Live card of the running focus timer (Today / Dashboard)."""
    P, db = app.P, app.db
    st = coach.timer_state(db)
    if not st:
        return None
    tid, started = st
    t = Tree(db).get(tid)
    if not t or t.done:
        coach.stop_timer(db)
        return None
    elapsed = ft.Text("", size=26, weight=ft.FontWeight.W_700, color=P.text)
    dot = ft.Container(width=10, height=10, border_radius=5, bgcolor=P.good,
                       animate_opacity=ft.Animation(900, ft.AnimationCurve.EASE_IN_OUT))
    pomo = coach.timer_is_pomodoro(db)
    label = muted(P, _("Focus timer"), 12)
    ring_ = ft.ProgressRing(value=0, width=42, height=42, stroke_width=4, color=P.good, bgcolor=P.soft(P.good, 0.15))
    icon = ft.Icon(ft.Icons.CENTER_FOCUS_STRONG_ROUNDED, color=P.good, size=20)
    seen = {"phase": None}

    def tick():
        secs = max(0, int((datetime.now() - started).total_seconds()))
        dot.opacity = 0.3 if secs % 2 else 1
        if not pomo:
            elapsed.value = _fmt_secs(secs)
            return
        phase, n, left, frac = coach.pomodoro_phase(secs)
        elapsed.value = _fmt_secs(left)
        ring_.value = frac
        col = P.good if phase == "work" else P.info
        ring_.color, icon.color, dot.bgcolor = col, col, col
        icon.icon = ft.Icons.CENTER_FOCUS_STRONG_ROUNDED if phase == "work" else ft.Icons.FREE_BREAKFAST_ROUNDED
        label.value = (_('Focus · round {0}', n) if phase == "work" else _('Break · {0} min', coach.POMO_BREAK))
        if seen["phase"] and seen["phase"] != phase:  # the phase just changed while you're looking
            app.haptic("heavy")
            app.toast(_("Break time — stand up, breathe, drink some water") if phase == "break" else
                      _("Back to focus: round {0}", n), "info")
        seen["phase"] = phase

    tick()
    app.add_ticker(tick)
    badge = (ft.Stack([ring_, ft.Container(icon, width=42, height=42, alignment=ft.Alignment.CENTER)],
                      width=42, height=42) if pomo else
             ft.Container(icon, width=42, height=42, border_radius=12, bgcolor=P.soft(P.good, 0.16),
                          alignment=ft.Alignment.CENTER))
    ident = [
        badge,
        ft.Column([ft.Row([dot, label], spacing=6),
                   ft.Text(t.title, size=15, weight=ft.FontWeight.W_600, color=P.text, max_lines=1,
                           overflow=ft.TextOverflow.ELLIPSIS)], spacing=2, expand=True, tight=True),
    ]
    stop = _btn(P, _("Stop & log"), lambda e: stop_focus(app), P.bad, ft.Icons.STOP_ROUNDED)
    if app.mobile:
        content = ft.Column([ft.Row(ident, spacing=12),
                             ft.Row([elapsed, stop], alignment=ft.MainAxisAlignment.SPACE_BETWEEN)], spacing=10)
    else:
        content = ft.Row(ident + [elapsed, stop], spacing=14, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    return ft.Container(content, padding=14, border_radius=14, bgcolor=P.soft(P.good, 0.08),
                        border=ft.Border.all(1, P.soft(P.good, 0.4)))


# ---------------------------------------------------------------------------
# exception days
# ---------------------------------------------------------------------------
def exception_dialog(app, day: Optional[date] = None):
    P, db = app.P, app.db
    st = {"day": day or date.today(), "kind": "sick"}
    quota = muted(P, "", 12.5)
    err = ft.Text("", color=P.bad, size=12.5)

    def draw_quota():
        lim = coach.exception_limit(db)
        used = coach.exceptions_used(db, st["day"])
        quota.value = _("{0} of {1} used in {2}. Unused days don't carry over.", used, lim, dt(st['day'], '%B'))
        quota.color = P.bad if used >= lim else P.muted

    def pick(d):
        st["day"] = d
        draw_quota()
        quota.update()

    draw_quota()
    kinds = ft.Row([ft.Container(
        ft.Row([ft.Icon(getattr(ft.Icons, ic), size=18, color=P.accent), ft.Text(_(lab), size=13, color=P.text)],
               spacing=6, tight=True),
        padding=ft.Padding.symmetric(horizontal=12, vertical=8), border_radius=10, data=k,
        bgcolor=P.soft(P.accent, 0.18) if k == st["kind"] else P.surface2,
        border=ft.Border.all(1, P.accent if k == st["kind"] else P.border),
        on_click=lambda e, k=k: set_kind(k)) for k, (lab, ic) in coach.EXCEPTION_KINDS.items()],
        wrap=True, spacing=8, run_spacing=8)

    def set_kind(k):
        st["kind"] = k
        for c in kinds.controls:
            c.bgcolor = P.soft(P.accent, 0.18) if c.data == k else P.surface2
            c.border = ft.Border.all(1, P.accent if c.data == k else P.border)
        kinds.update()

    note = field(P, _("Note (optional)"), "")
    upcoming = [x for x in coach.list_exceptions(db, date.today())]
    up_rows = []
    for x in upcoming:
        d = date.fromisoformat(x["day"])
        lab, ic = coach.EXCEPTION_KINDS.get(x["kind"], coach.EXCEPTION_KINDS["other"])
        lab = _(lab)
        up_rows.append(ft.Row([ft.Icon(getattr(ft.Icons, ic), size=16, color=P.muted),
                               ft.Text('{0} · {1}'.format(dt(d, '%a %b %d'), lab) + (f" — {x['note']}" if x["note"] else ""),
                                       size=13, color=P.text, expand=True),
                               icon_btn(P, ft.Icons.CLOSE_ROUNDED, lambda e, d=d: cancel(d), _("Cancel this day"),
                                        size=16)], spacing=8))

    def cancel(d):
        try:
            coach.remove_exception(db, d)
        except ValueError as ex:
            app.toast(str(ex), "warn")
            return
        app.close_dialog()
        app.refresh()
        app.toast(_('{0} is a normal work day again', dt(d, '%a %b %d')), "info")

    def save(e):
        try:
            coach.add_exception(db, st["day"], st["kind"], note.value or "")
        except ValueError as ex:
            err.value = str(ex)
            err.update()
            return
        app.close_dialog()
        app.refresh()
        lab = coach.EXCEPTION_KINDS[st["kind"]][0]
        lab = _(lab)
        app.toast(_('{0} on {1}: no sessions, not scored. The plan moves to other days.', lab, dt(st['day'], '%a %b %d')), "good")

    body = [
        muted(P, _("For days you really can't work: no sessions are planned, the day is not scored and your streak "
                 "is kept. Your work moves to the next days."), 12.5),
        kinds,
        ft.Row([date_button(P, app.page, _("Day"), st["day"], pick, first=date.today(),
                            last=date.today() + timedelta(days=120))]),
        quota, note, err,
    ]
    if up_rows:
        body += [ft.Divider(height=8, color=P.border), muted(P, _("Coming exception days"), 12)] + up_rows
    app.dialog(_("Take an exception day"), ft.Column(body, spacing=12, tight=True,
                                                   horizontal_alignment=ft.CrossAxisAlignment.STRETCH), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        _btn(P, _("Take the day"), save, icon=ft.Icons.CHECK_ROUNDED),
    ], icon=ft.Icons.EVENT_BUSY_ROUNDED, width=500)


def exception_banner(app, day: Optional[date] = None) -> Optional[ft.Control]:
    P, db = app.P, app.db
    day = day or date.today()
    x = coach.exception_of(db, day)
    if not x:
        return None
    lab, ic = coach.EXCEPTION_KINDS.get(x["kind"], coach.EXCEPTION_KINDS["other"])
    lab = _(lab)

    def undo(e):
        def go():
            try:
                coach.remove_exception(db, day)
            except ValueError as ex:
                app.toast(str(ex), "warn")
                return
            app.refresh()
            app.toast(_("Back to a normal work day — today's plan was rebuilt"), "info")
        app.confirm(_("Cancel the exception day?"), _("Today becomes a normal, scored work day again."), go, _("Cancel it"))

    return banner(P, getattr(ft.Icons, ic), P.info, _('{0} — today is not scored', lab),
                  [x["note"]] if x["note"] else [],
                  _("No sessions are planned and your streak is kept. Rest well; the work moved to the next days."),
                  ft.TextButton(_("Cancel it"), on_click=undo))


# ---------------------------------------------------------------------------
# energy rating at check-out
# ---------------------------------------------------------------------------
ENERGY = [(1, "SENTIMENT_VERY_DISSATISFIED_ROUNDED", N_("Drained")), (2, "SENTIMENT_DISSATISFIED_ROUNDED", N_("Low")),
          (3, "SENTIMENT_NEUTRAL_ROUNDED", "OK"), (4, "SENTIMENT_SATISFIED_ROUNDED", N_("Good")),
          (5, "SENTIMENT_VERY_SATISFIED_ROUNDED", N_("Great"))]


def energy_prompt(app, session_id: int, then: Optional[Callable[[], None]] = None):
    P, db = app.P, app.db
    colors = [P.bad, P.warn, P.muted, P.info, P.good]

    def choose(v):
        app.close_dialog()
        coach.set_energy(db, session_id, v)
        if then:
            then()

    def skip(e):
        app.close_dialog()
        if then:
            then()

    faces = ft.Row([ft.Container(
        ft.Column([ft.Icon(getattr(ft.Icons, ic), size=34, color=colors[v - 1]),
                   ft.Text(_(lab), size=12, color=P.text)], spacing=4, tight=True,
                  horizontal_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=6, vertical=10), border_radius=12, bgcolor=P.surface2,
        on_click=lambda e, v=v: choose(v), ink=True, width=60,
        animate_scale=ft.Animation(150, EASE),
        on_hover=lambda e: (setattr(e.control, "scale", 1.08 if e.data else 1), e.control.update()))
        for v, ic, lab in ENERGY], alignment=ft.MainAxisAlignment.SPACE_BETWEEN, spacing=4, wrap=True)
    app.dialog(_("How was your energy?"), ft.Column([
        muted(P, _("One tap. After a few sessions, Statistics shows when you work best."), 12.5), faces,
    ], spacing=14, tight=True), [ft.TextButton(_("Skip"), on_click=skip)], icon=ft.Icons.BATTERY_CHARGING_FULL_ROUNDED,
        width=460)


# ---------------------------------------------------------------------------
# notes & links
# ---------------------------------------------------------------------------
async def open_url(app, url: str):
    try:
        await app.url_launcher.launch_url(url)
    except Exception as ex:  # noqa: BLE001
        app.toast(_('Could not open the link: {0}', ex), "warn")


def notes_dialog(app, tid: int):
    P, db = app.P, app.db
    t = Tree(db).get(tid)
    if not t:
        return
    listing = ft.Column(spacing=8)
    text = field(P, _("Note"), "", multiline=True, min_lines=1, max_lines=4, autofocus=True)
    url = field(P, _("Link (optional)"), "", hint_text="https://…", hint_style=ft.TextStyle(color=P.faint))
    err = ft.Text("", color=P.bad, size=12.5)

    def draw():
        rows = []
        for n in notes.notes_of(db, tid):
            parts = []
            if n["text"]:
                parts.append(ft.Text(n["text"], size=13.5, color=P.text, selectable=True))
            if n["url"]:
                parts.append(ft.Container(
                    ft.Row([ft.Icon(ft.Icons.OPEN_IN_NEW_ROUNDED, size=14, color=P.accent),
                            ft.Text(n["url"], size=12.5, color=P.accent, max_lines=1,
                                    overflow=ft.TextOverflow.ELLIPSIS, expand=True)], spacing=6),
                    on_click=lambda e, u=n["url"]: app.page.run_task(open_url, app, u), tooltip=n["url"]))
            parts.append(muted(P, n["created_at"][:16].replace("T", " "), 11))
            rows.append(ft.Container(ft.Row([
                ft.Icon(ft.Icons.LINK_ROUNDED if n["url"] and not n["text"] else ft.Icons.STICKY_NOTE_2_OUTLINED,
                        size=18, color=P.muted),
                ft.Column(parts, spacing=3, expand=True, tight=True),
                icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e, nid=n["id"]: remove(nid), _("Delete"), size=16),
            ], spacing=10, vertical_alignment=ft.CrossAxisAlignment.START),
                padding=10, border_radius=10, bgcolor=P.surface2))
        listing.controls = rows or [muted(P, _("No notes yet. Keep ideas, references and links for this task "
                                             "here."), 12.5)]

    def remove(nid):
        notes.delete_note(db, nid)
        draw()
        listing.update()

    def add(e):
        try:
            notes.add_note(db, tid, text.value or "", url.value or "")
        except ValueError as ex:
            err.value = str(ex)
            err.update()
            return
        text.value, url.value, err.value = "", "", ""
        draw()
        app.update()

    draw()
    app.dialog(_('Notes · {0}', t.title), ft.Column([listing, ft.Divider(height=8, color=P.border), text, url, err],
                                               spacing=10, tight=True,
                                               horizontal_alignment=ft.CrossAxisAlignment.STRETCH), [
        ft.TextButton(_("Close"), on_click=lambda e: (app.close_dialog(), app.refresh())),
        _btn(P, _("Add"), add, icon=ft.Icons.ADD_ROUNDED),
    ], icon=ft.Icons.STICKY_NOTE_2_ROUNDED, width=520)


# ---------------------------------------------------------------------------
# inbox
# ---------------------------------------------------------------------------
def capture_dialog(app):
    P, db = app.P, app.db
    err = ft.Text("", color=P.bad, size=12.5)

    def save(e):
        try:
            notes.capture(db, box.value)
        except ValueError as ex:
            err.value = str(ex)
            err.update()
            return
        app.close_dialog()
        app.refresh()
        app.toast(_("Saved to your inbox — sort it later"), "good")

    box = field(P, _("What's on your mind?"), "", autofocus=True, on_submit=save,
                hint_text=_("An idea, a task, something to remember…"), hint_style=ft.TextStyle(color=P.faint))
    app.dialog(_("Quick capture"), ft.Column([box, muted(P, _("It goes to the Inbox. Turn it into a task when you "
                                                         "have a minute."), 12), err], spacing=10, tight=True), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        _btn(P, _("Save"), save, icon=ft.Icons.INBOX_ROUNDED),
    ], icon=ft.Icons.BOLT_ROUNDED, width=460)


def capture_button(app) -> ft.Control:
    P = app.P
    return ft.Button(content=_("Capture"), icon=ft.Icons.BOLT_ROUNDED, on_click=lambda e: capture_dialog(app),
                     tooltip=_("Quickly save an idea or task to the inbox"),
                     style=ft.ButtonStyle(bgcolor=P.surface2, color=P.text, icon_color=P.accent2, elevation=0,
                                          side=ft.BorderSide(1, P.border), shape=ft.RoundedRectangleBorder(radius=10),
                                          padding=ft.Padding.symmetric(horizontal=14, vertical=12)))


def inbox_to_task(app, item: dict):
    """Pick where the captured item goes, then open the task form with its text."""
    P, db = app.P, app.db
    from .dialogs import task_dialog
    tree = Tree(db)

    def done(tid):
        notes.discard(db, item["id"])
        app.refresh()

    def go(parent_id):
        app.close_dialog()
        task_dialog(app, parent_id=parent_id, initial_title=item["text"], on_saved=done)

    def tile(icon, color, title, sub, pid, depth=0):
        return ft.Container(ft.Row([ft.Container(width=depth * 18), ft.Icon(icon, color=color, size=18),
                                    ft.Column([ft.Text(title, size=13.5, color=P.text, max_lines=1,
                                                       overflow=ft.TextOverflow.ELLIPSIS)] +
                                              ([muted(P, sub, 11.5)] if sub else []), spacing=0, expand=True,
                                              tight=True)], spacing=10),
                            padding=ft.Padding.symmetric(horizontal=10, vertical=8), border_radius=10,
                            on_click=lambda e: go(pid), ink=True)

    items = [tile(ft.Icons.FLAG_ROUNDED, P.accent, _("As a new grand task"), _("Its own goal with a deadline"), None)]
    for r in tree.roots:
        if r.done:
            continue
        items.append(tile(ft.Icons.SUBDIRECTORY_ARROW_RIGHT_ROUNDED, P.c(r.color), _('Inside “{0}”', r.title),
                          _("as a sub task"), r.id))
        for c in sorted(r.children, key=lambda x: (x.position, x.id)):
            if not c.done:
                items.append(tile(ft.Icons.SUBDIRECTORY_ARROW_RIGHT_ROUNDED, P.muted, c.title, _("as a sub-sub task"),
                                  c.id, 1))
    app.dialog(_("Make it a task"), ft.Column([
        ft.Container(ft.Text(item["text"], size=14, color=P.text), padding=12, bgcolor=P.surface2, border_radius=10),
        muted(P, _("Where does it belong?"), 12.5),
        ft.Column(items, spacing=2, scroll=ft.ScrollMode.AUTO, height=min(360, 56 * len(items))),
    ], spacing=10, tight=True), [ft.TextButton(_("Cancel"), on_click=app.close_dialog)],
        icon=ft.Icons.ADD_TASK_ROUNDED, width=500)


def search_dialog(app, e=None):
    """Ctrl+K: find a goal, task, note or inbox item and jump to it."""
    from .. import search as search_mod
    P, db = app.P, app.db
    results = ft.Column(spacing=2, scroll=ft.ScrollMode.AUTO, height=380)
    icons = {"goal": ft.Icons.FLAG_ROUNDED, "task": ft.Icons.TASK_ALT_ROUNDED,
             "note": ft.Icons.STICKY_NOTE_2_OUTLINED, "inbox": ft.Icons.INBOX_ROUNDED}
    state = {"hits": []}

    def open_hit(h):
        app.close_dialog()
        if h.kind == "inbox":
            app.navigate("inbox")
            return
        tree = Tree(db)
        t = tree.get(h.task_id)
        exp = app.state.setdefault("expanded", set())
        x = t.parent if t else None
        while x is not None:
            exp.add(x.id)
            x = x.parent
        if t and t.done and app.state.get("goal_filter", "active") == "active":
            app.state["goal_filter"] = "all"
        app.state.update(goal=h.goal_id, goal_open=True, highlight=h.task_id)
        app.navigate("tasks")
        if h.kind == "note":
            notes_dialog(app, h.task_id)

    def row(h, i):
        where = " › ".join(h.path) if h.path else (_("Inbox") if h.kind == "inbox" else _("Grand task"))
        return ft.Container(ft.Row([
            ft.Icon(icons[h.kind], size=18, color=P.good if h.done else P.accent),
            ft.Column([ft.Text(h.title, size=13.5, color=P.muted if h.done else P.text, max_lines=1,
                               overflow=ft.TextOverflow.ELLIPSIS),
                       muted(P, where, 11.5)], spacing=0, tight=True, expand=True)], spacing=12),
            padding=ft.Padding.symmetric(horizontal=10, vertical=8), border_radius=10, ink=True,
            bgcolor=P.soft(P.accent, 0.10) if i == 0 else None, on_click=lambda e, h=h: open_hit(h))

    def run(e=None):
        q = box.value or ""
        state["hits"] = search_mod.search(db, q)
        if not q.strip():
            results.controls = [muted(P, _("Type to search goals, tasks, notes and the inbox."), 12.5)]
        elif not state["hits"]:
            results.controls = [muted(P, _('Nothing matches “{0}”.', q.strip()), 12.5)]
        else:
            results.controls = [row(h, i) for i, h in enumerate(state["hits"])]
        if e is not None:
            results.update()

    def first(e):
        if state["hits"]:
            open_hit(state["hits"][0])

    box = field(P, _("Search"), "", autofocus=True, on_change=run, on_submit=first,
                prefix_icon=ft.Icons.SEARCH_ROUNDED)
    run()
    app.dialog(_("Search"), ft.Column([box, results], spacing=10, tight=True,
                                      horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
               [ft.TextButton(_("Close"), on_click=app.close_dialog)], icon=ft.Icons.SEARCH_ROUNDED, width=560)


def move_dialog(app, t: Task):
    """Pick a new place for a task (and its sub tasks): another goal or another task."""
    P, db = app.P, app.db
    tree = Tree(db)
    t = tree.get(t.id)
    own = {x.id for x in t.walk()}
    old_parent = t.parent_id
    old_order = [c.id for c in sorted(t.parent.children, key=lambda x: (x.position, x.id))]

    def go(pid):
        app.close_dialog()
        try:
            tasks.reparent(db, t.id, pid)
        except ValueError as ex:
            app.toast(str(ex), "warn")
            return

        def undo():
            tasks.reparent(db, t.id, old_parent)
            tasks.reorder(db, old_parent, old_order)
        app.state.setdefault("expanded", set()).add(pid)
        app.refresh()
        app.toast(_('Moved “{0}” to “{1}”', t.title, tree.get(pid).title), "good", undo=undo)

    def tile(x: Task, depth: int):
        here = x.id == old_parent
        return ft.Container(ft.Row([
            ft.Container(width=depth * 18),
            ft.Icon(ft.Icons.FLAG_ROUNDED if depth == 0 else ft.Icons.SUBDIRECTORY_ARROW_RIGHT_ROUNDED,
                    color=P.c(x.color) if depth == 0 else P.muted, size=18),
            ft.Text(x.title, size=13.5, color=P.muted if here else P.text, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS, expand=True),
            muted(P, _("now here"), 11.5) if here else ft.Container()], spacing=10),
            padding=ft.Padding.symmetric(horizontal=10, vertical=8), border_radius=10,
            on_click=None if here else (lambda e, pid=x.id: go(pid)), ink=not here)

    items = []

    def add(x: Task, depth: int):
        if x.id in own or (x.done and not t.done) or depth > 2:
            return
        items.append(tile(x, depth))
        for c in sorted(x.children, key=lambda y: (y.position, y.id)):
            add(c, depth + 1)
    for r in tree.roots:
        add(r, 0)
    app.dialog(_('Move “{0}”', t.title), ft.Column([
        muted(P, _("Choose its new place. Its sub tasks come along; dates are recomputed for both goals."), 12.5),
        ft.Column(items, spacing=2, scroll=ft.ScrollMode.AUTO, height=min(420, 44 * len(items) + 8)),
    ], spacing=10, tight=True), [ft.TextButton(_("Cancel"), on_click=app.close_dialog)],
        icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINE, width=500)


# ---------------------------------------------------------------------------
# banners
# ---------------------------------------------------------------------------
def schedule_banner(app, with_action: bool = True) -> Optional[ft.Control]:
    P = app.P
    s = coach.schedule_status(app.db)
    action = ft.TextButton(_("Open Schedule"), on_click=lambda e: app.navigate("schedule")) if with_action else None
    if s["state"] == "ending":
        left = s["days_left"]
        when = "today" if left == 0 else ("tomorrow" if left == 1 else _('in {0} days', left))
        return banner(P, ft.Icons.LOCK_CLOCK_ROUNDED, P.warn, _('Your locked schedule ends {0} ({1})', when, dt(s['ends'], '%a %b %d')), [],
                      _("Lock the next week now so your plan, reminders and scores keep working."), action)
    if s["state"] == "none" and s["ends"]:
        return banner(P, ft.Icons.LOCK_OPEN_ROUNDED, P.bad, _('Your locked schedule ended on {0}', dt(s['ends'], '%b %d')), [],
                      _("Without a schedule the planner uses the default capacity and nothing reminds you of "
                      "sessions. Lock a new one."), action)
    return None


def review_banner(app) -> Optional[ft.Control]:
    P = app.P
    ws = coach.review_due(app.db)
    if not ws:
        return None

    def open_(e):
        app.state["review_week"] = ws
        app.navigate("review")

    return banner(P, ft.Icons.AUTO_GRAPH_ROUNDED, P.accent, _('Your weekly review is ready (week of {0})', dt(ws, '%b %d')), [],
                  _("Two minutes to look back and plan next week — earns +15 credits."),
                  _btn(P, _("Start review"), open_, icon=ft.Icons.ARROW_FORWARD_ROUNDED))


# ---------------------------------------------------------------------------
# helper cards
# ---------------------------------------------------------------------------
def estimate_card(app, tree: Tree) -> Optional[ft.Control]:
    P, db = app.P, app.db
    sug = coach.estimate_suggestion(db, tree)
    if not sug:
        return None
    r = sug["ratio"]
    slower = r > 1
    msg = (_('Your finished tasks took {0:.2f}× your estimates', r) + (_(" — you're optimistic.") if slower else
                                                                  _(" — you're faster than you think.")))

    def review(e):
        rows = [ft.Row([ft.Text(t.title, size=13, color=P.text, expand=True, max_lines=1,
                                overflow=ft.TextOverflow.ELLIPSIS),
                        muted(P, fmt_min(old), 12.5), ft.Icon(ft.Icons.ARROW_FORWARD_ROUNDED, size=14, color=P.muted),
                        ft.Text(fmt_min(new), size=12.5, weight=ft.FontWeight.W_600,
                                color=P.warn if new > old else P.good)], spacing=8)
                for t, old, new in sug["changes"]]

        def apply(e):
            coach.apply_estimates(db, sug["changes"])
            app.close_dialog()
            app.refresh()
            app.toast(_('{0} estimates updated — deadlines and plans recomputed', len(sug['changes'])), "good")

        app.dialog(_("Adjust estimates"), ft.Column([
            muted(P, _('{0} Open tasks scaled by {1:.2f}: {2} → {3} in total.', msg, r, fmt_min(sug['before']), fmt_min(sug['after'])), 12.5),
            ft.Column(rows, spacing=6, scroll=ft.ScrollMode.AUTO, height=min(320, 26 * len(rows) + 10)),
        ], spacing=12, tight=True), [
            ft.TextButton(_("Cancel"), on_click=app.close_dialog),
            _btn(P, _("Apply"), apply, icon=ft.Icons.AUTO_FIX_HIGH_ROUNDED),
        ], icon=ft.Icons.STRAIGHTEN_ROUNDED, width=520)

    def dismiss(e):
        coach.dismiss_estimates(db, r)
        app.refresh()

    return banner(P, ft.Icons.STRAIGHTEN_ROUNDED, P.warn if slower else P.info, _("Smarter estimates"),
                  [f"{msg}", _('Adjust {0} open tasks: {1} → {2}', len(sug['changes']), fmt_min(sug['before']), fmt_min(sug['after']))], "",
                  ft.Column([_btn(P, _("Review"), review), ft.TextButton(_("Not now"), on_click=dismiss)], spacing=2,
                            horizontal_alignment=ft.CrossAxisAlignment.END, tight=True))


def risk_card(app, root: Task, proj, cap) -> Optional[ft.Control]:
    P, db = app.P, app.db
    info = coach.risk_info(db, root, proj, cap)
    if not info:
        return None
    color = P.bad if info["state"] == "overdue" else P.warn
    late = info["late_days"]
    title = (_("Overdue — ") if info["state"] == "overdue" else _("At risk — ")) + (
        plural(late, 'about {0} day late', 'about {0} days late') if late and late > 0 else _("won't fit before the deadline"))
    lines = []
    if info["finish"]:
        lines.append(_('At the current plan it ends {0} (deadline {1}).', dt(info['finish'], '%a %b %d'), dt(root.due, '%b %d')))
    if info["overflow"]:
        lines.append(_("{0} of work doesn't fit before the deadline.", fmt_min(info['overflow'])))

    opts = []
    if info["extra_per_day"]:
        opts.append(ft.Row([ft.Icon(ft.Icons.MORE_TIME_ROUNDED, size=18, color=P.accent),
                            ft.Text(_('Work {0} more per work day (add sessions in Schedule)', fmt_min(info['extra_per_day'])), size=13, color=P.text, expand=True),
                            ft.TextButton(_("Schedule"), on_click=lambda e: app.navigate("schedule"))], spacing=10))

    def extend(e):
        st = {"d": info["suggested_due"]}
        reason = field(P, _("Why? (optional)"), "")
        hist = db.q("SELECT * FROM deadline_changes WHERE task_id=? ORDER BY id", (root.id,))
        hist_rows = [muted(P, f"{h['created_at'][:10]}: {h['old_due'] or '—'} {arrow()} {h['new_due']}"
                              + (f" ({h['reason']})" if h["reason"] else ""), 12) for h in hist]

        def save(e):
            if st["d"] <= root.due:
                app.toast(_("Pick a day after the current deadline"), "warn")
                return
            coach.extend_deadline(db, root.id, st["d"], reason.value or "")
            app.close_dialog()
            app.refresh()
            app.toast(_('Deadline moved to {0}', dt(st['d'], '%a %b %d')), "info")

        app.dialog(_("Move the deadline"), ft.Column([
            muted(P, _('Current deadline {0}. Suggested: {1} (projected finish + a small buffer).', dt(root.due, '%a %b %d'), dt(info['suggested_due'], '%a %b %d')), 12.5),
            ft.Row([date_button(P, app.page, _("New deadline"), st["d"], lambda d: st.update(d=d),
                                first=root.due + timedelta(days=1))]),
            reason,
        ] + ([muted(P, plural(len(hist), 'Moved {0} time already:', 'Moved {0} times already:'), 12.5)] + hist_rows
             if hist else []), spacing=12, tight=True), [
            ft.TextButton(_("Cancel"), on_click=app.close_dialog),
            _btn(P, _("Move it"), save, icon=ft.Icons.EVENT_REPEAT_ROUNDED),
        ], icon=ft.Icons.EVENT_REPEAT_ROUNDED, width=460)

    ext = info["extensions"]
    opts.append(ft.Row([ft.Icon(ft.Icons.EVENT_REPEAT_ROUNDED, size=18, color=P.accent),
                        ft.Text(_('Move the deadline to {0}', dt(info['suggested_due'], '%a %b %d')) +
                                (_(' (moved {0}× already)', ext) if ext else ""), size=13, color=P.text, expand=True),
                        ft.TextButton(_("Move"), on_click=extend)], spacing=10))

    def drop(t: Task):
        def go():
            undo = tasks.delete_task(db, t.id)
            app.refresh()
            app.toast(_('Dropped “{0}” — {1} less to do', t.title, fmt_min(t.remaining)), "info",
                      undo=lambda: tasks.restore_task(db, undo))
        app.confirm(_("Drop this task?"), _('“{0}” ({1} left) is removed from the goal. Work already logged on it stays in your statistics.', t.title, fmt_min(t.remaining)), go, _("Drop it"), danger=True)

    if info["drop"]:
        opts.append(ft.Row([ft.Icon(ft.Icons.CONTENT_CUT_ROUNDED, size=18, color=P.accent),
                            ft.Text(_("Or cut scope — drop one of the biggest open tasks:"), size=13, color=P.text,
                                    expand=True)], spacing=10))
        for t in info["drop"]:
            opts.append(ft.Row([ft.Container(width=28),
                                ft.Text(f"{t.title}", size=12.5, color=P.text, expand=True, max_lines=1,
                                        overflow=ft.TextOverflow.ELLIPSIS),
                                muted(P, fmt_min(t.remaining), 12),
                                ft.TextButton(_("Drop"), on_click=lambda e, t=t: drop(t),
                                              style=ft.ButtonStyle(color=P.bad))], spacing=8))
    return ft.Container(ft.Column([
        ft.Row([ft.Icon(ft.Icons.WARNING_AMBER_ROUNDED, color=color, size=20),
                ft.Text(title, size=15, weight=ft.FontWeight.W_600, color=P.text, expand=True)], spacing=10),
    ] + [muted(P, ln, 12.5) for ln in lines] + [ft.Divider(height=6, color=P.soft(color, 0.3))] + opts, spacing=8),
        padding=16, border_radius=14, bgcolor=P.soft(color, 0.07), border=ft.Border.all(1, P.soft(color, 0.4)))


def savings_card(app) -> Optional[ft.Control]:
    P, db = app.P, app.db
    s = coach.savings(db)
    if not s:
        return None
    r = s["reward"]
    ready = s["left"] == 0

    def stop(e):
        coach.set_savings(db, None)
        app.refresh()

    return card(P, ft.Row([
        ft.Container(ft.Icon(getattr(ft.Icons, r["icon"], ft.Icons.REDEEM_ROUNDED), size=28,
                             color=P.good if ready else P.accent), width=56, height=56, border_radius=16,
                     alignment=ft.Alignment.CENTER, bgcolor=P.soft(P.good if ready else P.accent, 0.15)),
        ft.Column([
            muted(P, _("Saving for"), 12),
            ft.Text(stored(r["title"]), size=16, weight=ft.FontWeight.W_700, color=P.text),
            bar(P, s["pct"], P.good if ready else P.accent, 8),
            muted(P, _("Ready to redeem!") if ready else _('{0} / {1} credits · {2} to go', s['balance'], r['cost'], s['left']),
                  12.5),
        ], spacing=4, expand=True),
        icon_btn(P, ft.Icons.CLOSE_ROUNDED, stop, _("Stop saving for this"), size=18),
    ], spacing=16, vertical_alignment=ft.CrossAxisAlignment.CENTER), hover=False)


# ---------------------------------------------------------------------------
# habits (compact list for Dashboard / Today)
# ---------------------------------------------------------------------------
def habit_toggle(app, hid: int, day: Optional[date] = None):
    try:
        checked, earned = habits.toggle(app.db, hid, day)
    except ValueError as ex:
        app.toast(str(ex), "warn")
        return
    app.haptic("light" if checked else "click")
    app.refresh()
    if earned:
        app.celebrate(_('+{0} credits', earned), _("Weekly habit target reached"), ft.Icons.REPEAT_ROUNDED)


def habits_mini(app) -> Optional[ft.Control]:
    P, db = app.P, app.db
    hs = habits.habits(db)
    if not hs:
        return None
    rows = []
    for h in hs:
        st = habits.status(db, h)
        done = st["today"]
        color = P.c(h["color"])
        rows.append(ft.Row([
            ft.Container(ft.Icon(ft.Icons.CHECK_ROUNDED if done else getattr(ft.Icons, h["icon"], ft.Icons.REPEAT_ROUNDED),
                                 size=18, color="#ffffff" if done else color),
                         width=34, height=34, border_radius=17, alignment=ft.Alignment.CENTER,
                         bgcolor=color if done else P.soft(color, 0.15), animate=ft.Animation(200, EASE),
                         on_click=lambda e, hid=h["id"]: habit_toggle(app, hid),
                         tooltip=_("Undo today") if done else _("Done today")),
            ft.Column([ft.Text(h["title"], size=13.5, color=P.text, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                       muted(P, _('{0}/{1} this week', st['week'], h['per_week']), 11.5)], spacing=0, expand=True, tight=True),
            pill(P, (plural(st['streak'], '{0} day', '{0} days') if st['unit'] == 'day' else plural(st['streak'], '{0} week', '{0} weeks')), P.warn,
                 ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED) if st["streak"] else ft.Container(),
        ], spacing=12))
    return card(P, ft.Column([section(P, _("Habits"), icon=ft.Icons.REPEAT_ROUNDED,
                                      action=ft.TextButton(_("All"), on_click=lambda e: app.navigate("habits"))),
                              ft.Column(rows, spacing=8)], spacing=10))
