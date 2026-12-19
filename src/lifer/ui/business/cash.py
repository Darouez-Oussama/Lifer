"""Cash boxes and bank accounts: balances, movements, transfers, and ticking off the bank statement."""
from __future__ import annotations

from datetime import date

import flet as ft

from ...business import core, ledger, money
from ...i18n import _
from ..components import card, dropdown, empty, field, ghost_btn, icon_box, icon_btn, muted, primary_btn, section, segmented
from .common import (W7, amount, attempt, cash_picker, date_pick, form, iso, line, listing, number, pair, read_money)
from .records import memo, open_record


def account_form(app, row=None) -> None:
    P = app.P
    st = {"kind": row["kind"] if row else "bank"}
    name = field(P, _("Name"), row["name"] if row else "", autofocus=True)
    form(app, _("Edit account") if row else _("New cash or bank account"), [
        segmented(P, [("bank", _("Bank")), ("cash", _("Cash"))], st["kind"],
                  lambda e: st.update(kind=next(iter(e.control.selected)))), name],
         lambda: core.save_cash_account(app.db, name.value, st["kind"], row["id"] if row else None) and None, width=420,
         icon=ft.Icons.ACCOUNT_BALANCE_ROUNDED)


def transfer_form(app) -> None:
    P, db = app.P, app.db
    rows = core.cash_accounts(db)
    if len(rows) < 2:
        app.toast(_("A transfer needs two accounts. Add another one first."), "info")
        return
    st = {"day": date.today()}
    a = cash_picker(app, rows[0]["id"], _("From"))
    b = cash_picker(app, rows[1]["id"], _("To"))
    amt, note = number(P, _("Amount ({0})", core.currency(db).code), "", autofocus=True), field(P, _("Note"), "")
    form(app, _("Transfer between your accounts"), [pair(a, b), amt, ft.Row([date_pick(app, _("Date"), st, "day")]), note],
         lambda: ledger.transfer(db, int(a.value), int(b.value), read_money(app, amt), st["day"], note.value or "") and None,
         icon=ft.Icons.SWAP_HORIZ_ROUNDED)


def other_form(app, into: bool = True) -> None:
    """Money that is neither a customer payment nor an expense."""
    P, db = app.P, app.db
    st = {"day": date.today(), "in": into}
    ins = [(core.CAPITAL, _("The owner puts money in")), (core.OPENING, _("Balance before Lifer")),
           (core.OTHER_INCOME, _("Other income")), ("2400", _("A loan I received")), (core.TAX_OUT, _("A tax refund"))]
    outs = [(core.DRAWINGS, _("The owner takes money out")), ("2400", _("A loan I pay back")), (core.TAX_OUT, _("Tax paid")),
            (core.OPENING, _("Overdraft before Lifer"))]
    why = dropdown(P, _("Reason"), ins if into else outs, (ins if into else outs)[0][0])
    cash, amt = cash_picker(app), number(P, _("Amount ({0})", core.currency(db).code), "", autofocus=True)
    note = field(P, _("Note"), "")

    def flip(e):
        st["in"] = next(iter(e.control.selected)) == "in"
        rows = ins if st["in"] else outs
        why.options, why.value = [ft.DropdownOption(key=k, text=t) for k, t in rows], rows[0][0]
        app.update()

    def save():
        a = ledger._positive(read_money(app, amt))
        kind = {core.CAPITAL: "owner", core.DRAWINGS: "owner", core.OPENING: "opening"}.get(why.value, "manual")
        ledger.move_cash(db, int(cash.value or 0), a if st["in"] else -a, why.value, note.value or "", st["day"], kind)
    form(app, _("Other money in or out"), [
        segmented(P, [("in", _("Money in")), ("out", _("Money out"))], "in" if into else "out", flip), why, pair(amt, cash),
        ft.Row([date_pick(app, _("Date"), st, "day")]), note], save, icon=ft.Icons.PAYMENTS_ROUNDED)


