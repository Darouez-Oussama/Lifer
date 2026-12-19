"""Stock: what is on the shelves, what it is worth, its movements, counts and corrections."""
from __future__ import annotations

from datetime import date

import flet as ft

from ...business import core, docs, money
from ...i18n import N_, _
from ..components import card, empty, field, ghost_btn, muted, pill, primary_btn, segmented
from .common import (amount, date_pick, form, iso, line, listing, need, number, read_price, read_scaled, table)

REASONS = {"opening": N_("Stock at the start"), "count": N_("Stock count"), "loss": N_("Lost or damaged"),
           "own_use": N_("Taken by the owner"), "other": N_("Other change")}


def stock_pill(app, r) -> ft.Control:
    P = app.P
    q = r["on_hand"] or 0
    low = r["reorder_qty"] and q <= r["reorder_qty"]
    return pill(P, _("{0} in stock", f"{money.LTR}{money.fmt_qty(q)} {r['unit']}".strip()), P.bad if q < 0 else P.warn if low else P.good)


def change_form(app, item) -> None:
    """Count the shelf, add what was there at the start, or take something off."""
    P, db = app.P, app.db
    cur = core.currency(db)
    has = db.scalar("SELECT 1 FROM biz_stock_moves WHERE item_id=? LIMIT 1", (item["id"],))
    st = {"day": date.today(), "why": "count" if has else "opening"}
    qty = number(P, "", "", autofocus=True)
    cost = number(P, _("What one cost you ({0})", cur.code), cur.plain_price(item["cost"]))
    note, help_ = field(P, _("Note"), ""), muted(P, "", 12.5)

    def show():
        why = st["why"]
        qty.label = {"count": _("How many are there now"), "opening": _("How many you had")}.get(why, _("How many were taken off"))
        cost.visible = why == "opening"
        help_.value = {"count": _("Lifer says {0}. The difference is recorded.", money.fmt_qty(item["on_hand"] or 0)),
                       "opening": _("What you owned before using Lifer."),
                       "loss": _("The value becomes an expense."),
                       "own_use": _("The value counts as money taken by the owner.")}[why]

    def pick(e):
        st["why"] = next(iter(e.control.selected))
        show()
        app.update()
    show()

    def save():
        q = need(read_scaled(qty, money.QTY, None))
        if q < 0:
            raise ValueError(_("Not a valid number"))
        if st["why"] == "count":
            return _("Saved") if docs.count_stock(db, item["id"], q, st["day"], note.value or "") else _("The count matches.")
        docs.adjust_stock(db, item["id"], q if st["why"] == "opening" else -q, st["why"], st["day"], note.value or "",
                          read_price(app, cost) if st["why"] == "opening" else None)
    form(app, item["name"], [segmented(P, [("count", _("Count")), ("loss", _("Loss")), ("own_use", _("Own use")),
                                           ("opening", _("Start"))], st["why"], pick), qty, cost, help_,
                             ft.Row([date_pick(app, _("Date"), st, "day")]), note], save, icon=ft.Icons.INVENTORY_ROUNDED)


def item_dialog(app, item_id: int) -> None:
    """The movements of a product, with the running quantity."""
    P, db = app.P, app.db
    cur, item = core.currency(db), core.item(db, item_id)
    moves = db.q("SELECT * FROM biz_stock_moves WHERE item_id=? ORDER BY date, at", (item_id,))
    run, rows = 0, []
    for m in moves:
        run += m["qty"]
        text = _(REASONS.get(m["ref"], "Other change")) if m["source"] == "adjustment" else \
            f"{_(docs.KIND_NAMES[m['source']])} {m['ref']}"
        rows.append((m, [ft.Column([ft.Text(text, size=13, color=P.text), muted(P, iso(m["date"]), 11.5)], spacing=0, tight=True),
                         money.LTR + ("+" if m["qty"] > 0 else "") + money.fmt_qty(m["qty"]), money.fmt_qty(run)]))
    rows = rows[-200:][::-1]
    qty, value = item["on_hand"] or 0, item["stock_value"] or 0
    body: list[ft.Control] = [ft.Row([stock_pill(app, item), muted(P, _("Worth {0}", cur.fmt(value)) + (
        " · " + _("{0} each on average", cur.fmt(round(value * 1000 / qty))) if qty > 0 else ""), 13)], spacing=10, wrap=True)]
    if item["reorder_qty"]:
        body.append(muted(P, _("Alert at {0} or below", money.fmt_qty(item["reorder_qty"])), 12.5))

    def go(i):
        m = rows[i][0]
        if m["source"] != "adjustment":
            from .documents import open_doc
            app.close_dialog()
            open_doc(app, m["source_id"])

    def change(e):
        app.close_dialog()
        change_form(app, item)
    body.append(table(P, [_("Movement"), _("Quantity"), _("Left")], [r for _m, r in rows], [None, 80, 80], on_click=go) if rows else
                muted(P, _("No movements yet. Supplier bills add stock and invoices take it off."), 13))
    app.dialog(item["name"], ft.Column(body, spacing=10, tight=True), [
        ft.TextButton(_("Close"), on_click=app.close_dialog),
        primary_btn(P, _("Count or correct"), change, ft.Icons.INVENTORY_ROUNDED)], icon=ft.Icons.INVENTORY_2_ROUNDED, width=560)


def order_low(app, rows: list) -> None:
    """A purchase order with everything that has to be bought again."""
    from .documents import edit_state, _typed
    cur = core.currency(app.db)
    lines = []
    for r in rows:
        ln = docs.line_from_item(app.db, r["id"], docs.ORDER)
        ln["qty"] = max(1000, 2 * r["reorder_qty"] - (r["on_hand"] or 0))     # back to twice the alert level
        lines.append(_typed(ln, cur))
    edit_state(app, {"kind": docs.ORDER, "doc_id": None, "contact_id": None, "day": date.today(), "due": None, "ref": "",
                     "note": "", "source_id": None, "lines": lines})


def low(rows: list) -> list:
    return [r for r in rows if r["stocked"] and r["reorder_qty"] and (r["on_hand"] or 0) <= r["reorder_qty"]]


def body(app, query: str) -> ft.Control:
    """The Stock tab of the Products screen."""
    P, db = app.P, app.db
    cur = core.currency(db)
    rows = [r for r in core.items(db, core.PRODUCT, query) if r["stocked"]]
    need_ = low(rows)
    rows.sort(key=lambda r: r not in need_)

    def one(r):
        return line(P, r["name"], " · ".join(x for x in (r["sku"], _("to buy again") if r in need_ else "") if x),
                    ft.Icon(ft.Icons.INVENTORY_2_ROUNDED, size=20, color=P.warn if r in need_ else P.muted),
                    [stock_pill(app, r), amount(P, cur.fmt(r["stock_value"] or 0, not app.mobile))],
                    lambda e: item_dialog(app, r["id"]))
    if not rows:
        return card(P, empty(P, ft.Icons.INVENTORY_ROUNDED, _("No stock to show"), _(
            "Switch on “Track the stock” on a product: supplier bills then add to it and invoices take from it.")), hover=False)
    top = [ft.Container(muted(P, _("Your stock is worth {0}", cur.fmt(sum(r["stock_value"] or 0 for r in rows))), 13.5), expand=True)]
    if need_:
        top.append(ghost_btn(P, _("Order what is low ({0})", len(need_)), lambda e: order_low(app, need_),
                             ft.Icons.SHOPPING_CART_ROUNDED))
    return ft.Column([ft.Row(top), listing(app, [lambda r=r: one(r) for r in rows], ft.Container(), key="stock")], spacing=12)
