"""Reusable, animated building blocks."""
from __future__ import annotations

from datetime import date
from typing import Callable, Optional

import flet as ft

from .theme import EASE, Palette
from ..i18n import _, N_, dt

R = 14  # card radius


def txt(value, size=14, color=None, weight=None, **kw) -> ft.Text:
    return ft.Text(str(value), size=size, color=color, weight=weight, **kw)


def h1(P: Palette, value: str) -> ft.Text:
    return ft.Text(value, size=26, weight=ft.FontWeight.W_700, color=P.text)


def h2(P: Palette, value: str, size=16) -> ft.Text:
    return ft.Text(value, size=size, weight=ft.FontWeight.W_600, color=P.text)


def muted(P: Palette, value: str, size=13, **kw) -> ft.Text:
    return ft.Text(value, size=size, color=P.muted, **kw)


def card(P: Palette, content: ft.Control, *, padding=18, on_click=None, hover=True, bgcolor=None,
         border_color=None, expand=None, col=None, width=None, height=None, gradient=None,
         radius=R, data=None) -> ft.Container:
    base_border = border_color or P.border

    def _hover(e):
        e.control.border = ft.Border.all(1, P.faint if e.data else base_border)
        if on_click:
            e.control.scale = 1.012 if e.data else 1
        e.control.update()

    kw = {}
    if col is not None:
        kw["col"] = col
    return ft.Container(
        content=content, padding=padding, bgcolor=bgcolor or P.surface, gradient=gradient,
        border=ft.Border.all(1, base_border), border_radius=radius, on_click=on_click,
        on_hover=_hover if hover else None, expand=expand, width=width, height=height, data=data,
        animate=ft.Animation(220, EASE), animate_scale=ft.Animation(220, EASE), **kw,
    )


def pill(P: Palette, text: str, color: str, icon=None, size=11.5, solid=False) -> ft.Container:
    items = []
    if icon:
        items.append(ft.Icon(icon, size=size + 2, color=P.bg if solid else color))
    items.append(ft.Text(text, size=size, weight=ft.FontWeight.W_600, color=P.bg if solid else color))
    return ft.Container(
        content=ft.Row(items, spacing=4, tight=True, vertical_alignment=ft.CrossAxisAlignment.CENTER),
        padding=ft.Padding.symmetric(horizontal=9, vertical=3), border_radius=20,
        bgcolor=color if solid else P.soft(color, 0.14),
    )


HEALTH = {
    "done": (N_("Done"), "CHECK_CIRCLE_ROUNDED"),
    "on_track": (N_("On track"), "TRENDING_UP_ROUNDED"),
    "at_risk": (N_("At risk"), "WARNING_AMBER_ROUNDED"),
    "overdue": (N_("Overdue"), "ERROR_ROUNDED"),
    "idle": (N_("Not started"), "RADIO_BUTTON_UNCHECKED_ROUNDED"),
}


def health_pill(P: Palette, state: str) -> ft.Container:
    label, icon = HEALTH.get(state, ("—", "CIRCLE_OUTLINED"))
    return pill(P, _(label), P.status(state), getattr(ft.Icons, icon))


