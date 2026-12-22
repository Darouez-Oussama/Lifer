"""Accounting: results, balance sheet, who owes what, taxes, the journal, the chart of accounts and period closing."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

import flet as ft

from ...business import core, docs, ledger
from ...i18n import N_, _
from ..components import (banner, card, dropdown, empty, field, ghost_btn, icon_btn, muted, pill, primary_btn, section,
                          segmented)
from .common import (W7, amount, attempt, contact_picker, date_pick, form, iso, line, listing, need, number, pair, read_money,
                     save_file, table, tabs)
from .records import memo, open_record

PERIODS = [("month", N_("This month")), ("last_month", N_("Last month")), ("quarter", N_("This quarter")),
           ("last_quarter", N_("Last quarter")), ("year", N_("This year")), ("last_year", N_("Last year")),
           ("all", N_("Since the beginning")), ("custom", N_("Other dates"))]


def bounds(app) -> tuple[date, date]:
    """The period chosen at the top of the reports."""
    T, key = date.today(), app.state.get("period", "year")
    first = T.replace(day=1)
    quarter = date(T.year, 3 * ((T.month - 1) // 3) + 1, 1)
    if key == "month":
        return first, T
    if key == "last_month":
        end = first - timedelta(days=1)
        return end.replace(day=1), end
    if key == "quarter":
        return quarter, T
    if key == "last_quarter":
        end = quarter - timedelta(days=1)
        return date(end.year, end.month - 2, 1), end
    if key == "last_year":
        return date(T.year - 1, 1, 1), date(T.year - 1, 12, 31)
    if key == "all":
        return date(1970, 1, 1), T
    if key == "custom":
        st = app.state.setdefault("period_dates", {"from": date(T.year, 1, 1), "to": T})
        return min(st["from"], st["to"]), st["to"]
    return date(T.year, 1, 1), T


def period_bar(app, only_end: bool = False) -> ft.Control:
    P = app.P

    def pick(e):
        app.state["period"] = e.control.value
        app.refresh(animate=True)
    key = app.state.get("period", "year")
    row = [dropdown(P, _("Period"), [(k, _(n)) for k, n in PERIODS], key, pick, width=220)]
    if key == "custom":
        bounds(app)
        st = app.state["period_dates"]
        row += [ft.Container(ft.Row([date_pick(app, t, st, k, after=lambda d: app.refresh())]), width=190)
                for k, t in ([] if only_end else [("from", _("From"))]) + [("to", _("To"))]]
    elif key != "all" and not only_end:
        a, b = bounds(app)
        row.append(muted(P, f"{iso(a.isoformat())} – {iso(b.isoformat())}", 12.5))
    return ft.Row(row, spacing=10, wrap=True, vertical_alignment=ft.CrossAxisAlignment.CENTER)


def export(app, name: str, data: bytes) -> None:
    app.page.run_task(save_file, app, name, data, "text/csv")


def export_btn(app, fn) -> ft.Control:
    """fn() -> (file name, heads, rows)"""
    def go(e):
        name, heads, rows = fn()
        export(app, name, ledger.to_csv(heads, rows))
    return ghost_btn(app.P, "CSV", go, ft.Icons.DOWNLOAD_ROUNDED)


def block(app, title: str, rows: list, total_text: str, total: int, on_click=None) -> list[ft.Control]:
    """A titled group of accounts with its total."""
    P, cur = app.P, core.currency(app.db)
    return [section(P, title), table(P, [_("Account"), cur.code], [[core.account_name(a), cur.fmt(x, False)] for a, x in rows],
                                     [None, 130], [total_text, cur.fmt(total, False)],
                                     on_click=(lambda i: on_click(rows[i][0]["code"])) if on_click else None)]


def result_line(P, text: str, value: str, color=None) -> ft.Control:
    """The figure a report leads to."""
    return ft.Container(ft.Row([ft.Text(text, size=16, weight=W7, color=P.text, expand=True), amount(P, value, color, 18, W7)]),
                        bgcolor=P.soft(color, 0.1) if color else P.surface2, border_radius=10, padding=12)


def account_dialog(app, code: str, start: Optional[date] = None, end: Optional[date] = None) -> None:
    """The movements of one ledger account."""
    P, db = app.P, app.db
    cur = core.currency(db)
    acc = db.one("SELECT * FROM biz_accounts WHERE code=?", (code,))
    before, rows = ledger.account_moves(db, code, start, end)
    shown = rows[-200:][::-1]
    body: list[ft.Control] = []
    if len(shown) < len(rows):
        body.append(muted(P, _("The last {0} movements", len(shown)), 12.5))
    elif before:
        body.append(muted(P, _("Balance before: {0}", cur.fmt(before)), 12.5))
    body.append(table(P, [_("Date"), _("Amount"), _("Balance")], [[
        ft.Column([ft.Text(memo(r), size=13, color=P.text, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
                   muted(P, " · ".join(x for x in (iso(r["date"]), r["contact"]) if x), 11.5)], spacing=0, tight=True),
        cur.fmt(r["amount"], False), cur.fmt(r["balance"], False)] for r in shown], [None, 100, 110],
        on_click=lambda i: open_record(app, shown[i]["source"], shown[i]["source_id"])) if shown
        else muted(P, _("No movements in this period."), 13))
    app.dialog(f"{code} · {core.account_name(acc)}", ft.Column(body, spacing=8, tight=True),
               [ft.TextButton(_("Close"), on_click=app.close_dialog)], icon=ft.Icons.ACCOUNT_TREE_ROUNDED, width=620)


# ---------------------------------------------------------------- tabs
def results(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur, (a, b) = core.currency(db), bounds(app)
    r = ledger.profit_loss(db, a, b)

    def data():
        rows = [(n["code"], core.account_name(n), cur.plain(x)) for n, x in r["income"]]
        rows += [(n["code"], core.account_name(n), cur.plain(-x)) for n, x in r["costs"]]
        return f"results-{a}-{b}.csv", [_("Account"), _("Account name"), cur.code], rows + [("", _("Profit"), cur.plain(r["profit"]))]

    def open_(code):
        account_dialog(app, code, a, b)
    good = r["profit"] >= 0
    return [ft.Row([ft.Container(period_bar(app), expand=True), export_btn(app, data)]),
            card(P, ft.Column(
                block(app, _("Income"), r["income"], _("Total income"), r["income_total"], open_) + [ft.Container(height=4)] +
                block(app, _("Expenses"), r["costs"], _("Total expenses"), r["costs_total"], open_) + [
                    result_line(P, _("Profit") if good else _("Loss"), cur.fmt(r["profit"]), P.good if good else P.bad)],
                spacing=8), hover=False)]


def sheet(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur, (_a, on) = core.currency(db), bounds(app)
    r = ledger.balance_sheet(db, on)
    extra = [({"code": "", "name": _("Profit of the year")}, r["profit_year"]),
             ({"code": "", "name": _("Profit of the years before")}, r["profit_before"])]
    equity = r["equity"] + [x for x in extra if x[1]]

    def data():
        rows = []
        for title, part in ((_("Assets"), r["assets"]), (_("Liabilities"), r["liabilities"]), (_("Equity"), equity)):
            rows += [(title, n["code"], core.account_name(n), cur.plain(x)) for n, x in part]
        return f"balance-sheet-{on}.csv", [_("Type"), _("Account"), _("Account name"), cur.code], rows

    def open_(code):
        if code:
            account_dialog(app, code, None, on)
    left = card(P, ft.Column(block(app, _("What the business has"), r["assets"], _("Total"), r["assets_total"], open_),
                             spacing=8), hover=False, col={"xs": 12, "md": 6})
    right = card(P, ft.Column(
        block(app, _("What it owes"), r["liabilities"], _("Total"), r["liabilities_total"], open_) +
        block(app, _("What belongs to the owner"), equity, _("Total"), r["equity_total"], open_) + [
            result_line(P, _("Both together"), cur.fmt(r["liabilities_total"] + r["equity_total"]))], spacing=8),
        hover=False, col={"xs": 12, "md": 6})
    return [ft.Row([ft.Container(period_bar(app, True), expand=True), export_btn(app, data)]),
            muted(P, _("On {0}", iso(on.isoformat())), 13), ft.ResponsiveRow([left, right], spacing=14, run_spacing=14)]


def owed(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur = core.currency(db)
    side = app.state.get("owed_side", "customer")
    rows = ledger.aged(db, side)
    heads = [_("Not due yet"), _("1–30 days late"), _("31–60 days"), _("61–90 days"), _("Over 90 days")]

    def pick(e):
        app.state["owed_side"] = next(iter(e.control.selected))
        app.refresh()

    def to_contact(r):
        if r["contact_id"]:
            app.state["contact"], app.state["contact_fresh"] = r["contact_id"], True
            app.navigate("contacts")

    def data():
        return f"owed-{side}-{date.today()}.csv", [_("Contact"), *heads, _("Advances and credits"), _("Total")], [
            (r["name"], *map(cur.plain, r["ages"]), cur.plain(-r["credit"]), cur.plain(r["total"])) for r in rows]
    switch = segmented(P, [("customer", _("Customers owe us")), ("supplier", _("We owe suppliers"))], side, pick)
    total = [cur.fmt(sum(r["ages"][i] for r in rows), False) for i in range(5)] + [
        cur.fmt(-sum(r["credit"] for r in rows), False), cur.fmt(sum(r["total"] for r in rows), False)]
    if not rows:
        content = empty(P, ft.Icons.CHECK_CIRCLE_ROUNDED, _("Nothing is owed"))
    elif not app.wide:
        content = ft.Column([line(P, r["name"], " · ".join(f"{h}: {cur.fmt(v, False)}" for h, v in zip(heads, r["ages"]) if v),
                                  trailing=[amount(P, cur.fmt(r["total"]))], on_click=lambda e, r=r: to_contact(r)) for r in rows] +
                            [result_line(P, _("Total"), total[-1])], spacing=2)
    else:
        content = table(P, [_("Contact"), *heads, _("Advances and credits"), _("Total")], [
            [r["name"], *(cur.fmt(v, False) if v else "" for v in r["ages"]), cur.fmt(-r["credit"], False) if r["credit"] else "",
             cur.fmt(r["total"], False)] for r in rows], [None] + [98] * 7, [_("Total"), *total], lambda i: to_contact(rows[i]))
    return [ft.Row([ft.Container(switch, expand=True), export_btn(app, data)]), card(P, content, hover=False)]


def taxes(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur, (a, b) = core.currency(db), bounds(app)
    r = ledger.tax_report(db, a, b)

    def data():
        return f"taxes-{a}-{b}.csv", [_("Type"), _("Tax"), _("Amount taxed"), _("Tax amount")], [
            (t, n, "" if k == "document" else cur.plain(x), cur.plain(y))
            for t, part in ((_("Sales"), r["sales"]), (_("Purchases"), r["purchases"])) for n, x, y, k in part]

    def part(title, rows, total):
        return [section(P, title), table(P, [_("Tax"), _("Amount taxed"), _("Tax amount")], [
            [n, "—" if k == "document" else cur.fmt(x, False), cur.fmt(y, False)] for n, x, y, k in rows], [None, 110, 110], [_("Total"), "", cur.fmt(total, False)])]
    return [ft.Row([ft.Container(period_bar(app), expand=True), export_btn(app, data)]), card(P, ft.Column(
        part(_("Tax on your sales"), r["sales"], r["sales_total"]) +
        part(_("Tax on your purchases"), r["purchases"], r["purchases_total"]) + [
            result_line(P, _("To pay") if r["to_pay"] >= 0 else _("To get back"), cur.fmt(abs(r["to_pay"]))),
            muted(P, _("Counted by the date of the invoices, not of the payments. Check your country's rules before you "
                       "file."), 12)], spacing=8), hover=False)]


def entry_form(app) -> None:
    """An entry by hand, with as many lines as needed."""
    P, db = app.P, app.db
    cur = core.currency(db)
    st = {"day": date.today()}
    note = field(P, _("What it is for"), "", autofocus=True)
    cash = {f"c{c['id']}": c for c in core.cash_accounts(db)}
    options = [(k, c["name"]) for k, c in cash.items()] + [
        (a["code"], f"{a['code']} · {core.account_name(a)}") for a in core.accounts(db)
        if a["code"] not in ledger.MANAGED + (core.CASH, core.BANK)]
    host = ft.Column(spacing=8, tight=True)
    rows: list[tuple] = []
    diff = muted(P, "", 12.5)

    def check(e=None):
        total = sum((cur.parse(debit.value) or 0) - (cur.parse(credit.value) or 0) for _d, debit, credit in rows)
        diff.value = _("Balanced") if not total else _("Difference: {0}", cur.fmt(total))
        diff.color = P.good if not total else P.warn
        if e:
            app.update()

    def add(e=None):
        acc = dropdown(P, _("Account"), options, None, expand=True, enable_filter=True, editable=True)
        debit, credit = (number(P, t, "", on_change=check, width=120) for t in (_("Debit"), _("Credit")))
        rows.append((acc, debit, credit))
        host.controls.append(ft.Column([ft.Row([acc]), pair(debit, credit)], spacing=6, tight=True) if app.mobile else
                             ft.Row([acc, debit, credit], spacing=8))
        if e:
            app.update()
    add()
    add()
    check()

    def save():
        out = []
        for acc, debit, credit in rows:
            d, c = read_money(app, debit, 0), read_money(app, credit, 0)
            if not d and not c:
                continue
            if d < 0 or c < 0 or (d and c):
                raise ValueError(_("Type each line as a debit or a credit, above zero."))
            key = acc.value or ""
            out.append((ledger.cash_code(db, cash[key]["id"]) if key in cash else key, d - c,
                        cash[key]["id"] if key in cash else None))
        ledger.add_entry(db, out, note.value or "", st["day"])
    form(app, _("New entry"), [note, ft.Row([date_pick(app, _("Date"), st, "day")]), host, ft.Row([
        ft.TextButton(_("Add a line"), icon=ft.Icons.ADD_ROUNDED, on_click=add), diff],
        alignment=ft.MainAxisAlignment.SPACE_BETWEEN)], save, icon=ft.Icons.EDIT_NOTE_ROUNDED, width=640)


def opening_form(app) -> None:
    """An unpaid invoice or bill from before Lifer."""
    P, db = app.P, app.db
    st = {"day": date.today(), "due": date.today(), "kind": docs.INVOICE}
    host = ft.Row()

    def pick(e=None):
        if e:
            st["kind"] = next(iter(e.control.selected))
        host.controls = [contact_picker(app, docs.side_of(st["kind"]), None)]
        if e:
            app.update()
    pick()
    ref = field(P, _("Its number"), "")
    amt = number(P, _("Still to pay ({0})", core.currency(db).code), "")

    def save():
        cid = need(host.controls[0].value, _("Choose a contact first."))
        ledger.opening_document(db, st["kind"], int(cid), read_money(app, amt), ref.value or "", st["day"],
                                max(st["due"], st["day"]))
    form(app, _("Unpaid before Lifer"), [
        muted(P, _("An old invoice or bill that still has to be paid. It doesn't count as income or expense now."), 13),
        segmented(P, [(docs.INVOICE, _("Customer invoice")), (docs.BILL, _("Supplier bill"))], st["kind"], pick), host,
        pair(ref, amt), ft.Row([date_pick(app, _("Date"), st, "day"), date_pick(app, _("To pay before"), st, "due")], spacing=10)],
        save, icon=ft.Icons.HISTORY_ROUNDED)


def journal(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur, (a, b) = core.currency(db), bounds(app)
    groups: dict = {}
    for r in ledger.journal(db, a, b):
        groups.setdefault((r["source"], r["source_id"], r["date"]), []).append(r)

    def names(rows):
        return ", ".join(dict.fromkeys(core.account_name(r) if r["name"] else r["account"] for r in rows))

    def one(key, rs):
        src, sid, day = key
        debit = [r for r in rs if r["amount"] > 0]
        who = next((r["contact"] for r in rs if r["contact"]), "")
        return line(P, f"{names(debit)} / {names(r for r in rs if r['amount'] < 0)}",
                    " · ".join(x for x in (iso(day), memo(rs[0]), who) if x),
                    trailing=[amount(P, cur.fmt(sum(r["amount"] for r in debit)))], on_click=lambda e: open_record(app, src, sid))

    def csv(e):
        export(app, f"journal-{a}-{b}.csv", ledger.journal_csv(db, a, b))
    return [ft.Row([ft.Container(period_bar(app), expand=True), ghost_btn(P, "CSV", csv, ft.Icons.DOWNLOAD_ROUNDED)]),
            listing(app, [lambda k=k, v=v: one(k, v) for k, v in groups.items()], card(P, empty(
                P, ft.Icons.MENU_BOOK_ROUNDED, _("No entries in this period"), _("Every invoice, payment and expense writes "
                                                                                "itself here.")), hover=False), key="journal")]


def chart(app) -> list[ft.Control]:
    P, db = app.P, app.db
    cur = core.currency(db)
    sums = {r["account"]: r["s"] for r in db.q("SELECT account, sum(amount) s FROM biz_journal GROUP BY account")}

    def edit(row=None):
        code = number(P, _("Code"), row["code"] if row else "", autofocus=not row, disabled=bool(row))
        name = field(P, _("Name"), core.account_name(row) if row else "")
        type_ = dropdown(P, _("Type"), [(k, _(n)) for k, n in core.TYPE_NAMES.items()], row["type"] if row else core.COSTS,
                         disabled=bool(row and row["system"]))

        def save():
            same = row and name.value == core.account_name(row)     # a default name stays translated
            core.save_account(db, code.value, row["name"] if same else name.value, type_.value, new=not row)
        form(app, _("Edit account") if row else _("New account"), [code, name, type_], save, width=420,
             icon=ft.Icons.ACCOUNT_TREE_ROUNDED)

    def one(a):
        s = sums.get(a["code"], 0) * (1 if a["type"] in (core.ASSETS, core.COSTS) else -1)
        on = bool(a["active"])
        tail = [amount(P, cur.fmt(s))] if s else []
        tail.append(icon_btn(P, ft.Icons.EDIT_ROUNDED, lambda e: edit(a), _("Edit"), size=18))
        if not a["system"]:
            tail.append(icon_btn(P, ft.Icons.VISIBILITY_ROUNDED if on else ft.Icons.VISIBILITY_OFF_ROUNDED,
                                 lambda e: attempt(app, lambda: core.set_account_active(db, a["code"], not on)),
                                 _("Hide from the lists") if on else _("Show in the lists"), size=18))
        return line(P, f"{a['code']} · {core.account_name(a)}", trailing=tail, faded=not on,
                    on_click=lambda e: account_dialog(app, a["code"]))
    out: list[ft.Control] = [ft.Row([ft.Container(muted(P, _("The categories your money is sorted into. Tap one to see its "
                                                             "movements."), 13), expand=True),
                                     ghost_btn(P, _("New account"), lambda e: edit(), ft.Icons.ADD_ROUNDED)])]
    for t, title in core.TYPE_NAMES.items():
        out.append(card(P, ft.Column([section(P, _(title))] + [one(a) for a in core.accounts(db, t, active=False)], spacing=0),
                        hover=False))
    return out


def closing(app) -> list[ft.Control]:
    P, db = app.P, app.db
    lock = core.lock_date(db)
    st = {"day": date.today().replace(day=1) - timedelta(days=1)}

    def close(e):
        app.confirm(_("Close this period?"), _("Nothing dated up to {0} can be added any more. You can reopen it later.",
                                               iso(st["day"].isoformat())),
                    lambda: attempt(app, lambda: ledger.close_period(db, st["day"]), _("Period closed")), yes=_("Close it"))

    def reopen(e):
        rows = [r["lock_date"] for r in db.q("SELECT DISTINCT lock_date FROM biz_closings WHERE lock_date<? AND lock_date<>'' "
                                             "ORDER BY lock_date DESC LIMIT 12", (lock.isoformat(),))]
        back = dropdown(P, _("Keep closed up to"), [("none", _("Nothing stays closed"))] + [(r, iso(r)) for r in rows],
                        rows[0] if rows else "none")
        why = field(P, _("Reason"), "")

        def save():
            ledger.reopen(db, None if back.value == "none" else date.fromisoformat(back.value), why.value or "")
            return _("Period reopened")
        form(app, _("Reopen a period"), [back, why], save, ok=_("Reopen"), width=440, icon=ft.Icons.LOCK_OPEN_ROUNDED)

    def to_stock(e):
        app.state["products_tab"] = "stock"
        app.navigate("products")
    n = ledger.drafts_before(db, st["day"])
    status = [ft.Icon(ft.Icons.LOCK_ROUNDED if lock else ft.Icons.LOCK_OPEN_ROUNDED, size=18, color=P.muted),
              ft.Text(_("Closed up to {0}", iso(lock.isoformat())) if lock else _("Nothing is closed."), size=14, color=P.text,
                      expand=True)]
    if lock:
        status.append(ghost_btn(P, _("Reopen"), reopen, ft.Icons.LOCK_OPEN_ROUNDED))
    first = [section(P, _("Close a period"), icon=ft.Icons.LOCK_ROUNDED),
             muted(P, _("When a month or a year is checked and declared, close it so nothing changes in it by mistake. "
                        "Corrections are then dated after it."), 13), ft.Row(status),
             ft.Row([date_pick(app, _("Close up to"), st, "day"), primary_btn(P, _("Close it"), close, ft.Icons.LOCK_ROUNDED)],
                    spacing=10)]
    if n:
        first.append(muted(P, _("{0} drafts up to that date have to be issued or deleted first.", n), 12.5))
    found = ledger.problems(db)
    opening = core.account_name(db.one("SELECT name FROM biz_accounts WHERE code=?", (core.OPENING,)))
    return [
        card(P, ft.Column(first, spacing=12), hover=False),
        banner(P, ft.Icons.WARNING_AMBER_ROUNDED, P.warn, _("To check in your books"), found) if found else
        banner(P, ft.Icons.VERIFIED_ROUNDED, P.good, _("Your books are consistent"),
               [_("Numbers, balances and closed periods were checked just now.")]),
        card(P, ft.Column([
            section(P, _("Before Lifer"), icon=ft.Icons.HISTORY_ROUNDED),
            muted(P, _("Starting with an existing business? Enter what it already had on the day you start."), 13),
            line(P, _("Money in your cash box and bank"), _("In Cash and bank, choose “Other money in or out”"),
                 on_click=lambda e: app.navigate("cash")),
            line(P, _("Goods in stock"), _("In Products, open the Stock tab and choose a product"), on_click=to_stock),
            line(P, _("Unpaid invoices and bills"), _("Add them one by one, so their payments can be followed"),
                 on_click=lambda e: opening_form(app)),
            line(P, _("Anything else (loans, equipment)"), _("Write an entry against “{0}”", opening),
                 on_click=lambda e: entry_form(app))], spacing=6), hover=False)]


TABS = {"results": (N_("Profit and loss"), results), "sheet": (N_("Balance sheet"), sheet), "owed": (N_("Who owes what"), owed),
        "taxes": (N_("Taxes"), taxes), "journal": (N_("Journal"), journal), "chart": (N_("Accounts list"), chart),
        "closing": (N_("Closing and start"), closing)}


def view(app) -> ft.Control:
    P = app.P
    tab, bar = tabs(app, "accounting_tab", [(k, _(n)) for k, (n, _f) in TABS.items()])
    lock = core.lock_date(app.db)
    return app.scaffold(app.header(_("Accounting"), actions=([pill(
        P, _("Closed up to {0}", iso(lock.isoformat())), P.muted, ft.Icons.LOCK_ROUNDED)] if lock else []) + [
        primary_btn(P, _("New entry"), lambda e: entry_form(app), ft.Icons.ADD_ROUNDED)]), [bar] + TABS[tab][1](app))
