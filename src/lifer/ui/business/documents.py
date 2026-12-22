"""Quotes, invoices, orders, bills and credit notes: the list, the editor, and one document with its payments.

app.state["doc"] holds the open document: {"mode": "view", "id"} or {"mode": "edit", ...the text typed so far}. The
editor keeps everything in that dict, so a refresh (or a sync in the background) never loses what was typed."""
from __future__ import annotations

from datetime import date
from typing import Optional

import flet as ft

from ...business import core, docs, money, pdf
from ...business.docs import (ACCEPTED, BILL, BOOKED, BUY_KINDS, CANCELLED, CREDIT, DECLINED, DRAFT, INVOICE, ISSUED, NEXT,
                              ORDER, QUOTE, REFUND)
from ...db import s2d
from ...i18n import _
from ..components import banner, card, dropdown, empty, field, ghost_btn, icon_btn, muted, pill, primary_btn, section
from .common import (W7, amount, attempt, cash_picker, contact_picker, date_pick, explain, form, iso, line, listing, number,
                     pair, read_money, save_file, search_box, table, tax_picker)
from .contacts import contact_form
from .products import item_form

STATE_COLORS = {"paid": "good", "accepted": "good", "used": "good", "late": "bad", "declined": "bad", "part": "warn"}
NEW_TEXTS = {QUOTE: lambda: _("New quote"), INVOICE: lambda: _("New invoice"), CREDIT: lambda: _("New credit note"),
             ORDER: lambda: _("New purchase order"), BILL: lambda: _("New supplier bill"),
             REFUND: lambda: _("New supplier refund")}
CONVERT_TEXTS = {QUOTE: lambda: _("Create the invoice"), ORDER: lambda: _("Create the bill"),
                 INVOICE: lambda: _("Create a credit note"), BILL: lambda: _("Record a refund")}


def route_of(kind: str) -> str:
    return "purchases" if kind in BUY_KINDS else "sales"


def open_doc(app, doc_id: int) -> None:
    d = docs.doc(app.db, doc_id)
    if d is None:
        app.toast(_("This document no longer exists."), "warn")
        return
    app.state["doc"] = {"mode": "view", "id": doc_id, "fresh": True}
    app.navigate(route_of(d["kind"]))


def close(app, e=None) -> None:
    app.state.pop("doc", None)
    app.refresh(animate=True)


def state_pill(P, r) -> ft.Control:
    color = {"good": P.good, "bad": P.bad, "warn": P.warn}.get(STATE_COLORS.get(r.state), P.muted if r.state == "draft" else
                                                              P.accent)
    return pill(P, _(docs.STATE_NAMES[r.state]), color)


def doc_line(app, r: docs.Row, with_contact: bool = True) -> ft.Control:
    P, cur = app.P, core.currency(app.db)
    name = r.number or _("Draft")
    sub = [name if with_contact else None, iso(r.date)]
    if r.state in ("open", "part", "late") and r.due:
        sub.append(_("due {0}", iso(r.due)))
    if r.ref:
        sub.append(r.ref)
    tail = [state_pill(P, r)]
    if r.state in ("part", "late") and r.balance != r.total and not app.mobile:
        tail.append(muted(P, _("{0} left", cur.fmt(r.balance)), 12))
    tail.append(amount(P, cur.fmt(r.total, not app.mobile)))
    return line(P, r.contact if with_contact else f"{_(docs.KIND_NAMES[r.kind])} {name}", " · ".join(x for x in sub if x),
                trailing=tail, on_click=lambda e: open_doc(app, r.id), faded=r.status in (DECLINED, CANCELLED))


def list_body(app, kind: str) -> list[ft.Control]:
    """The search box and the list of one kind of document."""
    P, db = app.P, app.db
    host = ft.Container()
    texts = {QUOTE: _("Send a price first, then turn it into an invoice in one click."),
             INVOICE: _("Create an invoice, send the PDF and follow who has paid."),
             CREDIT: _("Open an invoice and choose “Create a credit note” to lower its price or take goods back."),
             ORDER: _("Write down what you order, then turn it into a bill when it arrives."),
             BILL: _("Record what suppliers charge you: it adds the goods to your stock."),
             REFUND: _("Open a bill and choose “Record a refund” to send goods back or record a lower price.")}

    def draw():
        rows = docs.listing(db, kind, query=app.state.get(f"q_{kind}", ""))
        host.content = listing(app, [lambda r=r: doc_line(app, r) for r in rows], card(P, empty(
            P, ft.Icons.DESCRIPTION_ROUNDED, _("Nothing here yet"), texts[kind]), hover=False), key=kind)
    draw()
    return [ft.Row([search_box(app, f"q_{kind}", _("Search by number, name or reference"), draw)]), host]


