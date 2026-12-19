"""Sales: quotes, invoices, credit notes and the money customers paid."""
from __future__ import annotations

import flet as ft

from ...business import docs
from ...i18n import _
from ..components import ghost_btn, primary_btn
from .common import tabs
from .documents import NEW_TEXTS, list_body, new_doc, opened, pay_form
from .records import payments_body


def view(app) -> ft.Control:
    P = app.P
    page = opened(app)
    if page is not None:
        return page
    tab, bar = tabs(app, "sales_tab", [(docs.INVOICE, _("Invoices")), (docs.QUOTE, _("Quotes")),
                                       (docs.CREDIT, _("Credit notes")), ("payments", _("Payments"))])
    pay = lambda e: pay_form(app, "customer")  # noqa: E731
    if tab == "payments":
        return app.scaffold(app.header(_("Sales"), actions=[primary_btn(P, _("Record a payment"), pay, ft.Icons.ADD_ROUNDED)]),
                            [bar] + payments_body(app, "customer"))
    kind = docs.INVOICE if tab == docs.CREDIT else tab       # a credit note starts from its invoice
    return app.scaffold(app.header(_("Sales"), actions=[
        ghost_btn(P, _("Record a payment"), pay, ft.Icons.PAYMENTS_ROUNDED),
        primary_btn(P, NEW_TEXTS[kind](), lambda e: new_doc(app, kind), ft.Icons.ADD_ROUNDED)]), [bar] + list_body(app, tab))
