"""Grand tasks screen: the list of goals and the selected goal's tree of sub tasks (add, reorder, move, finish)."""
from __future__ import annotations

import asyncio
import time

from ... import notes, planner, tasks

import flet as ft

from ...planner import Capacity, fmt_min
from ...tasks import Task, Tree
from ..components import (bar, card, empty, fmt_date, health_pill, icon_btn, muted, pill, primary_btn, rel_day,
                          reveal, ring)
from ..dialogs import reopen_with_feedback, complete_with_feedback, log_dialog, prio_icon, task_dialog
from ..features import focus_button, move_dialog, notes_dialog, risk_card
from ..theme import EASE
from ...i18n import _, arrow


ROW_HEIGHT = 63  # one task row, for keeping the quick-add field in place


def view(app) -> ft.Control:
    P, db = app.P, app.db
    tree = Tree(db)
    proj = planner.project(db, tree)
    cap = Capacity(db)
    filt = app.state.get("goal_filter", "active")
    roots = [r for r in tree.roots if (filt == "all") or (filt == "active" and not r.done) or
             (filt == "done" and r.done)]
    sel_id = app.state.get("goal")
    if sel_id not in [r.id for r in tree.roots]:
        sel_id = roots[0].id if roots and app.wide else None
        app.state["goal"] = sel_id
    expanded: set = app.state.setdefault("expanded", set())
    highlight = app.state.pop("highlight", None)  # a search result to point at
    note_n = notes.note_counts(db)

    # ------------------------------------------------------------ list of grand tasks
    def drag_handle(size=16):
        return ft.ReorderableDragHandle(
            content=ft.Container(ft.Icon(ft.Icons.DRAG_INDICATOR_ROUNDED, size=size, color=P.faint),
                                 padding=ft.Padding.symmetric(vertical=4)),
            mouse_cursor=ft.MouseCursor.GRAB, tooltip=_("Drag to reorder"))

    def reorderable(items: list, ids: list, parent_id) -> ft.Control:
        """Siblings in a list you can reorder by dragging their handle."""
        def on_reorder(e):
            new = tasks.move_item(ids, e.old_index, e.new_index)
            if new != ids:
                tasks.reorder(db, parent_id, new)
                app.refresh()
                moved = tree.get(ids[e.old_index])
                app.toast(_('Moved “{0}”', moved.title if moved else ""), "info",
                          undo=lambda: tasks.reorder(db, parent_id, ids))
        return ft.ReorderableListView(items, show_default_drag_handles=False, spacing=0, on_reorder=on_reorder)

    can_drag_goals = len(roots) > 1

    def goal_card(r: Task, i: int, on_open=None):
        state, slack = proj.health(r)
        sel = r.id == sel_id
        leaves = list(r.leaves())
        done_n = sum(1 for x in leaves if x.done)
        c = card(P, ft.Column([
            ft.Row([ft.Container(width=10, height=10, bgcolor=P.c(r.color), border_radius=3),
                    ft.Text(r.title, size=14.5, weight=ft.FontWeight.W_600, color=P.text, expand=True, max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    prio_icon(P, r.priority)] + ([drag_handle()] if can_drag_goals else []), spacing=10),
            ft.Row([ft.Container(bar(P, r.progress, P.c(r.color), 6), expand=True),
                    muted(P, f"{round(r.progress * 100)}%", 12)], spacing=10),
            ft.Row([health_pill(P, state),
                    muted(P, f"{done_n}/{len(leaves)} · {fmt_date(r.due)}", 12)],
                   alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
        ], spacing=10), padding=14, on_click=lambda e, rid=r.id: (on_open or select)(rid),
            bgcolor=P.soft(P.accent, 0.08) if sel else None,
            border_color=P.soft(P.accent, 0.6) if sel else None)
        return ft.Container(reveal(c, i), key=f"g{r.id}", padding=ft.Padding.only(bottom=10))

    def goal_list(cards: list) -> ft.Control:
        if not can_drag_goals:
            return ft.Column(cards, spacing=0)
        return reorderable(cards, [r.id for r in roots], None)

    def select(rid):
        app.state["goal"] = rid
        app.refresh()

    def set_filter(e):
        app.state["goal_filter"] = e.control.selected[0]
        app.refresh()

    from ..components import segmented
    list_col = ft.Column([
        segmented(P, [("active", _("Active")), ("done", _("Done")), ("all", _("All"))], filt, set_filter),
        goal_list([goal_card(r, i) for i, r in enumerate(roots)]),
    ] + (
        [empty(P, ft.Icons.FLAG_ROUNDED, _("No grand tasks here"), _("Create one to start planning."))] if not roots else []),
        spacing=10, scroll=ft.ScrollMode.AUTO, expand=True)
    app.keep_scroll(list_col, "goals")

    # ------------------------------------------------------------ detail
    def detail(r: Task) -> ft.Control:
        state, slack = proj.health(r)
        f = proj.finish_of(r)
        need = planner.required_daily(r, cap)
        total, logged = r.total_est, r.total_logged
        remaining = r.remaining
        stat = lambda label, value, color=None: ft.Column([muted(P, label, 11.5), ft.Text(
            value, size=16, weight=ft.FontWeight.W_700, color=color or P.text)], spacing=2, tight=True)
        if state == "done":
            proj_txt = _('Finished {0}', fmt_date(r.completed_day))
        elif f:
            proj_txt = _('{0} ({1:+d}d)', fmt_date(f), slack) if r.due else fmt_date(f)
        else:
            proj_txt = _("beyond horizon")
        head = card(P, ft.Column([
            ft.Row([
                ft.Container(width=14, height=14, bgcolor=P.c(r.color), border_radius=4),
                ft.Text(r.title, size=22, weight=ft.FontWeight.W_700, color=P.text, expand=True),
                health_pill(P, state),
                ft.PopupMenuButton(icon=ft.Icons.MORE_VERT_ROUNDED, icon_color=P.muted, items=[
                    ft.PopupMenuItem(content=_("Edit"), icon=ft.Icons.EDIT_ROUNDED,
                                     on_click=lambda e: task_dialog(app, r)),
                    ft.PopupMenuItem(content=_("Notes & links") + (f" ({note_n[r.id]})" if note_n.get(r.id) else ""),
                                     icon=ft.Icons.STICKY_NOTE_2_OUTLINED, on_click=lambda e: notes_dialog(app, r.id)),
                    ft.PopupMenuItem(content=_("Reopen (not finished)") if r.done else _("Mark finished"),
                                     icon=ft.Icons.UNDO_ROUNDED if r.done else ft.Icons.TASK_ALT_ROUNDED,
                                     on_click=lambda e: toggle_done(r)),
                    ft.PopupMenuItem(content=_("Delete"), icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                     on_click=lambda e: delete(r)),
                ]),
            ], spacing=12),
            muted(P, r.description, 13.5) if r.description else ft.Container(),
            ft.Row([
                ring(P, r.progress, 78, P.c(r.color), 8),
                ft.ResponsiveRow([
                    ft.Container(stat(_("Window"), f"{fmt_date(r.start)} → {fmt_date(r.due)}"), col={"xs": 6, "md": 4}),
                    ft.Container(stat(_("Effort"), f"{fmt_min(logged)} / {fmt_min(total)}"), col={"xs": 6, "md": 4}),
                    ft.Container(stat(_("Remaining"), fmt_min(remaining)), col={"xs": 6, "md": 4}),
                    ft.Container(stat(_("Needed per work day"), fmt_min(need) if need is not None else "—"),
                                 col={"xs": 6, "md": 4}),
                    ft.Container(stat(_("Projected finish"), proj_txt, P.status(state)), col={"xs": 6, "md": 4}),
                    ft.Container(stat(_("Deadline"), rel_day(r.due) if not r.done else "—"), col={"xs": 6, "md": 4}),
                ], spacing=10, run_spacing=12, expand=True),
            ], spacing=22, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        ], spacing=14), padding=20, hover=False)

        def group(parent: Task, depth: int) -> ft.Control:
            kids = sorted(parent.children, key=lambda x: (x.position, x.id))
            items = []
            for c in kids:
                parts = [task_row(c, depth, draggable=len(kids) > 1)]
                if c.children and c.id in expanded:
                    parts.append(group(c, depth + 1))
                items.append(ft.Column(parts, spacing=0, key=f"t{c.id}"))
            if len(kids) < 2:
                return ft.Column(items, spacing=0)
            return reorderable(items, [c.id for c in kids], parent.id)

        rows: list[ft.Control] = [group(r, 0)] if r.children else []
        parents = [x.id for x in r.walk() if x.children and x.id != r.id]
        all_open = bool(parents) and all(p in expanded for p in parents)

        def expand_all(e):
            if all_open:
                expanded.difference_update(parents)
            else:
                expanded.update(parents)
            app.refresh()
        expand_btn = ft.IconButton(
            icon=ft.Icons.UNFOLD_LESS_ROUNDED if all_open else ft.Icons.UNFOLD_MORE_ROUNDED, icon_color=P.muted,
            icon_size=20, tooltip=_("Collapse all") if all_open else _("Expand all"), on_click=expand_all,
            visible=bool(parents))
        if not r.children:
            rows.append(empty(P, ft.Icons.ACCOUNT_TREE_ROUNDED, _("No sub tasks yet"),
                              _("Split this grand task into sub tasks (and sub-sub tasks). Their deadlines are "
                              "computed automatically from the window and the effort of each one."),
                              primary_btn(P, _("Add sub task"), lambda e: task_dialog(app, parent_id=r.id),
                                          ft.Icons.ADD_ROUNDED)))
        mode_lbl = muted(P, _("Phases one after another") if r.mode == "seq" else _("In parallel"), 12)
        tree_card = card(P, ft.Column([
            ft.Row([ft.Icon(ft.Icons.ACCOUNT_TREE_ROUNDED, size=18, color=P.muted),
                    ft.Text(_("Sub tasks"), size=15, weight=ft.FontWeight.W_600, color=P.text, expand=True,
                            no_wrap=True)]
                   + ([] if app.mobile else [mode_lbl])
                   + [expand_btn,
                      ft.TextButton(_("Add"), icon=ft.Icons.ADD_ROUNDED,
                                    on_click=lambda e: task_dialog(app, parent_id=r.id))]),
        ] + ([ft.Container(mode_lbl, margin=ft.Margin.only(left=28, top=-8))] if app.mobile else []) + [
            ft.Divider(height=1, color=P.border),
            ft.Column(rows, spacing=0),
            quick_add_field(r),
        ], spacing=8), padding=ft.Padding.symmetric(horizontal=14, vertical=12), hover=False)
        risk = risk_card(app, r, proj, cap)
        return ft.Column([reveal(head, 0)] + ([reveal(risk, 1)] if risk else []) + [reveal(tree_card, 1)],
                         spacing=16)

    def quick_add_field(r: Task) -> ft.Control:
        """Type a sub task and press Enter; a trailing 2h / 30m sets its effort. The list button
        takes several lines at once (indented lines become sub-sub tasks)."""
        def add(text: str, keep_focus: bool = False) -> bool:
            if not text.strip():
                return False
            try:
                ids = tasks.quick_add(db, r.id, text)
            except Exception as ex:
                app.toast(str(ex), "bad")
                return False
            if not ids:
                return False
            expanded.update(ids)
            fresh = Tree(db)
            top = [i for i in ids if fresh.get(i).parent_id == r.id]
            qa.value = ""
            if keep_focus:
                app.state["qa_focus"] = r.id

            def undo():
                for i in top:
                    tasks.delete_task(db, i)
                app.state.pop("qa_last", None)
            # Feedback stays inline: a snack bar would take the keyboard focus away from the field.
            app.state["qa_last"] = {"goal": r.id, "undo": undo, "at": time.monotonic(),
                                    "text": _('Added “{0}”', fresh.get(ids[0]).title) if len(ids) == 1 else
                                    _('Added {0} sub tasks', len(ids))}
            app.set_undo(undo)
            # keep the field where it was on screen: scroll down by the height of the new rows
            for col, k in app._scrollers:
                if k[1] != "goals":
                    app._scroll[k] = app._scroll.get(k, 0) + ROW_HEIGHT * len(top)
            app.refresh()
            return True

        async def submit(e):
            if add(qa.value or "", keep_focus=True):
                for delay in (0.05, 0.25):  # after the refresh is on screen
                    await asyncio.sleep(delay)
                    try:
                        await qa.focus()
                    except Exception:
                        pass

        def paste_list(e):
            box = ft.TextField(multiline=True, min_lines=6, max_lines=14, autofocus=True, text_size=13.5,
                               color=P.text, filled=True, fill_color=P.surface2, border_color=P.border,
                               hint_text="Research 4h\n    Read papers 2h\n    Notes 30m\nWrite 6h",
                               hint_style=ft.TextStyle(color=P.faint))

            def save(e):
                app.close_dialog()
                add(box.value or "")
            app.dialog(_('Add several sub tasks to “{0}”', r.title), ft.Column([
                muted(P, _("One task per line. End a line with its effort (2h, 1h30, 45m). Indent a line to put it "
                         "under the line above."), 12.5),
                box], spacing=10, tight=True), [
                ft.TextButton(_("Cancel"), on_click=app.close_dialog),
                ft.Button(content=_("Add"), icon=ft.Icons.ADD_ROUNDED, on_click=save,
                          style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff", icon_color="#ffffff",
                                               shape=ft.RoundedRectangleBorder(radius=10)))],
                icon=ft.Icons.PLAYLIST_ADD_ROUNDED, width=520)

        # The same field object is kept across refreshes: focus can only be given back to a control
        # that is still on screen.
        cache = app.state.setdefault("_quick_add", {})
        qa = cache.get(r.id)
        if qa is None:
            qa = cache[r.id] = ft.TextField(dense=True, text_size=13.5, border=ft.InputBorder.NONE, filled=True,
                                            border_radius=10, prefix_icon=ft.Icons.ADD_ROUNDED, expand=True,
                                            content_padding=ft.Padding.symmetric(horizontal=12, vertical=10))
        qa.hint_text = _("Add a sub task… e.g. “Write intro 2h”")
        qa.hint_style = ft.TextStyle(color=P.faint)
        qa.color, qa.fill_color = P.text, P.surface2
        qa.on_submit = submit
        qa.autofocus = app.state.pop("qa_focus", None) == r.id
        last = app.state.get("qa_last")
        note = ft.Container()
        if last and last["goal"] == r.id and time.monotonic() - last["at"] < 20:
            def undo_last(e):
                last["undo"]()
                app.refresh()
            note = ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, size=15, color=P.good),
                           muted(P, last["text"], 12.5),
                           ft.TextButton(_("Undo"), on_click=undo_last,
                                         style=ft.ButtonStyle(color=P.accent, padding=6))], spacing=6)
        return ft.Container(ft.Column([
            ft.Row([qa, icon_btn(P, ft.Icons.PLAYLIST_ADD_ROUNDED, paste_list,
                                 _("Add several at once (paste a list)"), size=20)], spacing=4),
            note], spacing=2, tight=True), margin=ft.Margin.only(top=6))

    def title_view(t: Task, depth: int, style: ft.TextStyle) -> ft.Control:
        """The title; double-click (desktop) or long-press (phone) edits it in place."""
        weight = ft.FontWeight.W_600 if depth == 0 else ft.FontWeight.W_500
        if app.state.get("renaming") == t.id:
            done = {"v": False}

            def save(e):
                if done["v"]:
                    return
                done["v"] = True
                new = (box.value or "").strip()
                app.state.pop("renaming", None)
                if new and new != t.title:
                    old = t.title
                    tasks.update_task(db, t.id, title=new)
                    app.refresh()
                    app.set_undo(lambda: tasks.update_task(db, t.id, title=old))
                else:
                    app.refresh()
            box = ft.TextField(value=t.title, autofocus=True, dense=True, text_size=14, color=P.text,
                               filled=True, fill_color=P.surface2, border_color=P.accent, border_radius=8,
                               content_padding=ft.Padding.symmetric(horizontal=8, vertical=6),
                               on_submit=save, on_blur=save, expand=True)
            return box

        def start(e):
            app.state["renaming"] = t.id
            app.refresh()
        return ft.GestureDetector(
            ft.Text(t.title, size=14, weight=weight, color=P.muted if t.done else P.text, style=style, max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS),
            on_double_tap=start, on_long_press_start=start, expand=True,
            mouse_cursor=ft.MouseCursor.TEXT)

    def task_row(t: Task, depth: int, draggable: bool = False) -> ft.Control:
        state, slack = proj.health(t)
        is_open = t.id in expanded
        if t.done:
            st_icon = ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, color=P.good, size=20)
        elif t.status == "doing" or t.total_logged > 0:
            st_icon = ft.Icon(ft.Icons.TIMELAPSE_ROUNDED, color=P.warn, size=20)
        else:
            st_icon = ft.Icon(ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED, color=P.faint, size=20)
        chevron = ft.Container(
            ft.Icon(ft.Icons.CHEVRON_RIGHT_ROUNDED, size=18, color=P.muted),
            rotate=ft.Rotate(1.5708 if is_open else 0), animate_rotation=ft.Animation(200, EASE),
            on_click=lambda e, tid=t.id: toggle_expand(tid), width=24, height=24, alignment=ft.Alignment.CENTER,
            border_radius=6,
        ) if t.children else ft.Container(width=24)
        date_chip = ft.Row([
            ft.Icon(ft.Icons.EDIT_CALENDAR_ROUNDED if t.manual else ft.Icons.AUTO_AWESOME_ROUNDED, size=13,
                    color=P.muted, tooltip=_("Fixed date") if t.manual else _("Computed automatically")),
            ft.Text(f"{fmt_date(t.start)} {arrow()} {fmt_date(t.due)}", size=12,
                    color=P.bad if state == "overdue" else P.muted),
        ], spacing=4, tight=True)
        # effort in one tag: "logged / estimated" (green once something is logged)
        effort = (f"{fmt_min(t.total_logged)} / {fmt_min(t.total_est)}" if t.total_logged
                  else fmt_min(t.total_est))
        meta = [date_chip, pill(P, effort, P.good if t.total_logged else P.muted,
                                ft.Icons.TIMER_OUTLINED if t.total_logged else ft.Icons.HOURGLASS_EMPTY_ROUNDED)]
        if t.children and not t.done:
            meta.append(ft.Row([ft.Container(bar(P, t.progress, P.c(t.color), 4), width=70),
                                muted(P, f"{round(t.progress * 100)}%", 11.5)], spacing=6, tight=True))
        if not t.done and state in ("at_risk", "overdue"):
            meta.append(health_pill(P, state))
        if note_n.get(t.id):
            meta.append(ft.Container(pill(P, str(note_n[t.id]), P.muted, ft.Icons.STICKY_NOTE_2_OUTLINED),
                                     on_click=lambda e, tid=t.id: notes_dialog(app, tid), tooltip=_("Notes & links")))
        actions = ft.Row([
            focus_button(app, t.id) if t.is_leaf and not t.done else ft.Container(),
            icon_btn(P, ft.Icons.TIMER_OUTLINED, lambda e, tid=t.id: log_dialog(app, tid), _("Log work"), size=18)
            if t.is_leaf and not t.done and not app.mobile else ft.Container(),
            icon_btn(P, ft.Icons.ADD_ROUNDED, lambda e, tid=t.id: (expanded.add(tid),
                                                                    task_dialog(app, parent_id=tid)),
                     _("Add sub task"), size=18),
            ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ_ROUNDED, icon_color=P.muted, items=[x for x in [
                ft.PopupMenuItem(content=_("Edit"), icon=ft.Icons.EDIT_ROUNDED, on_click=lambda e, t=t: task_dialog(app, t)),
                ft.PopupMenuItem(content=_("Log work"), icon=ft.Icons.TIMER_OUTLINED,
                                 on_click=lambda e, tid=t.id: log_dialog(app, tid)) if t.is_leaf and not t.done else None,
                ft.PopupMenuItem(content=_("Notes & links"), icon=ft.Icons.STICKY_NOTE_2_OUTLINED,
                                 on_click=lambda e, tid=t.id: notes_dialog(app, tid)),
                ft.PopupMenuItem(content=_("Reopen (not finished)") if t.done else _("Mark finished"),
                                 icon=ft.Icons.UNDO_ROUNDED if t.done else ft.Icons.TASK_ALT_ROUNDED,
                                 on_click=lambda e, t=t: toggle_done(t)),
                ft.PopupMenuItem(content=_("Move to…"), icon=ft.Icons.DRIVE_FILE_MOVE_OUTLINE,
                                 on_click=lambda e, t=t: move_dialog(app, t)),
                ft.PopupMenuItem(content=_("Move up"), icon=ft.Icons.ARROW_UPWARD_ROUNDED,
                                 on_click=lambda e, tid=t.id: (tasks.move_task(db, tid, -1), app.refresh())),
                ft.PopupMenuItem(content=_("Move down"), icon=ft.Icons.ARROW_DOWNWARD_ROUNDED,
                                 on_click=lambda e, tid=t.id: (tasks.move_task(db, tid, 1), app.refresh())),
                ft.PopupMenuItem(content=_("Delete"), icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                 on_click=lambda e, t=t: delete(t)),
            ] if x]),
        ], spacing=0, tight=True)

        # desktop: the row's buttons stay faint until the pointer is on the row (the ⋯ menu always shows)
        quiet = not app.mobile and not t.done
        for c in actions.controls[:-1]:
            c.opacity = 0.25 if quiet else 1
            c.animate_opacity = ft.Animation(150)
        if t.done:  # a finished task keeps one dimmed line: no add / focus buttons
            for c in actions.controls[:-1]:
                c.visible = False

        def hover(e):
            on = e.data in (True, "true")
            e.control.bgcolor = P.surface2 if on else (P.soft(P.accent, 0.16) if t.id == highlight else None)
            if quiet:
                for c in actions.controls[:-1]:
                    c.opacity = 1 if on else 0.25
            e.control.update()

        title_style = ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH if t.done else ft.TextDecoration.NONE)
        if t.done:  # one dimmed line
            main = ft.Row([prio_icon(P, t.priority, 15), title_view(t, depth, title_style),
                           muted(P, fmt_min(t.total_logged) if t.total_logged else "", 12)],
                          spacing=8, expand=True, opacity=0.75)
        else:
            main = ft.Column([
                ft.Row([prio_icon(P, t.priority, 15), title_view(t, depth, title_style)], spacing=6),
                ft.Row(meta, spacing=8, wrap=True, run_spacing=4),
            ], spacing=4, expand=True)
        return ft.Container(ft.Row([
            ft.Container(width=depth * (12 if app.mobile else 22)),
            drag_handle() if draggable else ft.Container(width=16),
            chevron,
            ft.Container(st_icon, on_click=lambda e, t=t: toggle_done(t),
                         tooltip=_("Finished — click to reopen") if t.done else (
                             _('Finish “{0}” first (the phase before)', blk.title) if (blk := tasks.phase_blocker(t))
                             else _("Click to mark finished")),
                         padding=2, border_radius=12),
            main,
            actions,
        ], spacing=6, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            padding=ft.Padding.symmetric(horizontal=6, vertical=4 if t.done else 8), border_radius=10,
            on_hover=hover,
            bgcolor=P.soft(P.accent, 0.16) if t.id == highlight else None,
            key=ft.ScrollKey(f"hl{t.id}") if t.id == highlight else None,
            border=ft.Border.only(bottom=ft.BorderSide(1, P.soft(P.border, 0.6))),
            animate=ft.Animation(150))

    def toggle_expand(tid):
        if tid in expanded:
            expanded.discard(tid)
        else:
            expanded.add(tid)
        app.refresh()

    def toggle_done(t: Task):
        if t.done:
            reopen_with_feedback(app, t.id)
        else:
            complete_with_feedback(app, t.id)

    def delete(t: Task):
        # no "are you sure?": deleting is soft and the message offers Undo
        n = sum(1 for _t in t.walk())
        undo = tasks.delete_task(db, t.id)
        if t.is_root:
            app.state["goal"] = None

        def restore():
            tasks.restore_task(db, undo)
            if t.is_root:
                app.state["goal"] = t.id
        app.refresh()
        app.toast(_('Deleted “{0}”', t.title) + (_(' and its {0} sub tasks', n - 1) if n > 1 else ""), "warn",
                  undo=restore)

    def point_at_highlight():
        if not highlight:
            return

        async def go():
            await asyncio.sleep(0.7)  # after the page transition
            for col, k in list(app._scrollers):
                if k[1] != "goals":
                    try:
                        await col.scroll_to(scroll_key=f"hl{highlight}", duration=400)
                    except Exception:
                        pass
        app.page.run_task(go)

    sel = tree.get(sel_id) if sel_id else None
    new_btn = primary_btn(P, _("New grand task"), lambda e: task_dialog(app, on_saved=lambda tid: select(tid)),
                          ft.Icons.ADD_ROUNDED)
    if app.wide or (not app.mobile and app.width >= 900):
        header = app.header(_("Grand tasks"), _("Goals with a start and a deadline, split into sub tasks."), [new_btn])
        body = ft.Row([
            ft.Container(list_col, width=310),
            ft.Container(app.keep_scroll(ft.Column([detail(sel)] if sel else [card(P, empty(
                P, ft.Icons.FLAG_ROUNDED, _("Select or create a grand task")))], scroll=ft.ScrollMode.AUTO,
                expand=True), f"detail-{sel_id}"), expand=True),
        ], spacing=20, expand=True, vertical_alignment=ft.CrossAxisAlignment.START)
        out = app.scaffold(header, [body], scroll=False)
        point_at_highlight()
        return out
    # narrow: list OR detail
    if sel and app.state.get("goal_open"):
        header = app.header(sel.title, _("Grand task"), back=lambda e: (app.state.update(goal_open=False),
                                                                     app.refresh(animate=True)))
        out = app.scaffold(header, [detail(sel)])
        point_at_highlight()
        return out
    header = app.header(_("Grand tasks"), "", [new_btn])

    def open_goal(rid):
        app.state["goal"] = rid
        app.state["goal_open"] = True
        app.refresh(animate=True)

    select_fn = open_goal
    list_items = [segmented(P, [("active", _("Active")), ("done", _("Done")), ("all", _("All"))], filt, set_filter)]
    if roots:
        list_items.append(goal_list([goal_card(r, i, select_fn) for i, r in enumerate(roots)]))
    if not roots:
        list_items.append(empty(P, ft.Icons.FLAG_ROUNDED, _("No grand tasks here"), _("Create one to start planning.")))
    return app.scaffold(header, list_items)