# ---------------------------------------------------------------- editor
def new_doc(app, kind: str, contact_id: Optional[int] = None) -> None:
    today = date.today()
    edit_state(app, {"kind": kind, "doc_id": None, "contact_id": contact_id, "day": today, "due": None, "ref": "", "note": "",
                     "source_id": None, "lines": []})


def edit_state(app, st: dict) -> None:
    st.update(mode="edit", fresh=True)
    if st["kind"] in (INVOICE, BILL) and not st["due"]:
        st["due"] = docs.due_for(app.db, st["contact_id"], st["day"])
        st["due_auto"] = True
    app.state["doc"] = st
    app.navigate(route_of(st["kind"]))


def edit_doc(app, doc_id: int) -> None:
    d = docs.doc(app.db, doc_id)
    cur = core.currency(app.db)
    edit_state(app, {"kind": d["kind"], "doc_id": doc_id, "contact_id": d["contact_id"], "day": s2d(d["date"]),
                     "due": s2d(d["due_date"]), "ref": d["ref"], "note": d["note"], "source_id": d["source_id"],
                     "lines": [_typed(docs.line_dict(r), cur) for r in docs.lines(app.db, doc_id)]})


def _typed(ln: dict, cur) -> dict:
    """A line with its numbers as text, the way they are typed."""
    return {**ln, "t_qty": money.fmt_qty(ln["qty"]), "t_price": cur.plain_price(ln["price"]),
            "t_disc": money.plain(ln["discount"], money.RATE) if ln["discount"] else ""}


def _parsed(ln: dict, cur) -> Optional[dict]:
    """The line with its numbers read back, or None when one is unreadable."""
    q, p = money.parse(ln["t_qty"], money.QTY), cur.parse_price(ln["t_price"] or "0")
    d = money.parse(ln["t_disc"] or "0", money.RATE)
    if q is None or p is None or d is None or not 0 <= d <= 100_000:
        return None
    return {**{k: v for k, v in ln.items() if not k.startswith("t_")}, "qty": q, "price": p, "discount": d}


def _same_content(app, st: dict) -> bool:
    """Nothing typed yet, or nothing changed since the draft was opened."""
    if st["doc_id"] is None:
        return not st["lines"] and not st["ref"] and not st["note"]
    d, cur = docs.doc(app.db, st["doc_id"]), core.currency(app.db)
    return d is not None and (st["contact_id"], st["day"], st["ref"], st["note"]) == (
        d["contact_id"], s2d(d["date"]), d["ref"], d["note"]) and st["due"] == s2d(d["due_date"]) and st["lines"] == [
        _typed(docs.line_dict(r), cur) for r in docs.lines(app.db, st["doc_id"])]


