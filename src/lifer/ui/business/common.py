"""Pieces shared by the business screens: forms, lists, tables, number fields, saving a file."""
from __future__ import annotations

import sqlite3
import sys
import traceback
from datetime import date
from pathlib import Path
from typing import Callable, Optional

import flet as ft

from ...business import core, money
from ...i18n import _, N_
from ..components import card, date_button, dropdown, field, fmt_date, ghost_btn, muted, primary_btn

W6, W7 = ft.FontWeight.W_600, ft.FontWeight.W_700
# what the database says when a lock refuses a write (business/schema.py)
LOCK_TEXTS = {"This period is closed": N_("This period is closed. Use a later date, or reopen it in Accounting."),
              "Issued records cannot be changed": N_("This is already in the books and can't be changed. Correct it "
                                                     "with a new record.")}


def explain(ex: Exception) -> str:
    """A message for the user from an error raised by the business code or a lock."""
    if isinstance(ex, sqlite3.Error):
        return _(LOCK_TEXTS[str(ex)]) if str(ex) in LOCK_TEXTS else _("Something went wrong: {0}", ex)
    return str(ex)


def attempt(app, fn: Callable, done: str = "") -> bool:
    """Run an action from a button: refresh and confirm, or say what went wrong."""
    try:
        fn()
    except (ValueError, sqlite3.Error) as ex:
        app.refresh()
        app.toast(explain(ex), "bad")
        return False
    app.refresh()
    if done:
        app.toast(done, "good")
    return True


def form(app, title: str, controls: list, on_save: Callable[[], Optional[str]], ok: str = "", icon=None, width=540,
         extra: Optional[list] = None, danger: bool = False):
    """A dialog with fields. `on_save` raises ValueError to keep it open with a message; it may return a text to
    show once saved, or False when it opened something itself."""
    P = app.P
    err = ft.Text("", size=12.5, color=P.bad, visible=False)
    busy = {"on": False}

    def save(e=None):
        if busy["on"]:  # a double click must not record something twice
            return
        busy["on"] = True
        try:
            msg = on_save()
        except (ValueError, sqlite3.Error) as ex:
            if not isinstance(ex, ValueError):
                traceback.print_exc()
            err.value, err.visible = explain(ex), True
            app.update()
            return
        finally:
            busy["on"] = False
        if msg is False:
            return
        app.close_dialog()
        app.refresh()
        app.toast(msg or _("Saved"), "good")

    for c in controls:
        if isinstance(c, ft.TextField) and not c.multiline and c.on_submit is None:
            c.on_submit = save
    return app.dialog(title, ft.Column(controls + [err], spacing=12, tight=True,
                                       horizontal_alignment=ft.CrossAxisAlignment.STRETCH),
                      (extra or []) + [ft.TextButton(_("Cancel"), on_click=app.close_dialog),
                                       primary_btn(P, ok or _("Save"), save, color=P.bad if danger else None)],
                      icon=icon, width=width)


def pair(*controls) -> ft.Row:
    """Fields side by side."""
    for c in controls:
        c.expand = True
    return ft.Row(list(controls), spacing=10, vertical_alignment=ft.CrossAxisAlignment.START)


def number(P, label: str, text: str = "", **kw) -> ft.TextField:
    return field(P, label, text, keyboard_type=ft.KeyboardType.NUMBER, **kw)


def need(value, message: str = ""):
    """The value, or an error when a number field could not be read."""
    if value is None:
        raise ValueError(message or _("Not a valid number"))
    return value


def read_money(app, ctl, blank: Optional[int] = None) -> int:
    if not (ctl.value or "").strip() and blank is not None:
        return blank
    return need(core.currency(app.db).parse(ctl.value))


def read_price(app, ctl) -> int:
    return need(core.currency(app.db).parse_price(ctl.value)) if (ctl.value or "").strip() else 0


def read_scaled(ctl, scale: int, blank: Optional[int] = 0) -> Optional[int]:
    return need(money.parse(ctl.value, scale)) if (ctl.value or "").strip() else blank


def date_pick(app, label: str, st: dict, key: str, after: Optional[Callable] = None, **kw) -> ft.Container:
    """A date kept in st[key]; `after` runs with the new date."""
    def picked(d):
        st[key] = d
        if after:
            after(d)
    return date_button(app.P, app.page, label, st[key], picked, **kw)


