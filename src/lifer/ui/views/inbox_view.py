"""Inbox screen: quick-captured ideas to turn into tasks (drag onto a goal, swipe on a phone) or delete."""
from __future__ import annotations

import flet as ft

from ... import notes
from ...tasks import Tree
from ..components import card, empty, field, icon_btn, muted, reveal
from ..features import inbox_to_task, swipeable
from ...i18n import _, plural


def view(app) -> ft.Control:
    P, db = app.P, app.db
    items = notes.inbox(db)
    err = ft.Text("", color=P.bad, size=12.5, visible=False)

    def add(e):
        try:
            notes.capture(db, box.value)
        except ValueError as ex:
            err.value, err.visible = str(ex), True
            err.update()
            return
        app.refresh()
        app.toast(_("Captured"), "good")

    box = field(P, _("Capture an idea, a task, anything…"), "", on_submit=add, expand=True, autofocus=not app.mobile)
    capture = card(P, ft.Column([
        ft.Row([box, ft.IconButton(icon=ft.Icons.SEND_ROUNDED, icon_color=P.accent, on_click=add, tooltip=_("Save"))],
               spacing=8),
        err,
        muted(P, _("Get it out of your head now; decide later. Press Enter to save."), 12),
    ], spacing=6), hover=False)

    def discard(item):
        row = notes.discard(db, item["id"])
        app.refresh()
        app.toast(_("Removed from the inbox"), "info", undo=lambda: notes.restore(db, row))

    def drop_on(goal_id):
        def accept(e):
            it = getattr(e.src, "data", None)
            if not it:
                return
            from ..dialogs import task_dialog
            task_dialog(app, parent_id=goal_id, initial_title=it["text"],
                        on_saved=lambda tid, it=it: (notes.discard(db, it["id"]), app.refresh()))
        return accept

    # desktop: drag an idea onto a goal to file it there
    targets = None
    goals = [r for r in Tree(db).roots if not r.done]
    if items and goals and not app.mobile:
        def target(r):
            chip = ft.Container(ft.Row([ft.Container(width=9, height=9, bgcolor=P.c(r.color), border_radius=3),
                                        ft.Text(r.title, size=12.5, color=P.text, max_lines=1,
                                                overflow=ft.TextOverflow.ELLIPSIS)], spacing=8, tight=True),
                                padding=ft.Padding.symmetric(horizontal=12, vertical=8), border_radius=10,
                                bgcolor=P.surface2, border=ft.Border.all(1, P.border))

            def hover(e, on):
                chip.border = ft.Border.all(1.5, P.accent if on else P.border)
                chip.bgcolor = P.soft(P.accent, 0.15) if on else P.surface2
                chip.update()
            return ft.DragTarget(group="inbox", content=chip, on_accept=drop_on(r.id),
                                 on_will_accept=lambda e: hover(e, True), on_leave=lambda e: hover(e, False))
        targets = card(P, ft.Column([
            muted(P, _("Drag an idea onto a grand task to make it a sub task there:"), 12),
            ft.Row([target(r) for r in goals], wrap=True, spacing=8, run_spacing=8),
        ], spacing=8), hover=False, padding=14)

    rows = []
    for i, it in enumerate(items):
        text = [ft.Icon(ft.Icons.LIGHTBULB_OUTLINE_ROUNDED, color=P.accent2, size=20),
                ft.Column([ft.Text(it["text"], size=14, color=P.text, selectable=app.mobile),  # desktop: drag
                           muted(P, it["created_at"][:16].replace("T", " "), 11.5)], spacing=2, expand=True,
                          tight=True)]
        acts = [ft.TextButton(_("Make it a task"), icon=ft.Icons.ADD_TASK_ROUNDED,
                              on_click=lambda e, it=it: inbox_to_task(app, it)),
                icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e, it=it: discard(it), _("Delete"), size=18)]
        body = (ft.Column([ft.Row(text, spacing=12), ft.Row(acts, alignment=ft.MainAxisAlignment.END, spacing=0)],
                          spacing=4) if app.mobile else
                ft.Row(text + acts, spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER))
        c = card(P, body, padding=14)
        if app.mobile:  # swipe right = make it a task, swipe left = delete (with undo)
            c = swipeable(app, c,
                          right=(ft.Icons.ADD_TASK_ROUNDED, _("Make it a task"), P.accent,
                                 lambda it=it: inbox_to_task(app, it), True),
                          left=(ft.Icons.DELETE_OUTLINE_ROUNDED, _("Delete"), P.bad, lambda it=it: discard(it), False))
        else:
            c = ft.Draggable(group="inbox", data=it, content=c, content_when_dragging=ft.Container(
                                 ft.Text(it["text"], size=14, color=P.muted), padding=20, border_radius=16,
                                 border=ft.Border.all(1, P.border), bgcolor=P.soft(P.surface2, 0.5)),
                             content_feedback=ft.Container(
                                 ft.Text(it["text"], size=13, color=P.text, max_lines=1,
                                         overflow=ft.TextOverflow.ELLIPSIS),
                                 width=280, padding=12, border_radius=10, bgcolor=P.surface3,
                                 border=ft.Border.all(1, P.accent)))
        rows.append(reveal(c, i + 1))
    if not rows:
        rows = [card(P, empty(P, ft.Icons.INBOX_ROUNDED, _("Inbox zero"),
                              _("Everything is sorted. Use Capture (top of Dashboard and Today) whenever something "
                              "pops into your head.")))]
    header = app.header(_("Inbox"), plural(len(items), '{0} item to sort', '{0} items to sort') if items else _("Quick capture"))
    return app.scaffold(header, [reveal(capture, 0)] + ([reveal(targets, 0)] if targets else []) + rows)