def editor(app, st: dict) -> ft.Control:
    P, db = app.P, app.db
    cur, kind = core.currency(db), st["kind"]
    role = docs.side_of(kind)
    sums = ft.Column(spacing=4, tight=True, horizontal_alignment=ft.CrossAxisAlignment.END)
    boxes: list[ft.Text] = []

    def recount():
        rows = [_parsed(ln, cur) for ln in st["lines"]]
        good = [r for r in rows if r is not None]
        t, computed = docs.totals(db, good)
        it = iter(computed)
        for box, r in zip(boxes, rows):
            box.value = "—" if r is None else cur.fmt(next(it).net, False)
        parts = [(_("Net"), t.net)] + [(tx.name, a) for tx, _b, a in t.taxes]
        sums.controls = [ft.Row([muted(P, n, 13), ft.Container(amount(P, cur.fmt(v), size=13, weight=None), width=150,
                                                               alignment=ft.Alignment.CENTER_RIGHT)], spacing=12, tight=True)
                         for n, v in parts] + [ft.Row([ft.Text(_("Total"), size=15, weight=W7, color=P.text), ft.Container(
                             amount(P, cur.fmt(t.total), size=17, weight=W7), width=150, alignment=ft.Alignment.CENTER_RIGHT)],
                                                      spacing=12, tight=True)]

    def typed(target: dict, key: str, live: bool = False):
        def h(e):
            target[key] = e.control.value or ""
            if live:
                recount()
                app.update()
        return h

    def redraw():
        app.refresh()

    def set_contact(cid):
        st["contact_id"] = cid
        if st.get("due_auto") and kind in (INVOICE, BILL):
            st["due"] = docs.due_for(db, cid, st["day"])
        redraw()

    def set_day(d):
        st["day"] = d
        if st["due"] and (st.get("due_auto") or st["due"] < d):
            st["due"] = docs.due_for(db, st["contact_id"], d)
        redraw()

    def set_due(d):
        st["due"], st["due_auto"] = d, False

    def add_item(iid):
        st["lines"].append(_typed(docs.line_from_item(db, iid, kind), cur))
        redraw()

    def add_free():
        st["lines"].append(_typed({"item_id": None, "description": "", "qty": 1000, "unit": "", "price": 0, "discount": 0,
                                   "tax_ids": [t.id for t in core.taxes(db)[:1]], "source_line_id": None,
                                   "account": core.OTHER_COSTS if kind in BUY_KINDS else "", "restock": 1}, cur))
        redraw()

    def line_card(i: int, ln: dict) -> ft.Control:
        box = amount(P, "", size=15)
        boxes.append(box)
        drop = icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: (st["lines"].remove(ln), redraw()), _("Remove"))
        desc = field(P, _("Description"), ln["description"], multiline=True, min_lines=1, max_lines=4, expand=True,
                     on_change=typed(ln, "description"))
        nums = [number(P, _("Quantity"), ln["t_qty"], on_change=typed(ln, "t_qty", True)),
                field(P, _("Unit"), ln["unit"], on_change=typed(ln, "unit")),
                number(P, _("Unit price"), ln["t_price"], on_change=typed(ln, "t_price", True)),
                number(P, _("Discount %"), ln["t_disc"], on_change=typed(ln, "t_disc", True))]
        grid = ft.ResponsiveRow([ft.Container(c, col={"xs": 6, "md": 3}) for c in nums], spacing=8, run_spacing=8)
        rows = [ft.Row([desc, drop], spacing=4, vertical_alignment=ft.CrossAxisAlignment.START), grid]
        if kind in BUY_KINDS and not ln["item_id"] and not ln["source_line_id"]:
            accs = [(a["code"], core.account_name(a)) for a in core.accounts(db, core.COSTS) if a["code"] not in (
                core.COST_OF_SALES, core.STOCK_DIFF)] + [(a["code"], core.account_name(a)) for a in core.accounts(
                    db, core.ASSETS) if not a["system"]]

            def pick_account(e):
                ln["account"] = e.control.value
            rows.append(ft.Row([dropdown(P, _("What it is for"), accs, ln["account"] or core.OTHER_COSTS, pick_account,
                                         expand=True)]))
        it = core.item(db, ln["item_id"]) if kind in (CREDIT, REFUND) and ln["item_id"] else None
        if it is not None and it["stocked"]:
            def restock(e):
                ln["restock"] = int(bool(e.control.value))
            rows.append(ft.Switch(
                label=_("The goods come back into stock") if kind == CREDIT else _("The goods go back to the supplier"),
                tooltip=_("Turn off when only the price changes and the goods stay where they are."),
                value=bool(ln.get("restock", 1)), active_color=P.accent, on_change=restock))
        rows.append(ft.Row([ft.Container(tax_picker(app, ln["tax_ids"], recount), expand=True), box],
                           vertical_alignment=ft.CrossAxisAlignment.CENTER))
        return ft.Container(ft.Column(rows, spacing=8), padding=12, border_radius=12, border=ft.Border.all(1, P.border))

    def store() -> int:
        rows = [_parsed(ln, cur) for ln in st["lines"]]
        if any(r is None for r in rows):
            raise ValueError(_("Check the numbers: one of them can't be read."))
        st["doc_id"] = docs.save_draft(db, kind, rows, doc_id=st["doc_id"], contact_id=st["contact_id"], day=st["day"],
                                       due=st["due"], ref=st["ref"], note=st["note"], source_id=st["source_id"])
        return st["doc_id"]

    def save(issue: bool):
        def h(e):
            try:
                did = store()
            except Exception as ex:  # noqa: BLE001
                app.toast(explain(ex), "bad")
                return
            app.state["doc"] = {"mode": "view", "id": did}
            app.refresh(animate=True)
            if issue:
                ask_issue(app, did)
            else:
                app.toast(_("Draft saved"), "good")
        return h

    def leave(e):
        def go():
            if st["doc_id"]:
                app.state["doc"] = {"mode": "view", "id": st["doc_id"]}
                app.refresh(animate=True)
            else:
                close(app)
        if _same_content(app, st):
            go()
        else:
            app.confirm(_("Leave without saving?"), _("What you typed in this document will be lost."), go, yes=_("Discard"),
                        danger=True)

    who = contact_picker(app, role, st["contact_id"], lambda e: set_contact(int(e.control.value) if e.control.value else None))
    top = [ft.Row([who, icon_btn(P, ft.Icons.PERSON_ADD_ROUNDED, lambda e: contact_form(app, role=role, on_saved=set_contact),
                                 _("New contact"))], spacing=4)]
    days = [date_pick(app, _("Date"), st, "day", after=set_day)]
    if kind in (INVOICE, BILL):
        days.append(date_pick(app, _("To pay before"), st, "due", after=set_due))
    elif kind == QUOTE:
        days.append(date_pick(app, _("Valid until"), st, "due", after=set_due))
    top.append(ft.Row(days, spacing=10))
    top.append(field(P, _("Supplier's number") if kind in (BILL, REFUND) else _("Their reference"), st["ref"],
                     on_change=typed(st, "ref")))
    body = [card(P, ft.Column(top, spacing=12, horizontal_alignment=ft.CrossAxisAlignment.STRETCH), hover=False)]
    rows = [line_card(i, ln) for i, ln in enumerate(st["lines"])]
    adders = ft.Row([primary_btn(P, _("Add from products"), lambda e: pick_item(app, kind, add_item), ft.Icons.ADD_ROUNDED),
                     ghost_btn(P, _("Add another line"), lambda e: add_free(), ft.Icons.EDIT_NOTE_ROUNDED)], spacing=8, wrap=True)
    recount()
    body.append(card(P, ft.Column([section(P, _("Lines"), icon=ft.Icons.LIST_ALT_ROUNDED)] + (rows or [
        muted(P, _("Add what you sell.") if role == "customer" else _("Add what you buy."), 13)]) + [
        adders, ft.Row([sums], alignment=ft.MainAxisAlignment.END)], spacing=12), hover=False))
    body.append(card(P, ft.Row([field(P, _("Note on the document"), st["note"], multiline=True, min_lines=2, max_lines=6,
                                      on_change=typed(st, "note"), expand=True)]), hover=False))
    head = docs.title(docs.doc(db, st["doc_id"])) if st["doc_id"] and docs.doc(db, st["doc_id"]) else NEW_TEXTS[kind]()
    return app.scaffold(app.header(head, actions=[
        ghost_btn(P, _("Save draft"), save(False), ft.Icons.SAVE_OUTLINED),
        primary_btn(P, _("Issue"), save(True), ft.Icons.CHECK_ROUNDED)], back=leave), body)


