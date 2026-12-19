"""Business dashboard: money, what is owed both ways, this month's result, and what needs attention."""
from __future__ import annotations

from datetime import date, timedelta

import flet as ft

from ...business import core, docs, hr, ledger, work
from ...db import d2s, s2d
from ...i18n import _, dt
from ..charts import column_chart, legend
from ..components import banner, card, empty, ghost_btn, icon_box, kpi, primary_btn, section
from .common import amount, iso, line
from .documents import doc_line, new_doc, open_doc
from .purchases import expense_form
from .stock import low


def short(cur, v: int) -> str:
    """Axis label: 12k, 1.5M."""
    n = v / cur.unit
    for size, letter in ((1e6, "M"), (1e3, "k")):
        if abs(n) >= size:
            return f"{n / size:.3g}{letter}"
    return f"{n:.3g}"


def todo_rows(app) -> list[ft.Control]:
    """What needs attention, most pressing first."""
    P, db = app.P, app.db
    cur, T = core.currency(db), date.today()
    rows: list[ft.Control] = []

    def mark(icon, color):
        return icon_box(P, icon, color, 34, 18)

    def go(route, **state):
        def h(e):
            app.state.update(state)
            app.navigate(route)
        return h
    late = docs.overdue(db)
    for r in late[:4]:
        n = (T - s2d(r["due_date"])).days
        rows.append(line(P, r["contact"] or _("No contact"), f"{r['number']} · " + (
            _("Late by {0} days", n) if n > 1 else _("Late by 1 day")), mark(ft.Icons.SCHEDULE_ROUNDED, P.bad),
            [amount(P, cur.fmt(r["balance"]))], lambda e, i=r["doc_id"]: open_doc(app, i)))
    if len(late) > 4:
        rows.append(line(P, _("{0} more overdue invoices", len(late) - 4), leading=mark(ft.Icons.SCHEDULE_ROUNDED, P.bad),
                         on_click=go("accounting", accounting_tab="owed", owed_side="customer")))
    soon = [r for r in docs.open_docs(db, docs.BILL) if r["due_date"] <= d2s(T + timedelta(days=7))]
    if soon:
        rows.append(line(P, _("Supplier bills to pay this week"), _("{0} bills, the first on {1}", len(soon), iso(soon[0]["due_date"])),
                         mark(ft.Icons.RECEIPT_LONG_ROUNDED, P.warn), [amount(P, cur.fmt(sum(r["balance"] for r in soon)))],
                         go("purchases", purchases_tab=docs.BILL)))
    short_ = low(core.items(db, core.PRODUCT))
    if short_:
        rows.append(line(P, _("Products to buy again"), ", ".join(r["name"] for r in short_[:4]),
                         mark(ft.Icons.INVENTORY_2_ROUNDED, P.warn), [amount(P, str(len(short_)))], go("products", products_tab="stock")))
    behind = work.late(db)
    if behind:
        rows.append(line(P, _("Late tasks"), ", ".join(t["title"] for t in behind[:4]), mark(ft.Icons.TASK_ALT_ROUNDED, P.warn),
                         [amount(P, str(len(behind)))], go("work", work_tab="todo", work_who="all")))
    asked = [x for x in hr.leaves(db) if x["status"] == "requested"]
    if asked:
        rows.append(line(P, _("Leave to decide"), ", ".join(dict.fromkeys(x["name"] for x in asked)),
                         mark(ft.Icons.BEACH_ACCESS_ROUNDED, P.accent), [amount(P, str(len(asked)))], go("staff", staff_tab="leave")))
    drafts = db.q("SELECT kind, count(*) n FROM biz_docs WHERE status='draft' GROUP BY kind")
    if drafts:
        rows.append(line(P, _("Drafts to finish"), ", ".join(f"{_(docs.KIND_NAMES[r['kind']])}: {r['n']}" for r in drafts),
                         mark(ft.Icons.EDIT_NOTE_ROUNDED, P.muted), on_click=go("sales", sales_tab=docs.INVOICE) if any(
                             r["kind"] in docs.SALES_KINDS for r in drafts) else go("purchases", purchases_tab=drafts[0]["kind"])))
    return rows


