"""First launch: a 3-step guide (sessions → first goal → Today) instead of text slides."""
from __future__ import annotations

import asyncio
from datetime import date, timedelta

import flet as ft

from .. import planner, tasks, tracking
from .components import date_button, field, logo_mark, muted, segmented
from ..i18n import _, N_

NO_TEMPLATE = "none"


def maybe_onboard(app) -> None:
    from .views.schedule import TEMPLATES, week_board
    from .views.settings import language_picker
    db = app.db
    if db.get_setting("onboarded") == "1":
        return
    today = date.today()
    st = {"dlg": None, "step": 1, "name": db.get_setting("user_name"), "tpl": next(iter(TEMPLATES)),
          "when": "today", "goal": "", "due": today + timedelta(days=30), "parts": "", "made_goal": None}

    def finish(target="today"):
        db.set_setting("onboarded", "1")
        app.close_dialog()
        app.navigate(target)

    def have_cloud(e):
        finish("settings")
        app.toast(_("Paste your cloud database URL and token under Cloud sync to get your data."), "info")

    def show():
        P = app.P
        title, content, actions = (step1 if st["step"] == 1 else step2 if st["step"] == 2 else step3)(P)
        dots = ft.Row([ft.Container(width=22 if i == st["step"] else 8, height=8, border_radius=4,
                                    bgcolor=P.accent if i <= st["step"] else P.border) for i in (1, 2, 3)],
                      spacing=6)
        body = ft.Column([dots, content], spacing=16, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        if st["dlg"] is None:
            st["dlg"] = app.dialog(title, body, actions, icon=logo_mark(30), width=540)
        else:
            app.fill_dialog(st["dlg"], title, body, actions, icon=logo_mark(30), width=540)
            st["dlg"].update()
        target = st.pop("focus", None)
        if target is not None:  # autofocus does not fire in a dialog that is redrawn: focus by hand

            async def focus():
                await asyncio.sleep(0.15)
                try:
                    await target.focus()
                except Exception:
                    pass
            app.page.run_task(focus)

    def go(step):
        st["step"] = step
        show()

    # ---- step 1: name, language, work sessions
    def step1(P):
        name = field(P, _("What should I call you?"), st["name"], autofocus=True)
        name.on_change = lambda e: st.update(name=e.control.value)
        preview = ft.Container()

        def draw_preview():
            preview.content = (week_board(P, {k: [[a, b, _(lbl)] for a, b, lbl in v]
                                              for k, v in TEMPLATES[st["tpl"]].items()}, height=150, compact=True)
                               if st["tpl"] != NO_TEMPLATE else
                               muted(P, _("You'll set your sessions yourself in Schedule."), 12.5))

        def pick_tpl(e):
            st["tpl"] = e.control.selected[0]
            draw_preview()
            when.visible = st["tpl"] != NO_TEMPLATE
            st["dlg"].update()

        draw_preview()
        when = ft.Column([
            segmented(P, [("today", _("Starting today")), ("monday", _("Starting next Monday"))], st["when"],
                      lambda e: st.update(when=e.control.selected[0])),
            muted(P, _("Sessions lock once they start (that's the point!). Until then you can still edit them."),
                  12)], spacing=6, tight=True, visible=st["tpl"] != NO_TEMPLATE)

        def nxt(e):
            db.set_setting("user_name", (st["name"] or "").strip())
            if st["tpl"] != NO_TEMPLATE and not db.one("SELECT 1 FROM schedule_plans LIMIT 1"):
                start = today if st["when"] == "today" else today + timedelta(days=7 - today.weekday())
                slots = [(wd, a, b, _(lbl)) for wd, lst in TEMPLATES[st["tpl"]].items() for a, b, lbl in lst]
                try:
                    tracking.create_schedule(db, start, 2, slots, note=_(st["tpl"]))
                except ValueError as ex:
                    app.toast(str(ex), "warn")
            go(2)

        content = ft.Column([
            ft.Row([language_picker(app, relang)]), name,
            ft.Text(_("1. When do you work?"), size=14, weight=ft.FontWeight.W_600, color=P.text),
            segmented(P, [(k, _(k)) for k in TEMPLATES] + [(NO_TEMPLATE, _("Later"))], st["tpl"], pick_tpl),
            preview, when,
        ], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        actions = [
            ft.TextButton(_("I already use the cloud"), icon=ft.Icons.CLOUD_DOWNLOAD_ROUNDED, on_click=have_cloud),
            primary(P, _("Next"), nxt),
        ]
        return _("Welcome to Lifer"), content, actions

    # ---- step 2: the first grand task, split in one go
    def step2(P):
        goal = field(P, _("A goal with a deadline, e.g. “Pass the driving test”"), st["goal"], autofocus=True)
        goal.on_change = lambda e: st.update(goal=e.control.value)
        st["focus"] = goal
        parts = field(P, _("Its parts, one per line (optional), e.g.\nRoad signs 3h\nPriority rules 5h"),
                      st["parts"], multiline=True, min_lines=3, max_lines=6)
        parts.on_change = lambda e: st.update(parts=e.control.value)
        err = ft.Text("", size=12.5, color=P.bad, visible=False)

        def nxt(e):
            title = (st["goal"] or "").strip()
            if not title:
                go(3)  # skipping is fine
                return
            if st["due"] <= today:
                err.value, err.visible = _("Pick a deadline after today."), True
                err.update()
                return
            gid = tasks.create_task(db, title, start=today, due=st["due"], mode="seq")
            if (st["parts"] or "").strip():
                tasks.quick_add(db, gid, st["parts"])
            planner.replan_today(db)
            st["made_goal"] = title
            go(3)

        content = ft.Column([
            ft.Text(_("2. Your first grand task"), size=14, weight=ft.FontWeight.W_600, color=P.text),
            goal,
            date_button(P, app.page, _("Deadline"), st["due"], lambda d: st.update(due=d),
                        first=today + timedelta(days=1)),
            parts,
            muted(P, _("Add an effort like 2h or 45m to each part; the planner spreads them over your sessions. "
                       "Indent a line to make it a sub-sub task."), 12),
            err,
        ], spacing=12, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH)
        actions = [ft.TextButton(_("Back"), on_click=lambda e: go(1)),
                   ft.TextButton(_("Skip"), on_click=lambda e: go(3)),
                   primary(P, _("Next"), nxt)]
        return _("Welcome to Lifer"), content, actions

    # ---- step 3: how a day works
    def step3(P):
        tips = [
            ("TODAY_ROUNDED", N_("Follow Today"), N_("Check in when you start, check out when you stop, press Done on "
                                                     "each task and say how long you worked.")),
            ("SUMMARIZE_ROUNDED", N_("Get your daily report"), N_("At noon the next day, the day is scored and frozen. "
                                                                  "Finish early → earn credits for gaming, movies…")),
            ("KEYBOARD_ROUNDED", N_("Go fast"), N_("Drag to reorder, swipe on a phone, Ctrl+K to search, Ctrl+Z to "
                                                   "undo, F1 for all shortcuts.")),
        ]
        rows = [ft.Row([
            ft.Container(ft.Icon(getattr(ft.Icons, ic), color=P.accent, size=20), width=40, height=40,
                         border_radius=12, bgcolor=P.soft(P.accent, 0.14), alignment=ft.Alignment.CENTER),
            ft.Column([ft.Text(_(t), size=14, weight=ft.FontWeight.W_600, color=P.text), muted(P, _(s), 12.5)],
                      spacing=2, expand=True),
        ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.START) for ic, t, s in tips]
        head = (_('“{0}” is planned. Here is how a day works:', st["made_goal"]) if st["made_goal"] else
                _("3. Here is how a day works:"))
        content = ft.Column([ft.Text(head, size=14, weight=ft.FontWeight.W_600, color=P.text)] + rows,
                            spacing=14, tight=True)
        actions = [ft.TextButton(_("Back"), on_click=lambda e: go(2)),
                   primary(P, _("Open Today"), lambda e: finish("today"))]
        return _("You're all set"), content, actions

    def relang():  # the window was rebuilt in the new language: redraw this step in place
        show()

    show()


def primary(P, text, on_click) -> ft.Button:
    return ft.Button(content=text, icon=ft.Icons.ARROW_FORWARD_ROUNDED, on_click=on_click,
                     style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff", icon_color="#ffffff",
                                          shape=ft.RoundedRectangleBorder(radius=10)))
