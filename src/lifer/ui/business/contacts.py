"""Customers and suppliers."""
from __future__ import annotations

import flet as ft

from ...business import core
from ...i18n import _
from ..components import card, empty, field, icon_btn, muted, pill, primary_btn, section
from .common import form, line, listing, need, number, pair, search_box, tabs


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


def view(app) -> ft.Control:
    P, db = app.P, app.db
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
            tail = ([] if app.mobile else tags) + (
                [icon_btn(P, ft.Icons.UNARCHIVE_ROUNDED, lambda e: restore(r), _("Restore"))] if not r["active"] else
                [icon_btn(P, ft.Icons.DELETE_OUTLINE_ROUNDED, lambda e: remove(r), _("Remove"))])
            icon = ft.Icons.BUSINESS_ROUNDED if r["company"] else ft.Icons.PERSON_ROUNDED
            return line(P, r["name"], " · ".join(x for x in (r["phone"], r["email"]) if x),
                        ft.Icon(icon, size=20, color=P.muted), tail, lambda e: contact_form(app, r))
        host.content = listing(app, [lambda r=r: one(r) for r in rows], card(P, empty(
            P, ft.Icons.CONTACTS_ROUNDED, _("No contacts here"), _("Add the people and companies you sell to and buy "
                                                                   "from.")), hover=False), key="contacts")

    draw()
    add = primary_btn(P, _("New contact"), lambda e: contact_form(app, role="supplier" if role == "supplier" else
                                                                  "customer"), ft.Icons.ADD_ROUNDED)
    return app.scaffold(app.header(_("Contacts"), actions=[add]), [
        bar, ft.Row([search_box(app, "contacts_q", _("Search by name, email, phone or tax number"), draw)]), host])
