"""Accounts: the chip in the menu, the switcher, the forms, and the card in Settings."""
from __future__ import annotations

import flet as ft

from ..accounts import Account
from ..db import BUSINESS, PERSONAL
from ..i18n import _, N_
from .components import card, field, icon_btn, muted, pill, primary_btn, section, segmented

KIND_NAMES = {PERSONAL: N_("Personal"), BUSINESS: N_("Business")}
KIND_HINTS = {PERSONAL: N_("Goals, schedule, habits and rewards: the life planner."),
              BUSINESS: N_("Contacts, sales, purchases, stock, accounting and staff.")}


def avatar(P, acc: Account, size: int = 28) -> ft.Container:
    icon = ft.Icons.STOREFRONT_ROUNDED if acc.business else ft.Icons.PERSON_ROUNDED
    return ft.Container(ft.Icon(icon, size=size * 0.58, color="#ffffff"), width=size, height=size,
                        border_radius=size * 0.3, bgcolor=P.c(acc.color), alignment=ft.Alignment.CENTER)


def account_chip(app, compact: bool) -> ft.Container:
    """The open account, in the menu. A click opens the switcher."""
    P, acc = app.P, app.account
    name = app.book.title(acc)
    return ft.Container(
        ft.Row([avatar(P, acc, 26)] + ([] if compact else [
            ft.Text(name, size=13, weight=ft.FontWeight.W_600, color=P.text, expand=True, max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS),
            ft.Icon(ft.Icons.UNFOLD_MORE_ROUNDED, size=16, color=P.muted)]),
            spacing=10, alignment=ft.MainAxisAlignment.CENTER if compact else ft.MainAxisAlignment.START),
        padding=ft.Padding.symmetric(horizontal=8, vertical=7), border_radius=10, border=ft.Border.all(1, P.border),
        on_click=lambda e: accounts_dialog(app), tooltip=f"{name} · " + _("Switch account"))


