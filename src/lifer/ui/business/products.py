"""Products and services, and their stock."""
from __future__ import annotations

import flet as ft

from ...business import core, money
from ...i18n import _
from ..components import card, dropdown, empty, field, icon_btn, muted, pill, primary_btn, segmented
from .common import amount, form, line, listing, number, pair, read_price, read_scaled, search_box, tabs, tax_picker


def item_form(app, row=None, type_: str = core.PRODUCT, on_saved=None, name_text: str = ""):
    P, db = app.P, app.db
    cur = core.currency(db)
    val = lambda k, d="": (row[k] if row else d)  # noqa: E731
    st = {"type": val("type", type_)}
    name = field(P, _("Name"), val("name", name_text), autofocus=True)
    sku, unit = field(P, _("Reference"), val("sku")), field(P, _("Unit"), val("unit"), hint_text=_("piece, hour, kg…"))
    price = number(P, _("Selling price ({0})", cur.code), cur.plain_price(row["price"]) if row else "")
    cost = number(P, _("Usual buying price ({0})", cur.code), cur.plain_price(row["cost"]) if row else "")
    sale, buy = core.ids(val("tax_ids", "[]")), core.ids(val("buy_tax_ids", "[]"))
    stocked = ft.Switch(label=_("Track the stock"), value=bool(val("stocked", 0)), active_color=P.accent)
    reorder = number(P, _("Alert me at or below"), money.fmt_qty(row["reorder_qty"]) if row and row["reorder_qty"] else "")
    note = field(P, _("Description on documents"), val("description"), multiline=True, min_lines=1, max_lines=4)
    income = dropdown(P, _("Income account"), [(a["code"], f"{a['code']} · {core.account_name(a)}")
                                               for a in core.accounts(db, core.INCOME)], val("income_account", core.SALES))
    expense = dropdown(P, _("Expense account"), [(a["code"], f"{a['code']} · {core.account_name(a)}")
                                                 for a in core.accounts(db, core.COSTS)],
                       val("expense_account", core.OTHER_COSTS))
    stock_box = ft.Column([stocked, reorder], spacing=10, tight=True)

    def show():
        stock_box.visible = st["type"] == core.PRODUCT
        reorder.visible = bool(stocked.value)

    def pick(e):
        st["type"] = next(iter(e.control.selected))
        show()
        app.update()

    def flip(e):
        show()
        app.update()
    stocked.on_change = flip
    show()

    def save():
        iid = core.save_item(db, {
            "type": st["type"], "name": name.value, "sku": (sku.value or "").strip(), "unit": (unit.value or "").strip(),
            "description": (note.value or "").strip(), "price": read_price(app, price), "cost": read_price(app, cost),
            "tax_ids": sale, "buy_tax_ids": buy, "stocked": stocked.value,
            "reorder_qty": read_scaled(reorder, money.QTY) if stocked.value else 0,
            "income_account": income.value, "expense_account": expense.value}, row["id"] if row else None)
        if on_saved:
            app.close_dialog()
            on_saved(iid)
            return False

    form(app, _("Edit product") if row else _("New product or service"), [
        segmented(P, [(core.PRODUCT, _("Product")), (core.SERVICE, _("Service"))], st["type"], pick),
        name, pair(sku, unit), pair(price, cost), note,
        muted(P, _("Taxes when selling"), 12), tax_picker(app, sale),
        muted(P, _("Taxes when buying"), 12), tax_picker(app, buy),
        stock_box, pair(income, expense)], save, icon=ft.Icons.INVENTORY_2_ROUNDED)


def stock_pill(app, r) -> ft.Control:
    P = app.P
    q = r["on_hand"] or 0
    low = r["reorder_qty"] and q <= r["reorder_qty"]
    return pill(P, _("{0} in stock", f"{money.fmt_qty(q)} {r['unit']}".strip()), P.bad if q < 0 else P.warn if low else P.good)


def view(app) -> ft.Control:
    P, db = app.P, app.db
    cur = core.currency(db)
    tab, bar = tabs(app, "products_tab", [("", _("All")), (core.PRODUCT, _("Products")), (core.SERVICE, _("Services")),
                                          ("archived", _("Archived"))])
    host = ft.Container()

    def remove(r):
        def go():
            deleted = core.remove_item(db, r["id"])
            app.refresh()
            app.toast(_("Deleted") if deleted else _("Archived: it is used in documents, so it is kept."), "info",
                      None if deleted else lambda: core.restore_item(db, r["id"]))
        app.confirm(_("Remove “{0}”?", r["name"]), _("A product used in documents is archived, not deleted."), go,
                    yes=_("Remove"), danger=True)

    def restore(r):
        core.restore_item(db, r["id"])
        app.refresh()

    def draw():
        rows = core.items(db, tab if tab != "archived" else "", app.state.get("products_q", ""), tab != "archived")
        if tab == "archived":
            rows = [r for r in rows if not r["active"]]

        def one(r):
            tail = [stock_pill(app, r)] if r["stocked"] else []
            tail.append(amount(P, cur.fmt_price(r["price"])))
            tail.append(icon_btn(P, ft.Icons.UNARCHIVE_ROUNDED, lambda e: restore(r), _("Restore")) if not r["active"] else
                        icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: remove(r), _("Remove")))
            icon = ft.Icons.INVENTORY_2_ROUNDED if r["type"] == core.PRODUCT else ft.Icons.HANDYMAN_ROUNDED
            return line(P, r["name"], " · ".join(x for x in (r["sku"], r["unit"]) if x),
                        ft.Icon(icon, size=20, color=P.muted), tail, lambda e: item_form(app, r))
        host.content = listing(app, [lambda r=r: one(r) for r in rows], card(P, empty(
            P, ft.Icons.INVENTORY_2_ROUNDED, _("No products or services here"),
            _("Add what you sell once, then pick it on quotes and invoices.")), hover=False), key="products")

    draw()
    add = primary_btn(P, _("New product or service"), lambda e: item_form(app, type_=core.SERVICE if tab == core.SERVICE
                                                                          else core.PRODUCT), ft.Icons.ADD_ROUNDED)
    return app.scaffold(app.header(_("Products"), actions=[add]), [
        bar, ft.Row([search_box(app, "products_q", _("Search by name or reference"), draw)]), host])