def pick_item(app, kind: str, on_pick) -> None:
    """Choose a product, or create it on the spot."""
    P, db = app.P, app.db
    cur = core.currency(db)
    host = ft.Column(spacing=2, tight=True)
    st = {"q": ""}

    def chosen(iid):
        app.close_dialog()
        on_pick(iid)

    def draw():
        rows = core.items(db, query=st["q"])[:30]
        host.controls = [line(P, r["name"], " · ".join(x for x in (
            r["sku"], _("{0} in stock", money.fmt_qty(r["on_hand"])) if r["stocked"] else "") if x),
            trailing=[amount(P, cur.fmt_price(r["cost"] if kind in BUY_KINDS else r["price"]))],
            on_click=lambda e, i=r["id"]: chosen(i)) for r in rows] or [muted(P, _("No product found."), 13)]

    def change(e):
        st["q"] = e.control.value or ""
        draw()
        app.update()

    def create(e):
        app.close_dialog()
        item_form(app, name_text=st["q"], on_saved=on_pick)
    draw()
    box = field(P, _("Search by name or reference"), "", autofocus=True, on_change=change)
    app.dialog(_("Add from products"), ft.Column([box, host], spacing=10, tight=True), [
        ft.TextButton(_("New product or service"), icon=ft.Icons.ADD_ROUNDED, on_click=create),
        ft.TextButton(_("Cancel"), on_click=app.close_dialog)], icon=ft.Icons.INVENTORY_2_ROUNDED, width=560)