def view(app) -> ft.Control:
    P, db = app.P, app.db
    cur = core.currency(db)
    accounts = core.cash_accounts(db)
    known = {a["id"] for a in accounts}
    chosen = app.state.get("cash_id")
    if chosen not in known:
        chosen = accounts[0]["id"] if accounts else None

    def pick(i):
        app.state["cash_id"] = i
        app.refresh(animate=True)

    def tile(a):
        on = a["id"] == chosen
        icon = ft.Icons.ACCOUNT_BALANCE_ROUNDED if a["kind"] == "bank" else ft.Icons.POINT_OF_SALE_ROUNDED
        c = card(P, ft.Row([icon_box(P, icon, P.accent), ft.Column([
            muted(P, a["name"], 12.5, max_lines=1), ft.Text(cur.fmt(a["balance"]), size=18, weight=W7, color=P.bad if
                                                            a["balance"] < 0 else P.text)], spacing=1, tight=True, expand=True)],
            spacing=12), on_click=lambda e: pick(a["id"]), padding=14, col={"xs": 12, "sm": 6, "lg": 4})
        c.border = ft.Border.all(1.5, P.accent) if on else c.border
        return c

    body: list[ft.Control] = []
    if accounts:
        body.append(ft.ResponsiveRow([tile(a) for a in accounts], spacing=12, run_spacing=12))
        a = next(x for x in accounts if x["id"] == chosen)
        moves = ledger.cash_moves(db, chosen)
        found = sum(m["amount"] for m in moves if m["cleared"])
        seen = ft.Text(cur.fmt(found), size=14, weight=W7, color=P.text)

        def tick(m):
            def h(e):
                ledger.set_cleared(db, m["source"], m["source_id"], chosen, bool(e.control.value))
                seen.value = cur.fmt(ledger.cleared_balance(db, chosen))
                app.update()
            return h

        def one(m):
            sub = " · ".join(x for x in (iso(m["date"]), m["contact"]) if x)
            lead = ft.Checkbox(value=bool(m["cleared"]), on_change=tick(m), tooltip=_("Found on the bank statement")) if \
                a["kind"] == "bank" else None
            return line(P, memo(m), sub, lead, [amount(P, (money.LTR + "+" if m["amount"] > 0 else "") + cur.fmt(m["amount"]),
                                                       P.good if m["amount"] > 0 else None)],
                        lambda e: open_record(app, m["source"], m["source_id"]))

        def archive(e):
            attempt(app, lambda: core.set_cash_active(db, chosen, False), _("Archived"))
        body.append(section(P, _("Movements of {0}", a["name"]), action=ft.Row([
            icon_btn(P, ft.Icons.EDIT_ROUNDED, lambda e: account_form(app, a), _("Edit")),
            icon_btn(P, ft.Icons.ARCHIVE_OUTLINED, archive, _("Archive"))], spacing=0, tight=True)))
        if a["kind"] == "bank" and moves:
            body.append(card(P, ft.Row([ft.Column([
                ft.Row([muted(P, _("Ticked so far"), 13), seen], spacing=8, tight=True),
                muted(P, _("Tick each movement you see on your bank statement. When the total equals the statement's balance, "
                           "everything matches; what stays unticked has not reached the bank, or is a mistake."), 12)],
                spacing=4, tight=True, expand=True)]), hover=False, padding=14))
        body.append(listing(app, [lambda m=m: one(m) for m in moves], card(P, empty(
            P, ft.Icons.SWAP_VERT_ROUNDED, _("No movements yet"), _("Payments, expenses and transfers will appear here.")),
            hover=False), key=f"cash{chosen}"))
    else:
        body.append(card(P, empty(P, ft.Icons.ACCOUNT_BALANCE_ROUNDED, _("No cash or bank account"),
                                  _("Add the places where your business keeps its money."),
                                  primary_btn(P, _("New account"), lambda e: account_form(app), ft.Icons.ADD_ROUNDED)), hover=False))
    off = [x for x in core.cash_accounts(db, active=False) if not x["active"]]
    if off:
        body.append(card(P, ft.Column([section(P, _("Archived"))] + [line(P, x["name"], trailing=[icon_btn(
            P, ft.Icons.UNARCHIVE_ROUNDED, lambda e, i=x["id"]: attempt(app, lambda: core.set_cash_active(db, i, True)),
            _("Restore"))]) for x in off], spacing=4), hover=False))
    return app.scaffold(app.header(_("Cash and bank"), _("In total: {0}", cur.fmt(sum(x["balance"] for x in accounts))), actions=[
        ghost_btn(P, _("New account"), lambda e: account_form(app), ft.Icons.ADD_ROUNDED),
        ghost_btn(P, _("Transfer"), lambda e: transfer_form(app), ft.Icons.SWAP_HORIZ_ROUNDED),
        primary_btn(P, _("Other money in or out"), lambda e: other_form(app), ft.Icons.ADD_ROUNDED)]), body)
