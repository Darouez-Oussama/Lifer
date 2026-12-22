"""One record of the books (payment, expense, transfer, entry…): what it did, and how to cancel it."""
from __future__ import annotations

import flet as ft

from ...business import core, docs, ledger
from ...i18n import N_, _
from ..components import muted, primary_btn
from .common import amount, attempt, iso, line, table

SOURCES = {"payment": N_("Payment"), "expense": N_("Expense"), "transfer": N_("Transfer"), "entry": N_("Entry"),
           "adjustment": N_("Stock change"), "writeoff": N_("Amount given up"), "payroll": N_("Payroll"), **docs.KIND_NAMES}


def memo(r) -> str:
    """What a journal row is about: its text, or the kind of record."""
    return (r["memo"] or "").splitlines()[0] if r["memo"] else _(SOURCES[r["source"]])


def open_record(app, source: str, source_id: int) -> None:
    from .documents import open_doc
    P, db = app.P, app.db
    if source in docs.KIND_NAMES:
        if app.top_dialog() is not None:
            app.close_dialog()
        open_doc(app, source_id)
        return
    cur = core.currency(db)
    rows = db.q("SELECT j.*, a.name AS name, c.name AS contact, k.name AS cash FROM biz_journal j LEFT JOIN biz_accounts a ON "
                "a.code=j.account LEFT JOIN biz_contacts c ON c.id=j.contact_id LEFT JOIN biz_cash_accounts k ON k.id=j.cash_id "
                "WHERE j.source=? AND j.source_id=? ORDER BY j.amount DESC", (source, source_id))
    if not rows:
        return
    first = rows[0]
    head = [iso(first["date"])] + ([first["contact"]] if first["contact"] else []) + ([first["memo"]] if first["memo"] else [])
    body = [muted(P, " · ".join(head), 13),
            table(P, [_("Account"), _("Debit"), _("Credit")], [[
                r["cash"] or (core.account_name(r) if r["name"] else r["account"]), cur.fmt(r["amount"], False) if r["amount"] > 0
                else "", cur.fmt(-r["amount"], False) if r["amount"] < 0 else ""] for r in rows], [None, 110, 110])]
    buttons = [ft.TextButton(_("Close"), on_click=app.close_dialog)]
    if source == "payment":
        for s in db.q("SELECT a.amount, d.kind, d.number, d.id FROM biz_allocations a JOIN biz_docs d ON d.id=coalesce(a.doc_id, "
                      "a.credit_id) WHERE a.payment_id=?", (source_id,)):
            body.append(line(P, f"{_(docs.KIND_NAMES[s['kind']])} {s['number']}", trailing=[amount(P, cur.fmt(s["amount"]))],
                             on_click=lambda e, i=s["id"]: open_record(app, "invoice", i)))
    if source in ("payment", "expense", "transfer", "entry"):
        if ledger.is_reversed(db, source, source_id):
            body.append(muted(P, _("This record was cancelled by an opposite one."), 12.5))
        else:
            def cancel(e):
                def go():
                    app.close_dialog()
                    attempt(app, lambda: docs.reverse_payment(db, source_id) if source == "payment" else
                            ledger.reverse(db, source, source_id), _("Cancelled with an opposite record"))
                app.confirm(_("Cancel this record?"), _("An opposite record dated today is added. Both stay in the books."), go,
                            yes=_("Cancel the record"), danger=True)
            buttons.insert(0, ft.TextButton(_("Cancel the record"), icon=ft.Icons.UNDO_ROUNDED, on_click=cancel))
    app.dialog(_(SOURCES[source]), ft.Column(body, spacing=10, tight=True), buttons, icon=ft.Icons.RECEIPT_LONG_ROUNDED, width=560)


def payments_body(app, side: str) -> list[ft.Control]:
    """Money received from customers, or paid to suppliers."""
    from ..components import card, empty
    from .common import listing
    from .documents import pay_form
    P, db = app.P, app.db
    cur = core.currency(db)

    def one(p):
        left = docs.payment_left(db, p["id"]) if not p["reversed"] and p["amount"] > 0 else 0
        sub = [iso(p["date"]), p["cash"], p["method"], p["ref"]]
        if left > 0:
            sub.append(_("{0} not used yet", cur.fmt(left)))
        return line(P, p["contact"] or _("No contact"), " · ".join(x for x in sub if x),
                    trailing=[amount(P, cur.fmt(p["amount"]), P.bad if p["amount"] < 0 else None)],
                    on_click=lambda e: open_record(app, "payment", p["id"]), faded=bool(p["reversed"] or p["reverses_id"]))
    rows = docs.payments(db, side)
    return [listing(app, [lambda p=p: one(p) for p in rows], card(P, empty(
        P, ft.Icons.PAYMENTS_ROUNDED, _("No payments yet"), _("Record a payment from an invoice, or here for several at once.")
        if side == "customer" else _("Record a payment from a bill, or here for several at once."), primary_btn(
            P, _("Record a payment"), lambda e: pay_form(app, side), ft.Icons.ADD_ROUNDED)), hover=False), key=f"pay_{side}")]