# ---------------------------------------------------------------- one document
def ask_issue(app, doc_id: int) -> None:
    d = docs.doc(app.db, doc_id)
    if d["kind"] in BOOKED:
        text = _("It gets its number and goes into the books. After that it can't be changed, only corrected by a credit note.")
        if d["kind"] in BUY_KINDS:
            text = _("It goes into the books and the goods into your stock. After that it can't be changed, only corrected "
                     "by a refund.")
    else:
        text = _("It gets its number. You can reopen it as long as nothing was made from it.")
    app.confirm(_("Issue this document?"), text, lambda: attempt(app, lambda: docs.issue(app.db, doc_id), _("Issued")),
                yes=_("Issue"))


def share_pdf(app, d) -> None:
    try:
        data = pdf.document(app.db, d["id"])
    except Exception as ex:  # noqa: BLE001
        app.toast(_('Export failed: {0}', ex), "bad")
        return
    app.page.run_task(save_file, app, pdf.file_name(d), data, "application/pdf")


def pay_form(app, side: str, contact_id: Optional[int] = None, doc_id: Optional[int] = None) -> None:
    """Money received from a customer or paid to a supplier."""
    P, db = app.P, app.db
    cur = core.currency(db)
    d = docs.doc(db, doc_id) if doc_id else None
    kind = INVOICE if side == "customer" else BILL
    st = {"day": date.today(), "contact": d["contact_id"] if d else contact_id}
    amt = number(P, _("Amount ({0})", cur.code), cur.plain(d["balance"]) if d else "", autofocus=True)
    cash = cash_picker(app)
    method, ref = field(P, _("How (transfer, cheque…)"), ""), field(P, _("Reference"), "")
    note = field(P, _("Note"), "")
    match = ft.Switch(label=_("Pay the oldest invoices first") if side == "customer" else _("Pay the oldest bills first"),
                      value=True, active_color=P.accent)
    who = contact_picker(app, side, contact_id, lambda e: st.update(contact=int(e.control.value) if e.control.value else None))

    def save():
        a = read_money(app, amt)
        if d:
            to = {d["id"]: min(a, docs.doc(db, d["id"])["balance"])}
        else:
            to = docs.spread(db, kind, st["contact"], a) if match.value and st["contact"] else {}
        docs.pay(db, side, int(cash.value or 0), a, contact_id=st["contact"], day=st["day"], docs=to, method=method.value or "",
                 ref=ref.value or "", note=note.value or "")
        return _("Payment recorded")
    form(app, _("Money received") if side == "customer" else _("Payment to a supplier"),
         ([muted(P, f"{docs.title(d)} · {docs.contact_name(db, d)}", 13)] if d else [who]) + [
             pair(amt, cash), ft.Row([date_pick(app, _("Date"), st, "day")]), pair(method, ref), note] +
         ([] if d else [match]) + [muted(P, _("Anything above what is owed is kept as an advance."), 12)],
         save, icon=ft.Icons.PAYMENTS_ROUNDED)


def amount_form(app, title: str, most: int, act, text: str = "", with_cash: bool = False) -> None:
    """Ask for an amount (up to `most`) and a date, then act(amount, day, cash id)."""
    P, cur = app.P, core.currency(app.db)
    st = {"day": date.today()}
    amt = number(P, _("Amount ({0})", cur.code), cur.plain(most), autofocus=True)
    cash = cash_picker(app) if with_cash else None
    form(app, title, ([muted(P, text, 13)] if text else []) + [pair(amt, cash) if cash else amt,
                                                              ft.Row([date_pick(app, _("Date"), st, "day")])],
         lambda: act(read_money(app, amt), st["day"], int(cash.value or 0) if cash else 0) and None,
         icon=ft.Icons.PAYMENTS_ROUNDED, width=440)