def contact_picker(app, role: str, value: Optional[int], on_select=None) -> ft.Dropdown:
    """Customers or suppliers. The chosen one stays in the list even when it is archived or has the other role."""
    rows = core.contacts(app.db, role)
    cur = core.contact(app.db, value)
    if cur is not None and value not in {r["id"] for r in rows}:
        rows.insert(0, cur)
    return dropdown(app.P, _("Customer") if role == "customer" else _("Supplier"), [(str(r["id"]), r["name"]) for r in rows],
                    str(value) if value else None, on_select, expand=True, enable_filter=True, editable=True)


def cash_picker(app, value: Optional[int] = None, label: str = "") -> ft.Dropdown:
    """Cash boxes and bank accounts; the one used last is chosen."""
    rows = core.cash_accounts(app.db)
    known = {r["id"] for r in rows}
    if value not in known:
        value = app.db.scalar("SELECT cash_id FROM biz_journal WHERE cash_id IS NOT NULL ORDER BY date DESC, source_id DESC "
                              "LIMIT 1")
    value = value if value in known else rows[0]["id"] if rows else None
    return dropdown(app.P, label or _("Cash or bank account"), [(str(r["id"]), r["name"]) for r in rows],
                    str(value) if value else None)


def tax_picker(app, chosen: list[int], on_change: Optional[Callable] = None) -> ft.Control:
    """Chips to switch taxes on and off. `chosen` is edited in place, in the order of the settings."""
    P = app.P
    all_taxes = [t for t in core.taxes(app.db)] + [t for i, t in core.tax_map(app.db).items()
                                                   if i in chosen and i not in {x.id for x in core.taxes(app.db)}]
    box = ft.Row(wrap=True, spacing=6, run_spacing=6)

    def draw():
        box.controls = [ft.Container(
            ft.Text(t.name, size=12.5, color=P.text if t.id in chosen else P.muted),
            padding=ft.Padding.symmetric(horizontal=10, vertical=6), border_radius=10,
            bgcolor=P.soft(P.accent, 0.18) if t.id in chosen else P.surface2,
            border=ft.Border.all(1, P.accent if t.id in chosen else P.border),
            on_click=lambda e, i=t.id: flip(i)) for t in all_taxes]

    def flip(i):
        chosen.remove(i) if i in chosen else chosen.append(i)
        order = [t.id for t in all_taxes]
        chosen.sort(key=order.index)
        draw()
        if on_change:
            on_change()
        app.update()

    draw()
    return box if all_taxes else muted(P, _("No taxes yet. Add them in Settings if you charge any."), 12.5)


def search_box(app, key: str, hint: str, redraw: Callable[[], None]) -> ft.TextField:
    """Filters a list as you type. The text is kept in app.state[key]."""
    P = app.P

    def change(e):
        app.state[key] = e.control.value or ""
        redraw()
        app.update()
    return ft.TextField(value=app.state.get(key, ""), hint_text=hint, hint_style=ft.TextStyle(color=P.muted, size=13),
                        prefix_icon=ft.Icons.SEARCH_ROUNDED, border_radius=10, border_color=P.border, filled=True,
                        fill_color=P.surface2, text_size=13.5, color=P.text, height=44, dense=True, on_change=change,
                        content_padding=ft.Padding.symmetric(horizontal=10, vertical=8), expand=True)


def tabs(app, key: str, options: list[tuple[str, str]], default: str = "") -> tuple[str, ft.Control]:
    """Sub screens: the chosen one (kept in app.state) and the control that switches."""
    cur = app.state.get(key) or default or options[0][0]
    if cur not in [k for k, _l in options]:
        cur = options[0][0]

    def pick(k):
        app.state[key] = k
        app.refresh(animate=True)
    P = app.P
    row = ft.Row([ft.Container(
        ft.Text(label, size=13, weight=W6 if k == cur else ft.FontWeight.W_500, color=P.text if k == cur else P.muted),
        padding=ft.Padding.symmetric(horizontal=14, vertical=8), border_radius=10,
        bgcolor=P.soft(P.accent, 0.15) if k == cur else None, on_click=lambda e, k=k: pick(k)) for k, label in options],
        spacing=4, scroll=ft.ScrollMode.AUTO)
    return cur, ft.Container(row, border=ft.Border.only(bottom=ft.BorderSide(1, P.border)),
                             padding=ft.Padding.only(bottom=8))