def _rows(app, on_open, edit: bool) -> list[ft.Control]:
    P, out = app.P, []
    for acc in app.book.accounts:
        here = acc.id == app.book.active_id
        tail = [pill(P, _("Open now"), P.good, ft.Icons.CHECK_ROUNDED)] if here else []
        if edit:
            tail.append(icon_btn(P, ft.Icons.EDIT_ROUNDED, lambda e, a=acc: account_form(app, a), _("Edit")))
            if not here:
                tail.append(icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e, a=acc: remove_dialog(app, a),
                                     _("Remove")))
        out.append(ft.Container(
            ft.Row([avatar(P, acc, 34),
                    ft.Column([ft.Text(app.book.title(acc), size=14, weight=ft.FontWeight.W_600, color=P.text,
                                       max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                               muted(P, _(KIND_NAMES[acc.kind]), 12)], spacing=1, tight=True, expand=True)] + tail,
                   spacing=12),
            padding=ft.Padding.symmetric(horizontal=12, vertical=9), border_radius=12, bgcolor=P.surface2,
            border=ft.Border.all(1, P.accent if here else P.border), ink=not here,
            on_click=None if here else (lambda e, a=acc: on_open(a))))
    return out


def accounts_dialog(app):
    """Pick an account to open, or make a new one."""
    def go(acc):
        app.close_dialog()
        app.switch_account(acc.id)

    def new(e):
        app.close_dialog()
        account_form(app)

    app.dialog(_("Accounts"), ft.Column(_rows(app, go, False), spacing=8, tight=True), [
        ft.TextButton(_("New account"), icon=ft.Icons.ADD_ROUNDED, on_click=new),
        ft.TextButton(_("Close"), on_click=app.close_dialog)], icon=ft.Icons.SWITCH_ACCOUNT_ROUNDED, width=440)


def account_form(app, acc: Account | None = None):
    """New account (kind, name, color), or edit the name and color of an existing one."""
    P = app.P
    st = {"kind": acc.kind if acc else PERSONAL, "color": acc.color if acc else len(app.book.accounts) % 8}
    err = ft.Text("", size=12.5, color=P.bad, visible=False)
    hint = muted(P, _(KIND_HINTS[st["kind"]]), 12.5)
    dots = ft.Row(spacing=8, wrap=True)

    def draw_dots():
        dots.controls = [ft.Container(
            ft.Icon(ft.Icons.CHECK_ROUNDED, size=16, color="#ffffff") if i == st["color"] else None,
            width=28, height=28, border_radius=14, bgcolor=c, alignment=ft.Alignment.CENTER,
            on_click=lambda e, i=i: pick_color(i)) for i, c in enumerate(P.series)]

    def pick_color(i):
        st["color"] = i
        draw_dots()
        app.update()

    def pick_kind(e):
        st["kind"] = next(iter(e.control.selected))
        hint.value = _(KIND_HINTS[st["kind"]])
        app.update()

    def save(e):
        made = None
        try:
            if acc:
                app.book.update(acc.id, name.value, st["color"], app.db if acc.id == app.book.active_id else None)
            else:
                made = app.book.create(st["kind"], name.value, st["color"], like=app.db)
        except (ValueError, OSError) as ex:
            err.value, err.visible = str(ex), True
            app.update()
            return
        app.close_dialog()
        if made:
            app.switch_account(made.id)
        else:
            app._apply_lang()  # the window title carries the name of a business
            app.refresh()
            app.toast(_("Saved"), "good")

    name = field(P, _("Account name"), app.book.title(acc) if acc else "", autofocus=True, on_submit=save,
                 max_length=60)
    draw_dots()
    body = ([] if acc else [segmented(P, [(k, _(v)) for k, v in KIND_NAMES.items()], st["kind"], pick_kind), hint])
    body += [name, dots, err]
    if not acc:
        body.append(muted(P, _("Each account keeps its own data, settings, backups and cloud database."), 12))
    app.dialog(_("Edit account") if acc else _("New account"), ft.Column(
        body, spacing=14, tight=True, horizontal_alignment=ft.CrossAxisAlignment.STRETCH), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        primary_btn(P, _("Save") if acc else _("Create"), save)],
        icon=ft.Icons.EDIT_ROUNDED if acc else ft.Icons.PERSON_ADD_ROUNDED, width=440)


def remove_dialog(app, acc: Account):
    P, title = app.P, app.book.title(acc)
    err = ft.Text("", size=12.5, color=P.bad, visible=False)

    def fail(text):
        err.value, err.visible = text, True
        app.update()

    def go(e):
        if (typed.value or "").strip().casefold() != title.casefold():
            fail(_("The name doesn't match."))
            return
        try:
            kept = app.book.remove(acc.id)
        except (ValueError, OSError) as ex:
            fail(str(ex))
            return
        app.close_dialog()
        app.refresh()
        app.toast(_("Account removed. Its files are kept in {0}", kept), "info")

    typed = field(P, _("Account name"), "", autofocus=True, on_submit=go)
    app.dialog(_("Remove “{0}”?", title), ft.Column([
        muted(P, _("The account leaves this device's list. Its files move to the “deleted” folder, and its cloud "
                   "database is not touched."), 13),
        muted(P, _("Type the account name to confirm."), 13), typed, err], spacing=12, tight=True,
        horizontal_alignment=ft.CrossAxisAlignment.STRETCH), [
        ft.TextButton(_("Cancel"), on_click=app.close_dialog),
        primary_btn(P, _("Remove"), go, color=P.bad)], icon=ft.Icons.DELETE_OUTLINE_ROUNDED, width=440)


def accounts_card(app) -> ft.Control:
    P = app.P
    return card(P, ft.Column([
        section(P, _("Accounts"), icon=ft.Icons.SWITCH_ACCOUNT_ROUNDED,
                action=ft.TextButton(_("New account"), icon=ft.Icons.ADD_ROUNDED,
                                     on_click=lambda e: account_form(app))),
        *_rows(app, lambda a: app.switch_account(a.id), True),
        muted(P, _("Each account keeps its own data, settings, backups and cloud database."), 12.5),
    ], spacing=10), hover=False)