def _actions(app, d, r: docs.Row) -> list[ft.Control]:
    """The buttons of a document: what comes next first, the rest in a menu."""
    P, db = app.P, app.db
    did, kind = d["id"], d["kind"]
    main, more = [], []
    item = lambda text, icon, fn: ft.PopupMenuItem(content=text, icon=icon, on_click=lambda e: fn())  # noqa: E731

    def status(s, done=""):
        return lambda: attempt(app, lambda: docs.set_status(db, did, s), done)

    def convert():
        try:
            edit_doc(app, docs.convert(db, did))
        except ValueError as ex:
            app.toast(str(ex), "warn")
    if d["status"] == DRAFT:
        main = [ghost_btn(P, _("Edit"), lambda e: edit_doc(app, did), ft.Icons.EDIT_ROUNDED),
                primary_btn(P, _("Issue"), lambda e: ask_issue(app, did), ft.Icons.CHECK_ROUNDED)]

        def delete():
            def go():
                if attempt(app, lambda: docs.delete_draft(db, did), _("Deleted")):
                    close(app)
            app.confirm(_("Delete this draft?"), _("It has no number yet, so nothing is missing in your books."), go,
                        yes=_("Delete"), danger=True)
        more.append(item(_("Delete"), ft.Icons.DELETE_OUTLINE_ROUNDED, delete))
    else:
        left = docs.progress(db, did) != "all" if kind in NEXT else False
        if kind in (INVOICE, BILL) and d["balance"] > 0:
            main.append(primary_btn(P, _("Record a payment"), lambda e: pay_form(app, docs.side_of(kind), doc_id=did),
                                    ft.Icons.PAYMENTS_ROUNDED))
            more.append(item(_("Give up the rest") if kind == INVOICE else _("Drop a small difference"),
                             ft.Icons.MONEY_OFF_ROUNDED, lambda: amount_form(
                app, _("Give up the rest") if kind == INVOICE else _("Drop a small difference"), d["balance"],
                lambda a, day, _c: docs.write_off(db, did, a, day), _("It becomes a loss in your accounts.") if kind == INVOICE
                else _("It becomes other income in your accounts."))))
        if kind in (QUOTE, ORDER) and d["status"] in (ISSUED, ACCEPTED) and left:
            main.append(primary_btn(P, CONVERT_TEXTS[kind](), lambda e: convert(), ft.Icons.ARROW_FORWARD_ROUNDED))
        if kind in (INVOICE, BILL) and left:
            more.append(item(CONVERT_TEXTS[kind](), ft.Icons.UNDO_ROUNDED, convert))
        if kind in (CREDIT, REFUND) and d["balance"]:
            text = _("Pay the customer back") if kind == CREDIT else _("Money back received")
            main.append(primary_btn(P, text, lambda e: amount_form(
                app, text, d["balance"], lambda a, day, c: docs.pay_back(db, did, c, a, day), with_cash=True),
                                    ft.Icons.PAYMENTS_ROUNDED))
        if kind == QUOTE and d["status"] == ISSUED:
            more += [item(_("Accepted by the customer"), ft.Icons.THUMB_UP_OUTLINED, status(ACCEPTED)),
                     item(_("Declined"), ft.Icons.THUMB_DOWN_OUTLINED, status(DECLINED))]
        if kind == ORDER and d["status"] == ISSUED:
            more.append(item(_("Cancel this order"), ft.Icons.BLOCK_ROUNDED, status(CANCELLED)))
        if kind in (QUOTE, ORDER):
            more.append(item(_("Reopen as a draft"), ft.Icons.EDIT_ROUNDED, status(DRAFT)))
    main.insert(0, ghost_btn(P, "PDF", lambda e: share_pdf(app, d), ft.Icons.PICTURE_AS_PDF_ROUNDED))
    if kind not in (CREDIT, REFUND):
        more.append(item(_("Duplicate"), ft.Icons.COPY_ROUNDED, lambda: edit_doc(app, docs.duplicate(db, did))))
    return main + ([ft.PopupMenuButton(items=more, icon=ft.Icons.MORE_VERT_ROUNDED, icon_color=P.muted,
                                       tooltip=_("More"))] if more else [])