def ring(P: Palette, value: float, size=64, color=None, stroke=7, label: Optional[str] = None,
         sub: Optional[str] = None, label_size=None) -> ft.Stack:
    value = max(0.0, min(1.0, value or 0))
    center = [ft.Text(label if label is not None else f"{round(value * 100)}%",
                      size=label_size or max(11, size * 0.22), weight=ft.FontWeight.W_700, color=P.text)]
    if sub:
        center.append(ft.Text(sub, size=max(9, size * 0.11), color=P.muted))
    return ft.Stack([
        ft.Container(ft.ProgressRing(value=1, stroke_width=stroke, color=P.surface3, width=size, height=size),
                     width=size, height=size),
        ft.Container(ft.ProgressRing(value=value, stroke_width=stroke, color=color or P.accent, width=size,
                                     height=size, stroke_cap=ft.StrokeCap.ROUND), width=size, height=size),
        ft.Container(ft.Column(center, spacing=0, tight=True, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                     width=size, height=size, alignment=ft.Alignment.CENTER),
    ], width=size, height=size)


def bar(P: Palette, value: float, color=None, height=6, bg=None) -> ft.ProgressBar:
    return ft.ProgressBar(value=max(0.0, min(1.0, value or 0)), color=color or P.accent, bgcolor=bg or P.surface3,
                          bar_height=height, border_radius=height)


def icon_box(P: Palette, icon, color: str, size=38, icon_size=20) -> ft.Container:
    return ft.Container(ft.Icon(icon, color=color, size=icon_size), width=size, height=size,
                        bgcolor=P.soft(color, 0.15), border_radius=size * 0.3, alignment=ft.Alignment.CENTER)


def kpi(P: Palette, icon, color: str, label: str, value: str, sub: str = "", col=None, trailing=None,
        compact=False, sub_color: Optional[str] = None) -> ft.Container:
    right = [muted(P, label, 12.5, max_lines=1),
             ft.Text(value, size=20 if compact else 24, weight=ft.FontWeight.W_700, color=P.text)]
    if sub:
        right.append(ft.Text(sub, size=11.5, color=sub_color, max_lines=2) if sub_color else
                     muted(P, sub, 11.5, max_lines=2))
    row = ([] if compact else [icon_box(P, icon, color, 44, 22)]) + [
        ft.Column(right, spacing=1, tight=True, expand=True)]
    if trailing and not compact:
        row.append(trailing)
    return card(P, ft.Row(row, spacing=14, vertical_alignment=ft.CrossAxisAlignment.CENTER), col=col, padding=16)


def section(P: Palette, title: str, *, action: Optional[ft.Control] = None, icon=None) -> ft.Row:
    left = [ft.Icon(icon, size=18, color=P.muted)] if icon else []
    left.append(h2(P, title, 15))
    items = [ft.Row(left, spacing=8, expand=True)]
    if action:
        items.append(action)
    return ft.Row(items, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def empty(P: Palette, icon, title: str, subtitle: str = "", action: Optional[ft.Control] = None) -> ft.Container:
    items = [ft.Container(ft.Icon(icon, size=34, color=P.accent), width=72, height=72,
                          bgcolor=P.soft(P.accent, 0.12), border_radius=36, alignment=ft.Alignment.CENTER),
             ft.Text(title, size=16, weight=ft.FontWeight.W_600, color=P.text, text_align=ft.TextAlign.CENTER)]
    if subtitle:
        items.append(ft.Text(subtitle, size=13, color=P.muted, text_align=ft.TextAlign.CENTER))
    if action:
        items.append(ft.Container(action, margin=ft.Margin.only(top=6)))
    return ft.Container(ft.Column(items, horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=8, tight=True),
                        padding=30, alignment=ft.Alignment.CENTER)


def primary_btn(P: Palette, text: str, on_click=None, icon=None, color=None, disabled=False, expand=None) -> ft.Button:
    return ft.Button(
        content=text, icon=icon, on_click=on_click, disabled=disabled, expand=expand,
        style=ft.ButtonStyle(bgcolor=color or P.accent, color="#ffffff", icon_color="#ffffff",
                             shape=ft.RoundedRectangleBorder(radius=10), elevation=0,
                             padding=ft.Padding.symmetric(horizontal=18, vertical=14)),
    )


def ghost_btn(P: Palette, text: str, on_click=None, icon=None, color=None, disabled=False) -> ft.Button:
    return ft.Button(
        content=text, icon=icon, on_click=on_click, disabled=disabled,
        style=ft.ButtonStyle(bgcolor=P.surface2, color=color or P.text, icon_color=color or P.muted,
                             shape=ft.RoundedRectangleBorder(radius=10), elevation=0,
                             side=ft.BorderSide(1, P.border),
                             padding=ft.Padding.symmetric(horizontal=14, vertical=12)),
    )


def icon_btn(P: Palette, icon, on_click=None, tooltip=None, color=None, size=20, bg=None) -> ft.IconButton:
    return ft.IconButton(icon=icon, icon_size=size, icon_color=color or P.muted, tooltip=tooltip, on_click=on_click,
                         bgcolor=bg, style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10)))


def field(P: Palette, label: str, value: str = "", **kw) -> ft.TextField:
    return ft.TextField(label=label, value=value, border_radius=10, border_color=P.border,
                        focused_border_color=P.accent, filled=True, fill_color=P.surface2,
                        text_size=14, color=P.text, label_style=ft.TextStyle(color=P.muted), **kw)


def dropdown(P: Palette, label: str, options: list[tuple[str, str]], value: Optional[str] = None,
             on_select=None, width=None, **kw) -> ft.Dropdown:
    return ft.Dropdown(label=label, value=value, options=[ft.DropdownOption(key=k, text=t) for k, t in options],
                       on_select=on_select, width=width, border_radius=10, border_color=P.border,
                       focused_border_color=P.accent, filled=True, fill_color=P.surface2, text_size=14,
                       color=P.text, bgcolor=P.surface2, **kw)


def segmented(P: Palette, options: list[tuple[str, str]], value: str, on_change=None) -> ft.SegmentedButton:
    return ft.SegmentedButton(
        segments=[ft.Segment(value=k, label=ft.Text(t, size=12.5)) for k, t in options],
        selected=[value], allow_empty_selection=False, allow_multiple_selection=False, show_selected_icon=False,
        on_change=on_change,
        style=ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=10),
                             side=ft.BorderSide(1, P.border),
                             bgcolor={ft.ControlState.SELECTED: P.soft(P.accent, 0.22),
                                      ft.ControlState.DEFAULT: P.surface2},
                             color={ft.ControlState.SELECTED: P.text, ft.ControlState.DEFAULT: P.muted}),
    )


