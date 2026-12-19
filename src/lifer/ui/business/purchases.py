"""Purchases: expenses, supplier bills, orders, refunds and the money paid to suppliers."""
from __future__ import annotations

from datetime import date

import flet as ft

from ...business import core, docs, ledger
from ...i18n import _
from ..components import card, dropdown, empty, field, ghost_btn, primary_btn
from .common import (amount, cash_picker, contact_picker, date_pick, form, iso, line, listing, number, pair, read_money,
                     search_box, tabs)
from .documents import NEW_TEXTS, list_body, new_doc, opened, pay_form
from .records import open_record, payments_body


def expense_form(app) -> None:
    """Something paid on the spot: rent, fuel, a subscription."""
    P, db = app.P, app.db
    cur = core.currency(db)
    st = {"day": date.today()}
    hidden = (core.COST_OF_SALES, core.STOCK_DIFF, core.BAD_DEBTS, core.SALARIES, core.EMPLOYER)
    accs = [a for a in core.accounts(db, core.COSTS) if a["code"] not in hidden] + [
        a for a in core.accounts(db, core.ASSETS, core.LIABILITIES) if a["code"] in ("1500",)]
    what = dropdown(P, _("What it is for"), [(a["code"], core.account_name(a)) for a in accs], core.OTHER_COSTS)
    amt = number(P, _("Amount paid ({0})", cur.code), "", autofocus=True)
    taxes = [t for t in core.taxes(db) if t.kind == "percent"]
    tax = dropdown(P, _("Tax inside the amount"), [("0", _("None"))] + [(str(t.id), t.name) for t in taxes], "0")
    cash, note = cash_picker(app), field(P, _("Description"), "")
    who = contact_picker(app, "supplier", None)

    def save():
        ledger.add_expense(db, int(cash.value or 0), what.value, read_money(app, amt), day=st["day"], description=note.value or "",
                           contact_id=int(who.value) if who.value else None, tax_id=int(tax.value) or None)
        return _("Expense recorded")
    form(app, _("New expense"), [pair(amt, what), note] + ([pair(cash, tax)] if taxes else [cash]) + [
        ft.Row([date_pick(app, _("Date"), st, "day")]), ft.Row([who])], save, icon=ft.Icons.RECEIPT_ROUNDED)


def expenses_body(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur = core.currency(db)
    host = ft.Container()

    def one(r):
        sub = [iso(r["date"]), core.account_name(r) if r["description"] else "", r["contact"], r["cash"]]
        return line(P, r["description"] or core.account_name(r), " · ".join(x for x in sub if x),
                    trailing=[amount(P, cur.fmt(r["amount"]))], on_click=lambda e: open_record(app, "expense", r["id"]),
                    faded=bool(r["reversed"] or r["reverses_id"]))

    def draw():
        rows = ledger.expenses(db, app.state.get("q_expenses", ""))
        host.content = listing(app, [lambda r=r: one(r) for r in rows], card(P, empty(
            P, ft.Icons.RECEIPT_ROUNDED, _("No expenses here"), _("Rent, fuel, subscriptions: record what you pay on the spot. "
                                                                 "Use a bill when you pay later or buy goods for your "
                                                                 "stock.")), hover=False), key="expenses")
    draw()
    return [ft.Row([search_box(app, "q_expenses", _("Search by description, supplier or category"), draw)]), host]


def view(app) -> ft.Control:
    P = app.P
    page = opened(app)
    if page is not None:
        return page
    tab, bar = tabs(app, "purchases_tab", [("expenses", _("Expenses")), (docs.BILL, _("Bills")), (docs.ORDER, _("Orders")),
                                           (docs.REFUND, _("Refunds")), ("payments", _("Payments"))])
    if tab == "expenses":
        return app.scaffold(app.header(_("Purchases"), actions=[
            ghost_btn(P, NEW_TEXTS[docs.BILL](), lambda e: new_doc(app, docs.BILL), ft.Icons.DESCRIPTION_ROUNDED),
            primary_btn(P, _("New expense"), lambda e: expense_form(app), ft.Icons.ADD_ROUNDED)]), [bar] + expenses_body(app))
    pay = lambda e: pay_form(app, "supplier")  # noqa: E731
    if tab == "payments":
        return app.scaffold(app.header(_("Purchases"), actions=[
            primary_btn(P, _("Record a payment"), pay, ft.Icons.ADD_ROUNDED)]), [bar] + payments_body(app, "supplier"))
    kind = docs.BILL if tab == docs.REFUND else tab
    return app.scaffold(app.header(_("Purchases"), actions=[
        ghost_btn(P, _("Record a payment"), pay, ft.Icons.PAYMENTS_ROUNDED),
        primary_btn(P, NEW_TEXTS[kind](), lambda e: new_doc(app, kind), ft.Icons.ADD_ROUNDED)]), [bar] + list_body(app, tab))
