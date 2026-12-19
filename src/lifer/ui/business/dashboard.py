"""Business dashboard."""
from __future__ import annotations

import flet as ft

from ...i18n import _
from ..components import card, empty


def view(app) -> ft.Control:
    P = app.P
    return app.scaffold(app.header(app.book.title(app.account)), [
        card(P, empty(P, ft.Icons.STOREFRONT_ROUNDED, _("Your business starts here"),
                      _("Contacts, products and invoices will appear on this screen.")), hover=False)])
