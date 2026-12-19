"""Customers and suppliers."""
from __future__ import annotations

import flet as ft

from ...business import core, docs
from ...i18n import _
from ..components import card, empty, field, ghost_btn, icon_btn, kpi, muted, pill, primary_btn, section
from .common import amount, form, iso, line, listing, need, number, pair, search_box, tabs


def contact_form(app, row=None, role: str = "customer", on_saved=None):
    P = app.P
    val = lambda k, d="": (row[k] if row else d)  # noqa: E731
    name = field(P, _("Name"), val("name"), autofocus=True)
    company = ft.Checkbox(label=_("Company"), value=bool(val("company", 1)))
    customer = ft.Checkbox(label=_("Customer"), value=bool(val("customer", role != "supplier")))
    supplier = ft.Checkbox(label=_("Supplier"), value=bool(val("supplier", role == "supplier")))
    email, phone = field(P, _("Email"), val("email")), field(P, _("Phone"), val("phone"))
    address = field(P, _("Address"), val("address"), multiline=True, min_lines=2, max_lines=4)
    tax_no = field(P, _("Tax number"), val("tax_no"))
    terms = number(P, _("Days to pay"), "" if val("terms_days", None) is None else str(row["terms_days"]),
                   hint_text=core.get(app.db, "biz_terms"))
    note = field(P, _("Note"), val("note"), multiline=True, min_lines=1, max_lines=4)

    def save():
        t = (terms.value or "").strip()
        cid = core.save_contact(app.db, {
            "name": name.value, "company": company.value, "customer": customer.value, "supplier": supplier.value,
            "email": (email.value or "").strip(), "phone": (phone.value or "").strip(),
            "address": (address.value or "").strip(), "tax_no": (tax_no.value or "").strip(),
            "terms_days": need(int(t) if t.isdigit() else None) if t else None, "note": (note.value or "").strip()},
            row["id"] if row else None)
        if on_saved:
            app.close_dialog()
            on_saved(cid)
            return False

    form(app, _("Edit contact") if row else _("New contact"), [
        name, ft.Row([company, customer, supplier], wrap=True, spacing=12), pair(email, phone), address,
        pair(tax_no, terms), note], save, icon=ft.Icons.PERSON_ROUNDED)


def page(app, c) -> ft.Control:
    """One contact: what is owed both ways, their documents and payments."""
    from .documents import doc_line, new_doc, pay_form
    from .records import open_record
    P, db = app.P, app.db
    cur, cid = core.currency(db), c["id"]
    they, we = docs.contact_balance(db, cid)

    def back(e=None):
        app.state.pop("contact", None)
        app.refresh(animate=True)
    tiles, actions = [], [ghost_btn(P, _("Edit"), lambda e: contact_form(app, c), ft.Icons.EDIT_ROUNDED)]
    half = {"xs": 12, "sm": 6}
    if c["customer"] or they:
        late = sum(r["balance"] for r in docs.overdue(db) if r["contact_id"] == cid)
        tiles.append(kpi(P, ft.Icons.CALL_RECEIVED_ROUNDED, P.good, _("They owe you") if they >= 0 else _("They paid in advance"),
                         cur.fmt(abs(they)), _("{0} overdue", cur.fmt(late)) if late else "", half,
                         sub_color=P.bad if late else None))
        actions.append(ghost_btn(P, _("Money received"), lambda e: pay_form(app, "customer", cid), ft.Icons.PAYMENTS_ROUNDED))
        actions.append(primary_btn(P, _("New invoice"), lambda e: new_doc(app, docs.INVOICE, cid), ft.Icons.ADD_ROUNDED))
    if c["supplier"] or we:
        tiles.append(kpi(P, ft.Icons.CALL_MADE_ROUNDED, P.warn, _("You owe them") if we >= 0 else _("You paid in advance"),
                         cur.fmt(abs(we)), "", half))
        actions.append(ghost_btn(P, _("Pay"), lambda e: pay_form(app, "supplier", cid), ft.Icons.PAYMENTS_ROUNDED))
        if not c["customer"]:
            actions.append(primary_btn(P, _("New supplier bill"), lambda e: new_doc(app, docs.BILL, cid), ft.Icons.ADD_ROUNDED))
    facts = [x for x in (c["phone"], c["email"], c["address"].replace("\n", ", "), c["tax_no"], c["note"]) if x]
    body = ([muted(P, " · ".join(facts), 13, selectable=True)] if facts else []) + [
        ft.ResponsiveRow(tiles, spacing=12, run_spacing=12), section(P, _("Documents"), icon=ft.Icons.DESCRIPTION_ROUNDED),
        listing(app, [lambda r=r: doc_line(app, r, False) for r in docs.listing(db, *docs.KIND_NAMES, contact_id=cid)],
                muted(P, _("No documents yet."), 13), limit=20, key=f"contact{cid}")]
    paid = docs.payments(db, contact_id=cid)
    if paid:
        def one(p):
            return line(P, _("Money received") if p["side"] == "customer" else _("Payment to a supplier"),
                        " · ".join(x for x in (iso(p["date"]), p["cash"], p["method"]) if x),
                        trailing=[amount(P, cur.fmt(p["amount"]))], on_click=lambda e: open_record(app, "payment", p["id"]),
                        faded=bool(p["reversed"] or p["reverses_id"]))
        body += [section(P, _("Payments"), icon=ft.Icons.PAYMENTS_ROUNDED),
                 listing(app, [lambda p=p: one(p) for p in paid], ft.Container(), limit=20, key=f"paid{cid}")]
    return app.scaffold(app.header(c["name"], actions=actions, back=back), body)


