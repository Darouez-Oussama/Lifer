"""Lightweight animated charts built from containers (work on desktop, web and tablets).

Bars start at height 0 and grow when App.play_reveals() runs (`data['grow']`).
Every mark carries a tooltip; text uses ink colours, colour marks carry identity.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Optional

import flet as ft

from ..planner import fmt_min
from .components import muted
from .theme import EASE, Palette
from ..i18n import _, dt


def _nice_minutes(v: float, intervals: int = 3) -> float:
    """Round up so each grid step is a 'clock friendly' duration (15m, 30m, 1h, 1h30...)."""
    for step in (5, 10, 15, 20, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360, 480, 600, 720):
        if v <= step * intervals:
            return step * intervals
    return _nice_max(v)


def _nice_max(v: float) -> float:
    if v <= 0:
        return 60
    exp = 10 ** math.floor(math.log10(v))
    for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        if v <= m * exp:
            return m * exp
    return 10 * exp


def legend(P: Palette, items: list[tuple[str, str]]) -> ft.Row:
    return ft.Row([ft.Row([ft.Container(width=10, height=10, bgcolor=c, border_radius=3), muted(P, t, 12)],
                          spacing=6, tight=True) for t, c in items], spacing=16, wrap=True)


def grow_bar(color: str, target: float, width: Optional[float], tooltip: str, radius=4,
             expand=None, border=None) -> ft.Container:
    return ft.Container(
        width=width, height=0, bgcolor=color, expand=expand, tooltip=tooltip, border=border,
        border_radius=ft.BorderRadius.only(top_left=radius, top_right=radius),
        animate=ft.Animation(700, EASE), data={"grow": max(0.0, target)},
    )


def column_chart(P: Palette, labels: list[str], series: list[dict], height=190, unit="min",
                 highlight_last=True, y_fmt=None, rest: Optional[list[bool]] = None) -> ft.Control:
    """series: [{name, color, values, colors?, outline?}] grouped vertical bars over a recessive grid.

    `colors` gives one colour per bar; `rest` marks days without data with a faint dash."""
    y_fmt = y_fmt or (lambda v: fmt_min(v) if unit == "min" else f"{int(round(v))}")
    raw = max([max(s["values"] or [0]) for s in series] + [1])
    intervals = 4 if unit == "pts" else 3
    vmax = 100 if unit == "pts" else (_nice_minutes(raw) if unit == "min" else _nice_max(raw))
    plot_h = height
    groups = []
    n = len(labels)
    for i, lab in enumerate(labels):
        bars = []
        if rest and rest[i]:
            bars.append(ft.Container(height=3, bgcolor=P.soft(P.muted, 0.35), expand=True, border_radius=2,
                                     tooltip=f"{lab} · {_('no data (rest day)')}"))
        for s in ([] if rest and rest[i] else series):
            v = s["values"][i] or 0
            tip = f"{lab} · {s['name']}: {y_fmt(v)}"
            color = s["colors"][i] if s.get("colors") else s["color"]
            if s.get("outline"):  # visible on both themes: a tinted fill and a firm outline
                b = grow_bar(P.soft(color, 0.30), plot_h * v / vmax, None, tip,
                             border=ft.Border.all(1.2, P.soft(color, 0.9)), expand=True)
            else:
                b = grow_bar(color, plot_h * v / vmax, None, tip, expand=True)
            bars.append(b)
        groups.append(ft.Container(
            ft.Row(bars, spacing=2, vertical_alignment=ft.CrossAxisAlignment.END, height=plot_h),
            expand=True, padding=ft.Padding.symmetric(horizontal=3 if n < 20 else 1)))
    grid = ft.Column(
        [ft.Container(height=1, bgcolor=P.soft(P.muted, 0.3 if k == intervals else 0.12))
         for k in range(intervals + 1)],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN, height=plot_h)
    yaxis = ft.Column([muted(P, y_fmt(vmax * (intervals - k) / intervals), 10.5) for k in range(intervals + 1)],
                      alignment=ft.MainAxisAlignment.SPACE_BETWEEN, height=plot_h + 8,
                      horizontal_alignment=ft.CrossAxisAlignment.END)
    step = max(1, n // 7)
    xlabels = ft.Row([ft.Container(muted(P, lab if (i % step == 0 or i == n - 1) else "", 10.5),
                                   expand=True, alignment=ft.Alignment.CENTER)
                      for i, lab in enumerate(labels)], spacing=0)
    plot = ft.Stack([ft.Container(grid, padding=ft.Padding.only(top=0)),
                     ft.Row(groups, spacing=0, vertical_alignment=ft.CrossAxisAlignment.END, height=plot_h)],
                    height=plot_h)
    return ft.Row([
        ft.Container(yaxis, width=40, padding=ft.Padding.only(right=6, bottom=18)),
        ft.Column([plot, xlabels], spacing=6, expand=True),
    ], vertical_alignment=ft.CrossAxisAlignment.START, spacing=0)


def hbars(P: Palette, rows: list[dict], fmt=fmt_min) -> ft.Control:
    """rows: [{label, value, color}] - horizontal bars, value labels in ink."""
    if not rows:
        return muted(P, _("No data yet."))
    vmax = max(r["value"] for r in rows) or 1
    items = []
    for r in rows:
        frac = r["value"] / vmax
        items.append(ft.Column([
            ft.Row([ft.Container(width=8, height=8, bgcolor=r["color"], border_radius=2),
                    ft.Text(r["label"], size=13, color=P.text, expand=True, max_lines=1,
                            overflow=ft.TextOverflow.ELLIPSIS),
                    ft.Text(fmt(r["value"]), size=13, color=P.muted, weight=ft.FontWeight.W_600)], spacing=8),
            ft.Container(
                ft.Row([ft.Container(bgcolor=r["color"], border_radius=4, expand=max(1, int(frac * 1000)),
                                     height=8, tooltip=f"{r['label']}: {fmt(r['value'])}"),
                        ft.Container(expand=max(0, 1000 - int(frac * 1000)) or None, height=8)], spacing=0),
                bgcolor=P.surface2, border_radius=4),
        ], spacing=6))
    return ft.Column(items, spacing=14)


def heatmap(P: Palette, start: date, vals: dict, weeks: int, cell=14, gap=3) -> ft.Control:
    vmax = max(vals.values()) if vals else 0

    def level(v):
        if not v:
            return 0
        if vmax <= 0:
            return 1
        return min(4, 1 + int(3.999 * v / vmax))

    today = date.today()
    cols = []
    for w in range(weeks):
        cells = []
        for d in range(7):
            day = start + timedelta(days=w * 7 + d)
            if day > today:
                cells.append(ft.Container(width=cell, height=cell))
                continue
            v = vals.get(day, 0)
            cells.append(ft.Container(width=cell, height=cell, bgcolor=P.seq[level(v)], border_radius=3,
                                      tooltip='{0}: {1}'.format(dt(day, '%a %b %d'), fmt_min(v) if v else _('no work')),
                                      border=ft.Border.all(1, P.text) if day == today else None))
        cols.append(ft.Column(cells, spacing=gap))
    days = ft.Column([muted(P, x, 10) for x in [_("Mon"), "", _("Wed"), "", _("Fri"), "", _("Sun")]],
                     spacing=gap, height=7 * cell + 6 * gap, alignment=ft.MainAxisAlignment.SPACE_BETWEEN)
    scale = ft.Row([muted(P, _("Less"), 10.5)] +
                   [ft.Container(width=11, height=11, bgcolor=c, border_radius=2) for c in P.seq] +
                   [muted(P, _("More"), 10.5)], spacing=4, tight=True)
    return ft.Column([
        ft.Row([days, ft.Row(cols, spacing=gap, scroll=ft.ScrollMode.AUTO, expand=True)], spacing=8,
               vertical_alignment=ft.CrossAxisAlignment.START),
        ft.Row([scale], alignment=ft.MainAxisAlignment.END),
    ], spacing=8)


def timeline_strip(P: Palette, slots: list[tuple[int, int]], actual: list[tuple[int, int]],
                   now_min: Optional[int] = None, height=34) -> ft.Control:
    """Scheduled sessions (soft) vs actual check-ins (solid) over the day."""
    pts = [a for a, _b in slots + actual] + [b for _a, b in slots + actual]
    if now_min is not None:
        pts.append(now_min)
    lo = max(0, (min(pts) // 60 - 1) * 60) if pts else 8 * 60
    hi = min(24 * 60, (max(pts) // 60 + 2) * 60) if pts else 20 * 60
    span = max(60, hi - lo)

    def seg(a, b, color, top, h, tip, border=None):
        return ft.Container(left=0, top=top, height=h, bgcolor=color, border_radius=5, tooltip=tip, border=border,
                            data={"seg": ((a - lo) / span, (b - a) / span)})

    controls = []
    for a, b in slots:
        controls.append(seg(a, b, P.soft(P.accent, 0.22), 0, height, _('Scheduled {0:02d}:{1:02d}–{2:02d}:{3:02d}', a // 60, a % 60, b // 60, b % 60), ft.Border.all(1, P.soft(P.accent, 0.5))))
    for a, b in actual:
        controls.append(seg(a, b, P.good, height * 0.3, height * 0.4,
                            _('Worked {0:02d}:{1:02d}–{2:02d}:{3:02d}', a // 60, a % 60, b // 60, b % 60)))
    if now_min is not None and lo <= now_min <= hi:
        controls.append(ft.Container(left=0, top=-4, width=2, height=height + 8, bgcolor=P.bad,
                                     data={"seg": ((now_min - lo) / span, 0)}, tooltip=_("Now")))

    stack = ft.Stack(controls, height=height)

    def place(width: float):
        for c in controls:
            x, w = c.data["seg"]
            c.left = x * width
            if w:
                c.width = max(2, w * width)

    hours = [h for h in range(lo // 60, hi // 60 + 1)]
    step = 1 if len(hours) <= 10 else 2
    ticks = ft.Row([muted(P, f"{h:02d}" if i % step == 0 else "", 10) for i, h in enumerate(hours)],
                   alignment=ft.MainAxisAlignment.SPACE_BETWEEN)

    def on_size(e):
        place(e.width)
        stack.update()

    holder = ft.Container(ft.Container(stack, bgcolor=P.surface2, border_radius=6), on_size_change=on_size)
    return ft.Column([holder, ticks], spacing=4)
