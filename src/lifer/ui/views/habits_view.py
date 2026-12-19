"""Habits screen: create and edit habits, check today or yesterday, streaks and the last 7 days."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from ... import habits
from ..components import card, empty, field, muted, pill, primary_btn, reveal, segmented
from ..features import habit_toggle
from ..theme import EASE, SERIES_NAMES
from ...i18n import _, dt, plural, day_name

ICONS = ["REPEAT_ROUNDED", "FITNESS_CENTER_ROUNDED", "DIRECTIONS_RUN_ROUNDED", "MENU_BOOK_ROUNDED",
         "SELF_IMPROVEMENT_ROUNDED", "WATER_DROP_ROUNDED", "BEDTIME_ROUNDED", "TRANSLATE_ROUNDED",
         "CODE_ROUNDED", "MUSIC_NOTE_ROUNDED", "RESTAURANT_ROUNDED", "CLEANING_SERVICES_ROUNDED",
         "PHONE_DISABLED_ROUNDED", "EDIT_NOTE_ROUNDED", "MOSQUE_ROUNDED", "FAVORITE_ROUNDED"]


def habit_dialog(app, h: dict | None = None):
    P, db = app.P, app.db
    st = {"icon": h["icon"] if h else ICONS[0], "color": h["color"] if h else len(habits.habits(db)) % 8,
          "per_week": h["per_week"] if h else 7}
    title = field(P, _("Habit"), h["title"] if h else "", autofocus=True, hint_text=_("e.g. Read 20 pages"),
                  hint_style=ft.TextStyle(color=P.faint))
    freq = segmented(P, [(str(i), _("Daily") if i == 7 else _('{0}× / week', i)) for i in (7, 5, 3, 2, 1)],
                     str(st["per_week"]) if st["per_week"] in (7, 5, 3, 2, 1) else "7",
                     on_change=lambda e: st.update(per_week=int(e.control.selected[0])))
    grid = ft.Row(wrap=True, spacing=6, run_spacing=6)
    swatches = ft.Row(wrap=True, spacing=8)

    def draw():
        c = P.c(st["color"])
        grid.controls = [ft.Container(ft.Icon(getattr(ft.Icons, ic), color=c if st["icon"] == ic else P.muted, size=20),
                                      width=40, height=40, border_radius=10, alignment=ft.Alignment.CENTER,
                                      bgcolor=P.soft(c, 0.18) if st["icon"] == ic else P.surface2,
                                      on_click=lambda e, ic=ic: (st.update(icon=ic), draw(), app.update()))
                         for ic in ICONS]
        swatches.controls = [ft.Container(width=26, height=26, border_radius=13, bgcolor=P.c(i), tooltip=_(SERIES_NAMES[i]),
                                          border=ft.Border.all(3, P.text) if st["color"] == i else None,
                                          on_click=lambda e, i=i: (st.update(color=i), draw(), app.update()))
                             for i in range(8)]

    draw()
    err = ft.Text("", color=P.bad, size=12.5)

    def save(e):
        t = (title.value or "").strip()
        if not t:
            err.value = _("Give the habit a name.")
            err.update()
            return
        if h:
            habits.update_habit(db, h["id"], title=t, icon=st["icon"], color=st["color"], per_week=st["per_week"])
        else:
            habits.create_habit(db, t, st["per_week"], st["icon"], st["color"])
        app.close_dialog()
        app.refresh()
        app.toast(_("Habit saved"), "good")

    app.dialog(_("Edit habit") if h else _("New habit"), ft.Column([
        title, muted(P, _("How often"), 12), freq, muted(P, _("Icon"), 12), grid, muted(P, _("Colour"), 12), swatches,
        muted(P, _('Reaching the weekly target earns +{0} credits. You can check today or yesterday (if you forgot).', habits.WEEK_REWARD), 12), err,
    ], spacing=10, tight=True), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        ft.Button(content=_("Save"), icon=ft.Icons.CHECK_ROUNDED, on_click=save,
                  style=ft.ButtonStyle(bgcolor=P.accent, color="#ffffff", icon_color="#ffffff",
                                       shape=ft.RoundedRectangleBorder(radius=10))),
    ], icon=ft.Icons.REPEAT_ROUNDED, width=520)


def view(app) -> ft.Control:
    P, db = app.P, app.db
    today = date.today()
    hs = habits.habits(db)

    def delete(h):
        def go():
            habits.delete_habit(db, h["id"])
            app.refresh()
            app.toast(_("Habit deleted"), "warn")
        app.confirm(_("Delete habit?"), _('“{0}” and its history will be removed.', h['title']), go, _("Delete"), danger=True)

    cards = []
    for i, h in enumerate(hs):
        st = habits.status(db, h)
        c = P.c(h["color"])

        def check_btn(day, done, label, hid=h["id"], c=c):
            return ft.Container(
                ft.Row([ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED if done else ft.Icons.RADIO_BUTTON_UNCHECKED_ROUNDED,
                                size=18, color="#ffffff" if done else c),
                        ft.Text(label, size=13, weight=ft.FontWeight.W_600, color="#ffffff" if done else P.text)],
                       spacing=6, tight=True),
                padding=ft.Padding.symmetric(horizontal=12, vertical=8), border_radius=10,
                bgcolor=c if done else P.soft(c, 0.12), animate=ft.Animation(200, EASE),
                on_click=lambda e: habit_toggle(app, hid, day))

        dots = ft.Row([ft.Column([
            ft.Container(width=22, height=22, border_radius=6, bgcolor=c if on else P.surface3,
                         tooltip='{0}'.format(dt(today - timedelta(days=6 - k), '%a %b %d'))),
            ft.Text(day_name(today - timedelta(days=6 - k), True)[:1], size=10, color=P.muted)],
            spacing=2, horizontal_alignment=ft.CrossAxisAlignment.CENTER, tight=True)
            for k, on in enumerate(st["last7"])], spacing=5)
        target_met = st["week"] >= h["per_week"]
        cards.append(reveal(card(P, ft.Column([
            ft.Row([
                ft.Container(ft.Icon(getattr(ft.Icons, h["icon"], ft.Icons.REPEAT_ROUNDED), color=c, size=22),
                             width=44, height=44, border_radius=12, bgcolor=P.soft(c, 0.15),
                             alignment=ft.Alignment.CENTER),
                ft.Column([ft.Text(h["title"], size=15, weight=ft.FontWeight.W_600, color=P.text, max_lines=2),
                           muted(P, _("Every day") if h["per_week"] >= 7 else _('{0}× per week', h['per_week']), 12)],
                          spacing=1, expand=True, tight=True),
                ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ_ROUNDED, icon_color=P.muted, items=[
                    ft.PopupMenuItem(content=_("Edit"), icon=ft.Icons.EDIT_ROUNDED,
                                     on_click=lambda e, h=h: habit_dialog(app, h)),
                    ft.PopupMenuItem(content=_("Delete"), icon=ft.Icons.DELETE_OUTLINE_ROUNDED,
                                     on_click=lambda e, h=h: delete(h)),
                ]),
            ], spacing=12),
            ft.Row([pill(P, _('{0}/{1} this week', st['week'], h['per_week']), P.good if target_met else P.muted,
                         ft.Icons.TASK_ALT_ROUNDED if target_met else ft.Icons.DATA_USAGE_ROUNDED),
                    pill(P, (plural(st['streak'], '{0}-day streak', '{0}-day streak') if st['unit'] == 'day' else plural(st['streak'], '{0}-week streak', '{0}-week streak')), P.warn,
                         ft.Icons.LOCAL_FIRE_DEPARTMENT_ROUNDED) if st["streak"] else
                    muted(P, _("Start a streak today"), 11.5)], spacing=6, wrap=True),
            dots,
            ft.Row([check_btn(today, st["today"], _("Today")),
                    check_btn(today - timedelta(days=1), st["yesterday"], _("Yesterday"))], spacing=8, wrap=True),
        ], spacing=12), padding=16, col={"xs": 12, "md": 6, "xl": 4}), i))

    new = primary_btn(P, _("New habit"), lambda e: habit_dialog(app), ft.Icons.ADD_ROUNDED)
    header = app.header(_("Habits"), _("Small things you repeat. Keep the chain going."), [new])
    if not hs:
        return app.scaffold(header, [card(P, empty(
            P, ft.Icons.REPEAT_ROUNDED, _("No habits yet"),
            _("Add things you want to do regularly — sport, reading, prayer, language practice… Check them each "
            "day and get reminded in the evening."), primary_btn(P, _("Create a habit"), lambda e: habit_dialog(app),
                                                               ft.Icons.ADD_ROUNDED)))])
    return app.scaffold(header, [ft.ResponsiveRow(cards, spacing=14, run_spacing=14)])