def score_color(P: Palette, score) -> str:
    """Green / amber / red for a daily score (the same everywhere: calendar, charts)."""
    if score is None or score < 0:
        return P.muted
    return P.good if score >= 80 else (P.warn if score >= 55 else P.bad)


def logo_mark(size=34) -> ft.Image:
    """The Lifer logo (assets/logo.svg, made by packaging/make_icons.py)."""
    return ft.Image(src="logo.svg", width=size, height=size)


def color_dot(color: str, size=10) -> ft.Container:
    return ft.Container(width=size, height=size, bgcolor=color, border_radius=size)


def fmt_date(d: Optional[date], with_year=False) -> str:
    if not d:
        return "—"
    return dt(d, "%b %d, %Y" if with_year else "%b %d")


def rel_day(d: Optional[date]) -> str:
    if not d:
        return "—"
    n = (d - date.today()).days
    if n == 0:
        return "today"
    if n == 1:
        return "tomorrow"
    if n == -1:
        return "yesterday"
    if 1 < n < 7:
        return dt(d, "%A")
    if n < 0:
        return _('{0}d ago', -n)
    return _('in {0}d', n)


def reveal(ctrl: ft.Control, delay_index: int = 0) -> ft.Control:
    """Prepare a control for a staggered fade/slide-in (App.play_reveals triggers it)."""
    ctrl.opacity = 0
    ctrl.offset = ft.Offset(0, 0.06)
    ctrl.animate_opacity = ft.Animation(420, EASE)
    ctrl.animate_offset = ft.Animation(520, EASE)
    ctrl.data = {"reveal": delay_index, **(ctrl.data if isinstance(ctrl.data, dict) else {})}
    return ctrl


def date_button(P: Palette, page: ft.Page, label: str, value: Optional[date], on_pick: Callable[[date], None],
                first: Optional[date] = None, last: Optional[date] = None, disabled=False) -> ft.Container:
    """A field-looking button that opens a date picker."""
    from datetime import datetime as _dt
    text = ft.Text(fmt_date(value, True) if value else _("Pick a date"), size=14, color=P.text if value else P.muted)

    def picked(e):
        v = e.control.value
        if v is None:
            return
        # Flutter sends the picked day as local midnight converted to UTC: convert back to local
        # time first, or every pick lands one day early east of UTC (e.g. Tunis, UTC+1).
        d = v.astimezone().date() if isinstance(v, _dt) else v
        text.value = fmt_date(d, True)
        text.color = P.text
        text.update()
        on_pick(d)

    def open_(e):
        dp = ft.DatePicker(value=value or date.today(), first_date=first or date(2020, 1, 1),
                           last_date=last or date(2100, 1, 1), on_change=picked)
        page.show_dialog(dp)

    return ft.Container(
        ft.Column([ft.Text(label, size=11.5, color=P.muted),
                   ft.Row([ft.Icon(ft.Icons.CALENDAR_MONTH_ROUNDED, size=16, color=P.muted), text], spacing=8)],
                  spacing=2, tight=True),
        padding=ft.Padding.symmetric(horizontal=12, vertical=9), bgcolor=P.surface2, border_radius=10,
        border=ft.Border.all(1, P.border), on_click=None if disabled else open_, expand=True,
        opacity=0.5 if disabled else 1,
    )


def time_options(step=15) -> list[tuple[str, str]]:
    return [(str(m), f"{m // 60:02d}:{m % 60:02d}") for m in range(0, 24 * 60 + 1, step)]


def banner(P: Palette, icon, color: str, title: str, lines: list[str], note: str = "",
           action: Optional[ft.Control] = None) -> ft.Container:
    """A soft highlighted notice (reminders, warnings)."""
    body = [ft.Text(title, size=14, weight=ft.FontWeight.W_600, color=P.text)]
    body += [ft.Text("•  " + ln, size=13, color=P.text) for ln in lines]
    if note:
        body.append(muted(P, note, 12))
    row = [ft.Container(ft.Icon(icon, color=color, size=20), width=36, height=36, border_radius=10,
                        bgcolor=P.soft(color, 0.16), alignment=ft.Alignment.CENTER),
           ft.Column(body, spacing=3, expand=True, tight=True)]
    if action:
        row.append(action)
    return ft.Container(ft.Row(row, spacing=12, vertical_alignment=ft.CrossAxisAlignment.START),
                        padding=14, border_radius=14, bgcolor=P.soft(color, 0.08),
                        border=ft.Border.all(1, P.soft(color, 0.35)))