def _settle_card(app, d) -> Optional[ft.Control]:
    """Advances and credits of the contact that could settle this document."""
    P, db = app.P, app.db
    cur, side = core.currency(db), docs.side_of(d["kind"])
    rows = []
    if d["kind"] in (INVOICE, BILL) and (d["balance"] or 0) > 0 and d["contact_id"]:
        for p, left in docs.advances(db, side, d["contact_id"]):
            a = min(left, d["balance"])
            rows.append(line(P, _("Advance of {0}", iso(p["date"])), _("{0} available", cur.fmt(left)), trailing=[ghost_btn(
                P, _("Use {0}", cur.fmt(a)), lambda e, p=p, a=a: attempt(
                    app, lambda: docs.use_advance(db, p["id"], d["id"], a), _("Saved")))]))
        for c in docs.open_docs(db, CREDIT if side == "customer" else REFUND, d["contact_id"]):
            a = min(c["balance"], d["balance"])
            rows.append(line(P, f"{_(docs.KIND_NAMES[c['kind']])} {c['number']}", _("{0} available", cur.fmt(c["balance"])),
                             trailing=[ghost_btn(P, _("Use {0}", cur.fmt(a)), lambda e, c=c, a=a: attempt(
                                 app, lambda: docs.use_credit(db, c["doc_id"], d["id"], a), _("Saved")))]))
    elif d["kind"] in (CREDIT, REFUND) and d["balance"]:
        for i in docs.open_docs(db, INVOICE if side == "customer" else BILL, d["contact_id"])[:20]:
            a = min(i["balance"], d["balance"])
            rows.append(line(P, f"{_(docs.KIND_NAMES[i['kind']])} {i['number']}", _("{0} left to pay", cur.fmt(i["balance"])),
                             trailing=[ghost_btn(P, _("Use {0}", cur.fmt(a)), lambda e, i=i, a=a: attempt(
                                 app, lambda: docs.use_credit(db, d["id"], i["doc_id"], a), _("Saved")))]))
    if not rows:
        return None
    return card(P, ft.Column([section(P, _("Use on an open document") if d["kind"] in (CREDIT, REFUND) else
                                      _("Already available to pay this"), icon=ft.Icons.SAVINGS_ROUNDED)] + rows, spacing=4),
                hover=False)


def _money_card(app, d) -> Optional[ft.Control]:
    """What settled the document, each with its way back."""
    P, db = app.P, app.db
    cur = core.currency(db)
    rows = docs.settlements(db, d["id"])
    if not rows:
        return None
    mine = d["kind"] in (INVOICE, BILL)

    def undo(s):
        def whole():
            docs.reverse_payment(db, s["payment_id"])
        if s["payment_id"]:
            app.confirm(_("Cancel this payment?"), _("An opposite payment dated today is recorded, and its documents are to be "
                                                     "paid again."),
                        lambda: attempt(app, whole, _("Payment cancelled")), yes=_("Cancel the payment"), danger=True)
        else:
            app.confirm(_("Take this back?"), _("The amount is to be paid again."),
                        lambda: attempt(app, lambda: docs.unsettle(db, s["id"]), _("Saved")), yes=_("Take back"), danger=True)

    def one(s):
        if s["payment_id"]:
            text, sub = _("Payment"), " · ".join(x for x in (iso(s["date"]), s["cash"], s["method"]) if x)
        elif s["credit_id"]:
            text = f"{_(docs.KIND_NAMES[CREDIT if d['kind'] in (INVOICE, CREDIT) else REFUND])} {s['credit_number']}" if mine \
                else _("Used on {0}", s["doc_number"])
            sub = iso(s["date"])
        else:
            text, sub = _("Given up") if d["kind"] == INVOICE else _("Difference dropped"), iso(s["date"])
        return line(P, text, sub, trailing=[amount(P, cur.fmt(abs(s["amount"]))), icon_btn(
            P, ft.Icons.UNDO_ROUNDED, lambda e: undo(s), _("Cancel it"))])
    return card(P, ft.Column([section(P, _("Payments") if mine else _("Used"), icon=ft.Icons.PAYMENTS_ROUNDED)] +
                             [one(s) for s in rows], spacing=4), hover=False)