def view(app) -> ft.Control:
    P, db = app.P, app.db
    c = core.contact(db, app.state.get("contact"))
    if c is not None:
        return page(app, c)
    cur = core.currency(db)
    owed = {r["contact_id"]: r["s"] for r in db.q("SELECT contact_id, sum(amount) s FROM biz_journal WHERE account IN (?,?) "
                                                  "GROUP BY contact_id", (core.RECEIVABLE, core.PAYABLE))}

    def open_(r):
        app.state["contact"] = r["id"]
        app.refresh(animate=True)
    role, bar = tabs(app, "contacts_tab", [("", _("All")), ("customer", _("Customers")), ("supplier", _("Suppliers")),
                                           ("archived", _("Archived"))])
    host = ft.Container()

    def remove(r):
        def go():
            deleted = core.remove_contact(db, r["id"])
            app.refresh()
            app.toast(_("Deleted") if deleted else _("Archived: this contact has history, so it is kept."), "info",
                      None if deleted else lambda: core.restore_contact(db, r["id"]))
        app.confirm(_("Remove “{0}”?", r["name"]), _("A contact with documents or payments is archived, not deleted."),
                    go, yes=_("Remove"), danger=True)

    def restore(r):
        core.restore_contact(db, r["id"])
        app.refresh()

    def draw():
        rows = core.contacts(db, role if role != "archived" else "", app.state.get("contacts_q", ""), role != "archived")
        if role == "archived":
            rows = [r for r in rows if not r["active"]]

        def one(r):
            tags = [pill(P, _("Customer"), P.accent)] if r["customer"] else []
            tags += [pill(P, _("Supplier"), P.warn)] if r["supplier"] else []
            s = owed.get(r["id"], 0)
            if s:  # above zero: they owe us
                tags.append(amount(P, cur.fmt(s), P.good if s > 0 else P.warn, 13))
            tail = (tags[-1:] if app.mobile and s else [] if app.mobile else tags) + (
                [icon_btn(P, ft.Icons.UNARCHIVE_ROUNDED, lambda e: restore(r), _("Restore"))] if not r["active"] else
                [icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: remove(r), _("Remove"))])
            icon = ft.Icons.BUSINESS_ROUNDED if r["company"] else ft.Icons.PERSON_ROUNDED
            return line(P, r["name"], " · ".join(x for x in (r["phone"], r["email"]) if x),
                        ft.Icon(icon, size=20, color=P.muted), tail, lambda e: open_(r))
        host.content = listing(app, [lambda r=r: one(r) for r in rows], card(P, empty(
            P, ft.Icons.CONTACTS_ROUNDED, _("No contacts here"), _("Add the people and companies you sell to and buy "
                                                                   "from.")), hover=False), key="contacts")

    draw()
    add = primary_btn(P, _("New contact"), lambda e: contact_form(app, role="supplier" if role == "supplier" else
                                                                  "customer"), ft.Icons.ADD_ROUNDED)
    return app.scaffold(app.header(_("Contacts"), actions=[add]), [
        bar, ft.Row([search_box(app, "contacts_q", _("Search by name, email, phone or tax number"), draw)]), host])