def line(P, title: str, sub: str = "", leading: Optional[ft.Control] = None, trailing: Optional[list] = None,
         on_click=None, faded: bool = False) -> ft.Container:
    """One row of a list."""
    text = [ft.Text(title, size=14, weight=W6, color=P.text, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)]
    if sub:
        text.append(muted(P, sub, 12, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS))

    def hover(e):
        e.control.bgcolor = P.surface2 if e.data else None
        e.control.update()
    return ft.Container(
        ft.Row(([leading] if leading else []) + [ft.Column(text, spacing=1, tight=True, expand=True)] + (trailing or []),
               spacing=12), padding=ft.Padding.symmetric(horizontal=12, vertical=9), border_radius=10,
        on_click=on_click, on_hover=hover if on_click else None, opacity=0.55 if faded else 1)


def amount(P, text: str, color=None, size=14, weight=W6) -> ft.Text:
    return ft.Text(text, size=size, weight=weight, color=color or P.text, text_align=ft.TextAlign.END, no_wrap=True)


def listing(app, rows: list, nothing: ft.Control, limit: int = 100, key: str = "") -> ft.Control:
    """Rows in a card, with "Show more" when there are many."""
    P = app.P
    if not rows:
        return nothing
    n = app.state.get(f"more_{key}", 0) + limit
    body = [ft.Column([r() if callable(r) else r for r in rows[:n]], spacing=2)]
    if len(rows) > n:
        def more(e):
            app.state[f"more_{key}"] = n
            app.refresh()
        body.append(ghost_btn(P, _("Show more ({0} left)", len(rows) - n), more))
    return card(P, ft.Column(body, spacing=8), hover=False, padding=10)


def table(P, heads: list[str], rows: list[list], widths: list, total: Optional[list] = None, on_click=None) -> ft.Control:
    """A plain table. `widths`: a number of pixels, or None for the column that takes the rest. Number columns
    (every column with a width) are aligned to the end."""
    def cell(v, w, head=False, strong=False):
        if not isinstance(v, ft.Control):
            v = ft.Text(str(v), size=12 if head else 13, color=P.muted if head else P.text,
                        weight=W6 if head or strong else None, max_lines=2, overflow=ft.TextOverflow.ELLIPSIS,
                        text_align=ft.TextAlign.START if w is None else ft.TextAlign.END)
        return ft.Container(v, width=w, expand=w is None)

    def tr(vals, head=False, strong=False, click=None):
        return ft.Container(ft.Row([cell(v, w, head, strong) for v, w in zip(vals, widths)], spacing=10),
                            padding=ft.Padding.symmetric(horizontal=6, vertical=7), on_click=click, border_radius=6,
                            border=ft.Border.only(bottom=ft.BorderSide(1, P.border)) if head else
                            ft.Border.only(top=ft.BorderSide(1, P.border)) if strong else None)
    body = [tr(heads, head=True)] + [tr(r, click=(lambda e, i=i: on_click(i)) if on_click else None)
                                     for i, r in enumerate(rows)]
    if total:
        body.append(tr(total, strong=True))
    return ft.Column(body, spacing=0)


async def save_file(app, name: str, data: bytes, mime: str, done: str = ""):
    """Share a file on a phone; save it where the user picks on a computer."""
    try:
        if not app.desktop:
            await app.share.share_files([ft.ShareFile.from_bytes(data, mime_type=mime, name=name)], text=name)
            return
        import shutil
        ext = name.rsplit(".", 1)[-1]
        if any(shutil.which(x) for x in ("zenity", "kdialog", "qarma")) or not sys.platform.startswith("linux"):
            path = await app.file_picker.save_file(dialog_title=_("Save file"), file_name=name,
                                                   allowed_extensions=[ext], src_bytes=data)
        else:  # no file dialog available: save to Downloads
            folder = Path.home() / "Downloads"
            path = str((folder if folder.is_dir() else Path.home()) / name)
        if path:
            p = Path(path if path.lower().endswith(f".{ext}") else f"{path}.{ext}")
            p.write_bytes(data)
            app.toast(done or _("Saved {0}", p.name), "good")
    except Exception as ex:  # noqa: BLE001
        app.toast(_('Export failed: {0}', ex), "bad")


def iso(d: Optional[str]) -> str:
    return fmt_date(date.fromisoformat(d[:10]), True) if d else "—"


__all__ = [n for n in dir() if not n.startswith("__")]