def viewer(app, doc_id: int) -> Optional[ft.Control]:
    P, db = app.P, app.db
    d = docs.doc(db, doc_id)
    if d is None:
        return None
    cur, kind = core.currency(db), d["kind"]
    r = docs.Row(d["id"], kind, d["status"], d["number"], d["date"], d["due_date"], "", d["total"], d["balance"], d["ref"])
    facts = [(_("Date"), iso(d["date"]))]
    if d["due_date"]:
        facts.append((_("Valid until") if kind == QUOTE else _("To pay before"), iso(d["due_date"])))
    if d["ref"]:
        facts.append((_("Supplier's number") if kind in (BILL, REFUND) else _("Their reference"), d["ref"]))
    who = ft.Text(docs.contact_name(db, d), size=17, weight=W7, color=P.text)
    if d["contact_id"]:
        def to_contact(e):
            app.state["contact"] = d["contact_id"]
            app.state["contact_fresh"] = True
            app.navigate("contacts")
        who = ft.Container(who, on_click=to_contact, tooltip=_("Open the contact"))
    top = ft.Column([ft.Row([ft.Container(who, expand=True), state_pill(P, r)]),
                     ft.Row([ft.Column([muted(P, k, 11.5), ft.Text(v, size=13.5, color=P.text)], spacing=1, tight=True)
                             for k, v in facts], spacing=28, wrap=True, run_spacing=8)], spacing=10)
    rows = []
    for ln in docs.lines(db, doc_id):
        qty = f"{money.LTR}{money.fmt_qty(ln['qty'])} {ln['unit']}".strip()
        price = cur.fmt_price(ln["price"]) + (f"  −{money.fmt_rate(ln['discount'])}" if ln["discount"] else "")
        desc = ft.Text(ln["description"], size=13, color=P.text)
        if kind in (CREDIT, REFUND) and not ln["restock"] and ln["item_id"] and (core.item(db, ln["item_id"]) or {"stocked": 0})["stocked"]:
            desc = ft.Column([desc, muted(P, _("Price only: no goods move"), 11.5)], spacing=1, tight=True)
        if app.mobile:
            rows.append([ft.Column([desc, muted(P, f"{qty} × {price}", 12)], spacing=1, tight=True), cur.fmt(ln["net"], False)])
        else:
            rows.append([desc, qty, price, cur.fmt(ln["net"], False)])
    lines_ = table(P, [_("Description"), _("Net")] if app.mobile else
                   [_("Description"), _("Quantity"), _("Unit price"), _("Net")], rows, [None, 110] if app.mobile else
                   [None, 90, 150, 120]) if rows else muted(P, _("No lines yet."), 13)
    if d["status"] == DRAFT or kind not in BOOKED:
        t, _l = docs.totals(db, [docs.line_dict(x) for x in docs.lines(db, doc_id)])
        taxes = [(tx.name, a) for tx, _b, a in t.taxes]
    else:
        taxes = [(x["name"], x["amount"]) for x in docs.doc_taxes(db, doc_id)]
    sums = [(_("Net"), d["net"], False)] + [(n, a, False) for n, a in taxes] + [(_("Total"), d["total"], True)]
    if d["balance"] is not None and d["balance"] != d["total"]:
        sums.append((_("Left to use") if kind in (CREDIT, REFUND) else _("Left to pay"), d["balance"], True))
    sums_ = ft.Column([ft.Row([ft.Text(n, size=14 if b else 13, weight=W7 if b else None, color=P.text if b else P.muted),
                               ft.Container(amount(P, cur.fmt(v), size=15 if b else 13, weight=W7 if b else None), width=150,
                                            alignment=ft.Alignment.CENTER_RIGHT)], spacing=12, tight=True)
                       for n, v, b in sums], spacing=4, tight=True, horizontal_alignment=ft.CrossAxisAlignment.END)
    body = []
    if r.state == "late":
        n = (date.today() - s2d(d["due_date"])).days
        body.append(banner(P, ft.Icons.SCHEDULE_ROUNDED, P.bad, _("Late by {0} days", n) if n > 1 else _("Late by 1 day"),
                           [_("{0} left to pay", cur.fmt(d["balance"]))]))
    body.append(card(P, ft.Column([top, ft.Divider(height=1, color=P.border), lines_,
                                   ft.Row([sums_], alignment=ft.MainAxisAlignment.END)] +
                                  ([muted(P, d["note"], 13)] if d["note"] else []), spacing=14), hover=False))
    body += [c for c in (_settle_card(app, d), _money_card(app, d)) if c]
    kids = {x["id"] for x in db.q("SELECT id FROM biz_docs WHERE source_id=? OR id=?", (doc_id, d["source_id"]))}
    if kids:
        body.append(card(P, ft.Column([section(P, _("Linked documents"), icon=ft.Icons.LINK_ROUNDED)] + [
            doc_line(app, x, False) for x in docs.listing(db, *docs.KIND_NAMES) if x.id in kids], spacing=4), hover=False))
    return app.scaffold(app.header(docs.title(d), actions=_actions(app, d, r), back=lambda e: close(app)), body)


def opened(app) -> Optional[ft.Control]:
    """The open document or editor, or None when the list should be shown."""
    st = app.state.get("doc")
    if not st:
        return None
    if st["mode"] == "edit":
        if st["doc_id"]:
            d = docs.doc(app.db, st["doc_id"])
            if d is None or d["status"] != DRAFT:    # issued or deleted on another device meanwhile
                app.state.pop("doc")
                return viewer(app, st["doc_id"])
        return editor(app, st)
    out = viewer(app, st["id"])
    if out is None:
        app.state.pop("doc")
    return out