def view(app) -> ft.Control:
    P, db = app.P, app.db
    cur, T = core.currency(db), date.today()
    cash = core.cash_accounts(db)
    owed, owing = (sum(r["total"] for r in ledger.aged(db, s)) for s in ("customer", "supplier"))
    late = sum(r["balance"] for r in docs.overdue(db))
    month = ledger.profit_loss(db, T.replace(day=1), T)
    col = {"xs": 6, "lg": 3}

    def go(route, **state):
        def h(e):
            app.state.update(state)
            app.navigate(route)
        return h

    # long amounts need the room of the icon
    small = app.mobile or max(len(cur.fmt(v)) for v in (owed, owing, month["profit"], sum(c["balance"] for c in cash))) > 12

    def tile(icon, color, label, value, sub, on_click, sub_color=None):
        c = kpi(P, icon, color, label, value, sub, col=col, compact=small, sub_color=sub_color)
        c.on_click = on_click
        return c
    tiles = ft.ResponsiveRow([
        tile(ft.Icons.ACCOUNT_BALANCE_WALLET_ROUNDED, P.accent, _("Cash and bank"), cur.fmt(sum(c["balance"] for c in cash)),
             _("{0} accounts", len(cash)), go("cash")),
        tile(ft.Icons.CALL_RECEIVED_ROUNDED, P.good, _("Customers owe you"), cur.fmt(owed),
             _("{0} overdue", cur.fmt(late)) if late else _("Nothing overdue"),
             go("accounting", accounting_tab="owed", owed_side="customer"), P.bad if late else None),
        tile(ft.Icons.CALL_MADE_ROUNDED, P.warn, _("You owe suppliers"), cur.fmt(owing), "",
             go("accounting", accounting_tab="owed", owed_side="supplier")),
        tile(ft.Icons.TRENDING_UP_ROUNDED if month["profit"] >= 0 else ft.Icons.TRENDING_DOWN_ROUNDED,
             P.good if month["profit"] >= 0 else P.bad, _("Result this month"), cur.fmt(month["profit"]),
             _("{0} in, {1} out", cur.fmt(month["income_total"], False), cur.fmt(month["costs_total"], False)),
             go("accounting", accounting_tab="results", period="month"))], spacing=12, run_spacing=12)
    body: list[ft.Control] = []
    found = ledger.problems(db)
    if found:
        body.append(banner(P, ft.Icons.WARNING_AMBER_ROUNDED, P.warn, _("To check in your books"), found[:5]))
    body.append(tiles)
    months = ledger.months(db, 6)
    if not db.scalar("SELECT 1 FROM biz_docs LIMIT 1") and not db.scalar("SELECT 1 FROM biz_journal LIMIT 1"):
        body.append(card(P, empty(
            P, ft.Icons.STOREFRONT_ROUNDED, _("Your business starts here"), _("Add a product and a customer, then make your first "
                                                                             "invoice. Already running? Enter your opening "
                                                                             "balances first."),
            ft.Row([ghost_btn(P, _("Opening balances"), go("accounting", accounting_tab="closing"), ft.Icons.HISTORY_ROUNDED),
                    primary_btn(P, _("New invoice"), lambda e: new_doc(app, docs.INVOICE), ft.Icons.ADD_ROUNDED)], spacing=8,
                   tight=True, wrap=True, alignment=ft.MainAxisAlignment.CENTER)), hover=False))
    else:
        todo = todo_rows(app)
        body.append(ft.ResponsiveRow([
            card(P, ft.Column([section(P, _("To do"), icon=ft.Icons.CHECKLIST_ROUNDED)] + (todo or [
                empty(P, ft.Icons.CHECK_CIRCLE_ROUNDED, _("Nothing needs your attention"))]), spacing=2), hover=False,
                 col={"xs": 12, "lg": 6}),
            card(P, ft.Column([
                section(P, _("Last 6 months"), icon=ft.Icons.BAR_CHART_ROUNDED),
                legend(P, [(_("Income"), P.accent), (_("Expenses"), P.warn)]),
                column_chart(P, [dt(m, "%b") for m, _i, _o in months], [
                    {"name": _("Income"), "color": P.accent, "values": [max(0, i) for _m, i, _o in months]},
                    {"name": _("Expenses"), "color": P.warn, "values": [max(0, o) for _m, _i, o in months]}], height=170, unit="",
                    y_fmt=lambda v: short(cur, v))], spacing=12), hover=False, col={"xs": 12, "lg": 6})],
            spacing=14, run_spacing=14))
        recent = docs.listing(db, docs.INVOICE, docs.BILL, docs.QUOTE)[:6]
        if recent:
            body.append(card(P, ft.Column([section(P, _("Latest documents"), icon=ft.Icons.DESCRIPTION_ROUNDED)] + [
                doc_line(app, r) for r in recent], spacing=2), hover=False))
    return app.scaffold(app.header(app.book.title(app.account), dt(T, "%A %d %B"), actions=[
        ghost_btn(P, _("New expense"), lambda e: expense_form(app), ft.Icons.RECEIPT_ROUNDED),
        primary_btn(P, _("New invoice"), lambda e: new_doc(app, docs.INVOICE), ft.Icons.ADD_ROUNDED)]), body)
