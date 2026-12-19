"""Expenses, transfers, entries by hand, period closing, reports, and the check of the books."""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Iterable, Optional

from ..db import Database, d2s, s2d
from ..i18n import _
from . import core, docs
from .money import Line, Tax, compute

# Accounts that only documents, payments and stock move: an entry by hand would make them disagree with the lists.
MANAGED = (core.RECEIVABLE, core.PAYABLE, core.STOCK)


def _cash(db: Database, cash_id: Optional[int]):
    r = db.one("SELECT * FROM biz_cash_accounts WHERE id=?", (cash_id,)) if cash_id else None
    if r is None:
        raise ValueError(_("Choose a cash or bank account."))
    return r


def _positive(amount: Optional[int]) -> int:
    if not amount or amount <= 0:
        raise ValueError(_("Type an amount above zero."))
    return amount


# ---------------------------------------------------------------- expenses
def split_tax(amount: int, tax: Optional[Tax]) -> tuple[int, int]:
    """(net, tax) of an amount paid that contains the tax."""
    if tax is None:
        return amount, 0
    if tax.kind == "document":
        return amount - tax.rate, tax.rate
    t = compute([Line(1000, amount * 100, taxes=[Tax(tax.id, tax.name, tax.rate, tax.kind, included=True)])])
    return t.net, t.tax


def add_expense(db: Database, cash_id: int, account: str, amount: int, *, day: Optional[date] = None, description: str = "",
                contact_id: Optional[int] = None, tax_id: Optional[int] = None, run_id: Optional[int] = None) -> int:
    _cash(db, cash_id)
    _positive(amount)
    acc = db.one("SELECT type FROM biz_accounts WHERE code=?", (account,))
    if acc is None or (acc["type"] != core.COSTS and account not in (core.SALARIES_DUE, core.CONTRIBUTIONS_DUE, core.TAX_OUT,
                                                                   "1500", "2400")):
        raise ValueError(_("Choose what the money was spent on."))
    tax = core.tax_map(db).get(tax_id) if tax_id else None
    net, part = split_tax(amount, tax)
    if net < 0:
        raise ValueError(_("The tax is more than the amount."))
    return db.x("INSERT INTO biz_expenses(date,contact_id,cash_id,account,description,amount,net,tax,tax_id,tax_name,run_id) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)", (d2s(day or date.today()), contact_id, cash_id, account, description.strip(),
                                                  amount, net, part, tax.id if tax else None, tax.name if tax else "", run_id))


def expenses(db: Database, query: str = "") -> list:
    from ..search import _fold
    rows = db.q("SELECT e.*, c.name AS contact, k.name AS cash, a.name AS name, EXISTS(SELECT 1 FROM biz_expenses r WHERE "
                "r.reverses_id=e.id) AS reversed FROM biz_expenses e LEFT JOIN biz_contacts c ON c.id=e.contact_id "
                "LEFT JOIN biz_cash_accounts k ON k.id=e.cash_id LEFT JOIN biz_accounts a ON a.code=e.account "
                "ORDER BY e.date DESC, e.id DESC")
    words = _fold(query).split()
    return [r for r in rows if all(w in _fold(f"{r['description']} {r['contact'] or ''} {core.account_name(r)}") for w in words)]


def transfer(db: Database, from_id: int, to_id: int, amount: int, day: Optional[date] = None, note: str = "") -> int:
    _cash(db, from_id)
    _cash(db, to_id)
    if from_id == to_id:
        raise ValueError(_("Choose two different accounts."))
    return db.x("INSERT INTO biz_transfers(date,from_id,to_id,amount,note) VALUES(?,?,?,?,?)",
                (d2s(day or date.today()), from_id, to_id, _positive(amount), note.strip()))


# ---------------------------------------------------------------- entries by hand
def add_entry(db: Database, rows: Iterable[tuple[str, int, Optional[int]]], memo: str = "", day: Optional[date] = None,
              kind: str = "manual", reverses_id: Optional[int] = None) -> int:
    """rows: (account code, amount with debit > 0, cash account id for cash and bank). They must add up to zero."""
    rows = [r for r in rows if r[1]]
    if len(rows) < 2:
        raise ValueError(_("An entry needs at least two lines."))
    if sum(r[1] for r in rows):
        raise ValueError(_("Debits and credits must be equal."))
    known = {a["code"] for a in core.accounts(db, active=False)}
    for code, _amount, cash_id in rows:
        if code not in known:
            raise ValueError(_("Choose an account on every line."))
        if code in MANAGED:
            raise ValueError(_("Documents, payments and stock counts change this account; it can't be used here."))
        if (code in (core.CASH, core.BANK)) != bool(cash_id) or \
                (cash_id and (code == core.BANK) != (_cash(db, cash_id)["kind"] == "bank")):
            raise ValueError(_("Choose a cash or bank account."))
    with db.tx() as c:
        eid = c.execute("INSERT INTO biz_entries(date,kind,memo,line_count,reverses_id) VALUES(?,?,?,?,?)",
                        (d2s(day or date.today()), kind, memo.strip(), len(rows), reverses_id)).lastrowid
        for code, amount, cash_id in rows:
            c.execute("INSERT INTO biz_entry_lines(entry_id,account,amount,cash_id) VALUES(?,?,?,?)",
                      (eid, code, amount, cash_id))
    return eid


def cash_code(db: Database, cash_id: int) -> str:
    return core.BANK if _cash(db, cash_id)["kind"] == "bank" else core.CASH


def move_cash(db: Database, cash_id: int, amount: int, other: str, memo: str = "", day: Optional[date] = None,
              kind: str = "manual") -> int:
    """Money in (amount > 0) or out of a cash account, against another ledger account."""
    return add_entry(db, [(cash_code(db, cash_id), amount, cash_id), (other, -amount, None)], memo, day, kind)


def owner_money(db: Database, cash_id: int, amount: int, into: bool, day: Optional[date] = None, memo: str = "") -> int:
    _positive(amount)
    return move_cash(db, cash_id, amount if into else -amount, core.CAPITAL if into else core.DRAWINGS, memo, day, "owner")


def opening_cash(db: Database, cash_id: int, amount: int, day: Optional[date] = None) -> int:
    return move_cash(db, cash_id, amount, core.OPENING, "", day, "opening")


def opening_document(db: Database, kind: str, contact_id: int, amount: int, ref: str, day: date, due: Optional[date] = None) -> int:
    """An invoice or bill from before the business used Lifer, so that its payment can be recorded."""
    if kind not in (docs.INVOICE, docs.BILL):
        raise ValueError(kind)
    _positive(amount)
    did = docs.save_draft(db, kind, [{"item_id": None, "description": _("Balance before Lifer") + (f" · {ref}" if ref else ""),
                                      "qty": 1000, "unit": "", "price": amount * 100, "tax_ids": [], "account": core.OPENING}],
                          contact_id=contact_id, day=day, due=due, ref=ref)
    try:
        docs.issue(db, did, opening=True)
    except Exception:
        docs.delete_draft(db, did)
        raise
    return did


def reverse(db: Database, source: str, row_id: int, day: Optional[date] = None) -> int:
    """Cancel an expense, a transfer or an entry with an opposite record."""
    table = {"expense": "biz_expenses", "transfer": "biz_transfers", "entry": "biz_entries"}[source]
    r = db.one(f"SELECT * FROM {table} WHERE id=?", (row_id,))
    if r is None or r["reverses_id"] or db.scalar(f"SELECT 1 FROM {table} WHERE reverses_id=?", (row_id,)):
        raise ValueError(_("This was already reversed."))
    ds = d2s(max(day or date.today(), s2d(r["date"])))
    if source == "expense":
        return db.x("INSERT INTO biz_expenses(date,contact_id,cash_id,account,description,amount,net,tax,tax_id,tax_name,"
                    "run_id,reverses_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (ds, r["contact_id"], r["cash_id"], r["account"], r["description"], -r["amount"], -r["net"], -r["tax"],
                     r["tax_id"], r["tax_name"], r["run_id"], row_id))
    if source == "transfer":
        return db.x("INSERT INTO biz_transfers(date,from_id,to_id,amount,note,reverses_id) VALUES(?,?,?,?,?,?)",
                    (ds, r["from_id"], r["to_id"], -r["amount"], r["note"], row_id))
    ls = db.q("SELECT account, amount, cash_id FROM biz_entry_lines WHERE entry_id=?", (row_id,))
    return add_entry(db, [(x["account"], -x["amount"], x["cash_id"]) for x in ls], r["memo"], date.fromisoformat(ds), r["kind"],
                     row_id)


def is_reversed(db: Database, source: str, row_id: int) -> bool:
    """True for a record that was reversed, or that is itself a reversal."""
    table = {"expense": "biz_expenses", "transfer": "biz_transfers", "entry": "biz_entries", "payment": "biz_payments"}[source]
    return bool(db.scalar(f"SELECT 1 FROM {table} WHERE reverses_id=? OR (id=? AND reverses_id IS NOT NULL)", (row_id, row_id)))


# ---------------------------------------------------------------- closing
def drafts_before(db: Database, day: date) -> int:
    return db.scalar("SELECT count(*) FROM biz_docs WHERE status='draft' AND kind IN ('invoice','credit','bill','refund') "
                     "AND date<=?", (d2s(day),), 0) + \
        db.scalar("SELECT count(*) FROM biz_payroll_runs WHERE status='draft' AND date<=?", (d2s(day),), 0)


def close_period(db: Database, day: date, note: str = "") -> None:
    """Records dated up to `day` can no longer be added. Nothing is posted: the balance sheet computes the profit."""
    if day >= date.today():
        raise ValueError(_("Only past days can be closed."))
    now = core.lock_date(db)
    if now and day <= now:
        raise ValueError(_("This period is already closed."))
    if drafts_before(db, day):
        raise ValueError(_("Issue or delete the drafts of this period first ({0}).", drafts_before(db, day)))
    db.x("INSERT INTO biz_closings(lock_date,note) VALUES(?,?)", (d2s(day), note.strip()))


def reopen(db: Database, day: Optional[date], note: str = "") -> None:
    """Move the lock back to `day` (None: nothing is closed)."""
    now = core.lock_date(db)
    if now is None or (day and day >= now):
        raise ValueError(_("This period is not closed."))
    db.x("INSERT INTO biz_closings(lock_date,note) VALUES(?,?)", (d2s(day) if day else "", note.strip()))


# ---------------------------------------------------------------- reports
def _by_account(db: Database, start: Optional[date], end: date, types: tuple[str, ...]) -> list[tuple]:
    """(account row, sum of debits minus credits) of the accounts that moved."""
    rows = db.q("SELECT a.*, sum(j.amount) AS amount FROM biz_journal j JOIN biz_accounts a ON a.code=j.account "
                f"WHERE j.date<=? AND j.date>=? AND a.type IN ({','.join('?' * len(types))}) GROUP BY a.code "
                "HAVING sum(j.amount)<>0 ORDER BY a.code", (d2s(end), d2s(start) if start else "", *types))
    return [(r, r["amount"]) for r in rows]


def profit_loss(db: Database, start: date, end: date) -> dict:
    inc = [(a, -x) for a, x in _by_account(db, start, end, (core.INCOME,))]
    out = _by_account(db, start, end, (core.COSTS,))
    ti, to = sum(x for _a, x in inc), sum(x for _a, x in out)
    return {"income": inc, "costs": out, "income_total": ti, "costs_total": to, "profit": ti - to}


def balance_sheet(db: Database, on: date) -> dict:
    assets = _by_account(db, None, on, (core.ASSETS,))
    debts = [(a, -x) for a, x in _by_account(db, None, on, (core.LIABILITIES,))]
    equity = [(a, -x) for a, x in _by_account(db, None, on, (core.EQUITY,))]
    year = profit_loss(db, date(on.year, 1, 1), on)["profit"]
    before = profit_loss(db, date(1, 1, 1), date(on.year - 1, 12, 31))["profit"]
    te = sum(x for _a, x in equity) + year + before
    return {"assets": assets, "liabilities": debts, "equity": equity, "profit_year": year, "profit_before": before,
            "assets_total": sum(x for _a, x in assets), "liabilities_total": sum(x for _a, x in debts), "equity_total": te}


def tax_report(db: Database, start: date, end: date) -> dict:
    """Tax on sales and on purchases per tax, as (name, taxed amount, tax, kind), and the difference to pay.

    Rows are per tax (by id), so renaming a tax keeps one row, shown with its current name. "kind" is percent, fixed or
    document; a document tax (stamp duty) has no taxed amount."""
    known = {t.id: t for t in core.taxes(db, active=False)}

    def add(out: dict, tid, name, kind, base, amount):
        t = known.get(tid)
        x = out.setdefault(tid, [t.name if t else name, 0, 0, t.kind if t else kind])
        x[1] += base
        x[2] += amount

    def rows(kinds, back):
        out: dict = {}
        for r in db.q("SELECT t.tax_id, max(t.name) name, max(t.kind) kind, sum(CASE WHEN d.kind=? THEN -t.base ELSE t.base END) b, "
                      "sum(CASE WHEN d.kind=? THEN -t.amount ELSE t.amount END) t FROM biz_doc_taxes t JOIN biz_docs d "
                      f"ON d.id=t.doc_id WHERE d.status='issued' AND d.kind IN ('{kinds[0]}','{kinds[1]}') AND d.date BETWEEN ? "
                      "AND ? GROUP BY t.tax_id", (back, back, d2s(start), d2s(end))):
            add(out, r["tax_id"], r["name"], r["kind"], r["b"], r["t"])
        return out
    sales, buys = rows(("invoice", "credit"), "credit"), rows(("bill", "refund"), "refund")
    for r in db.q("SELECT tax_id, max(tax_name) name, sum(net) b, sum(tax) t FROM biz_expenses WHERE tax_id IS NOT NULL "
                  "AND date BETWEEN ? AND ? GROUP BY tax_id", (d2s(start), d2s(end))):
        t = known.get(r["tax_id"])
        add(buys, r["tax_id"], r["name"], t.kind if t else "percent", 0 if t and t.kind == "document" else r["b"], r["t"])

    def listed(out: dict) -> list[tuple]:
        return sorted((tuple(v) for v in out.values()), key=lambda v: (v[3] == "document", v[0].casefold()))
    s, b = sum(v[2] for v in sales.values()), sum(v[2] for v in buys.values())
    return {"sales": listed(sales), "purchases": listed(buys), "sales_total": s, "purchases_total": b, "to_pay": s - b}


AGES = (0, 30, 60, 90)


def aged(db: Database, side: str, on: Optional[date] = None) -> list[dict]:
    """Per contact: what is not due yet, then late by 1–30, 31–60, 61–90 and more than 90 days, minus what they have
    in advances and unused credits."""
    on = on or date.today()
    kinds = ("invoice", "credit") if side == "customer" else ("bill", "refund")
    out: dict = {}

    def row(cid):
        if cid not in out:
            c = core.contact(db, cid)
            out[cid] = {"contact_id": cid, "name": c["name"] if c else _("No contact"), "ages": [0] * 5, "credit": 0}
        return out[cid]
    for r in db.q("SELECT * FROM biz_balances WHERE balance<>0 AND kind IN (?,?)", kinds):
        if r["kind"] == kinds[1]:
            row(r["contact_id"])["credit"] += r["balance"]
        else:
            late = (on - s2d(r["due_date"])).days
            row(r["contact_id"])["ages"][0 if late <= 0 else 1 if late <= 30 else 2 if late <= 60 else 3 if late <= 90 else 4] \
                += r["balance"]
    for p in db.q("SELECT p.contact_id, sum(p.amount - coalesce(a.used, 0)) unused FROM biz_payments p LEFT JOIN "
                  "(SELECT payment_id, sum(CASE WHEN credit_id IS NULL THEN amount ELSE -amount END) used FROM biz_allocations "
                  "WHERE payment_id IS NOT NULL GROUP BY payment_id) a ON a.payment_id = p.id WHERE p.side=? "
                  "GROUP BY p.contact_id", (side,)):                  # what payments have not settled yet, per contact
        if p["unused"]:
            row(p["contact_id"])["credit"] += p["unused"]
    for r in out.values():
        r["total"] = sum(r["ages"]) - r["credit"]
    return sorted((r for r in out.values() if any(r["ages"]) or r["credit"]), key=lambda r: -r["total"])


def account_moves(db: Database, code: str, start: Optional[date] = None, end: Optional[date] = None) -> tuple[int, list]:
    """(balance before `start`, rows with a running balance) of a ledger account."""
    start, end = start or date(1, 1, 1), end or date(9999, 12, 31)
    run = before = db.scalar("SELECT sum(amount) FROM biz_journal WHERE account=? AND date<?", (code, d2s(start)), 0)
    out = []
    for r in db.q("SELECT j.*, c.name AS contact FROM biz_journal j LEFT JOIN biz_contacts c ON c.id=j.contact_id "
                  "WHERE j.account=? AND j.date BETWEEN ? AND ? ORDER BY j.date, j.source_id", (code, d2s(start), d2s(end))):
        run += r["amount"]
        out.append({**dict(r), "balance": run})
    return before, out


def journal(db: Database, start: date, end: date) -> list:
    return db.q("SELECT j.*, a.name AS name, c.name AS contact FROM biz_journal j LEFT JOIN biz_accounts a ON a.code=j.account "
                "LEFT JOIN biz_contacts c ON c.id=j.contact_id WHERE j.date BETWEEN ? AND ? "
                "ORDER BY j.date DESC, j.source, j.source_id DESC, j.amount DESC", (d2s(start), d2s(end)))


def cash_moves(db: Database, cash_id: int) -> list:
    """Movements of a cash or bank account, newest first, with a mark on those found on the bank statement."""
    return db.q("SELECT j.*, c.name AS contact, EXISTS(SELECT 1 FROM biz_cleared k WHERE k.source=j.source AND "
                "k.source_id=j.source_id AND k.cash_id=j.cash_id) AS cleared FROM biz_journal j LEFT JOIN biz_contacts c "
                "ON c.id=j.contact_id WHERE j.cash_id=? ORDER BY j.date DESC, j.source_id DESC", (cash_id,))


def set_cleared(db: Database, source: str, source_id: int, cash_id: int, on: bool) -> None:
    db.x("INSERT OR IGNORE INTO biz_cleared(source,source_id,cash_id) VALUES(?,?,?)" if on else
         "DELETE FROM biz_cleared WHERE source=? AND source_id=? AND cash_id=?", (source, source_id, cash_id))


def cleared_balance(db: Database, cash_id: int) -> int:
    return sum(r["amount"] for r in cash_moves(db, cash_id) if r["cleared"])


def months(db: Database, n: int = 6, today: Optional[date] = None) -> list[tuple[date, int, int]]:
    """(first day, income, expenses) of the last n months, the current one included."""
    today = today or date.today()
    firsts, d = [], today.replace(day=1)
    for _i in range(n):
        firsts.append(d)
        d = (d - timedelta(days=1)).replace(day=1)
    firsts.reverse()
    got = {(r["m"], r["type"]): r["s"] for r in db.q(
        "SELECT substr(j.date,1,7) m, a.type, sum(j.amount) s FROM biz_journal j JOIN biz_accounts a ON a.code=j.account "
        "WHERE j.date>=? AND a.type IN ('income','expense') GROUP BY 1,2", (d2s(firsts[0]),))}
    return [(f, -got.get((d2s(f)[:7], "income"), 0), got.get((d2s(f)[:7], "expense"), 0)) for f in firsts]


# ---------------------------------------------------------------- the check of the books
def problems(db: Database) -> list[str]:
    """What cannot happen on one device but can after two devices worked offline and synced. Rows that arrive by sync are
    never refused (the devices would then differ for good), so they are checked here instead.

    The answer is kept until the database changes (sync writes through the same connection), so the dashboard can ask
    on every refresh."""
    from .. import i18n
    key = (db.conn.total_changes, i18n.lang())
    cached = getattr(db, "_problems", None)
    if cached and cached[0] == key:
        return list(cached[1])
    out = _problems(db)
    db._problems = (key, out)
    return list(out)


def _problems(db: Database) -> list[str]:
    out = []
    for r in db.q("SELECT number, count(*) n FROM biz_docs WHERE number<>'' AND kind IN ('invoice','credit') "
                  "AND status='issued' GROUP BY kind, number HAVING n>1"):
        out.append(_("The number {0} was given to {1} documents.", r["number"], r["n"]))
    for r in db.q("SELECT number FROM (SELECT number, date, max(date) OVER (PARTITION BY kind, series, year ORDER BY seq "
                  "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) before FROM biz_docs WHERE status='issued' "
                  "AND kind IN ('invoice','credit') AND series NOT LIKE ?) WHERE date < before", (docs.OPENING_SERIES + "%",)):
        out.append(_("{0} is dated before a document with a lower number.", r["number"]))
    for r in db.q("SELECT d.* FROM biz_docs d WHERE d.status='issued' AND d.line_count<>(SELECT count(*) FROM biz_doc_lines l "
                  "WHERE l.doc_id=d.id)"):
        out.append(_("{0}: some lines have not arrived yet.", r["number"]))
    for r in db.q("SELECT e.* FROM biz_entries e WHERE e.line_count<>(SELECT count(*) FROM biz_entry_lines l "
                  "WHERE l.entry_id=e.id)"):
        out.append(_("The entry of {0} is not complete yet.", r["date"]))
    for r in db.q("SELECT source, source_id, min(date) d, max(memo) memo, sum(amount) s FROM biz_journal GROUP BY source, "
                  "source_id HAVING s<>0"):
        out.append(_("A record of {0} is not balanced ({1}).", r["d"], r["memo"] or r["source"]))
    for r in db.q("SELECT number FROM biz_balances WHERE balance<0"):
        out.append(_("{0} was paid more than its total, probably on two devices.", r["number"]))
    for r in db.q("SELECT s.description, s.qty, sum(l.qty) u FROM biz_doc_lines l JOIN biz_docs d ON d.id=l.doc_id AND "
                  "d.status='issued' JOIN biz_doc_lines s ON s.id=l.source_line_id GROUP BY s.id HAVING u>s.qty"):
        out.append(_("“{0}” was invoiced more than the original document says.", r["description"].splitlines()[0]))
    lock = db.one("SELECT * FROM biz_closings ORDER BY created_at DESC, id DESC LIMIT 1")
    if lock and lock["lock_date"]:
        late = sum(db.scalar(f"SELECT count(*) FROM {t} WHERE {w} date<=? AND {c}>?", (lock["lock_date"], lock["created_at"]), 0)
                   for t, c, w in (("biz_docs", "issued_at", "status='issued' AND kind IN ('invoice','credit','bill','refund') AND"),
                                   ("biz_payments", "created_at", ""), ("biz_expenses", "created_at", ""),
                                   ("biz_entries", "created_at", ""), ("biz_transfers", "created_at", ""),
                                   ("biz_stock_adjustments", "created_at", "")))
        if late:
            out.append(_("{0} records arrived in the closed period from another device.", late))
    return out


# ---------------------------------------------------------------- export
def to_csv(heads: list[str], rows: Iterable[Iterable]) -> bytes:
    """CSV that Excel and LibreOffice open with accents intact. Text that a spreadsheet would run as a formula is quoted."""
    def safe(v):
        s = "" if v is None else str(v)
        return "'" + s if isinstance(v, str) and s[:1] in "=+-@\t\r" and not s.lstrip("+-").replace(".", "", 1).isdigit() else s
    f = io.StringIO()
    w = csv.writer(f)
    w.writerow(heads)
    w.writerows([safe(v) for v in r] for r in rows)
    return b"\xef\xbb\xbf" + f.getvalue().encode("utf-8")


def journal_csv(db: Database, start: date, end: date) -> bytes:
    cur = core.currency(db)
    return to_csv([_("Date"), _("Document"), _("Account"), _("Account name"), _("Contact"), _("Debit"), _("Credit"), _("Note")],
                  ((r["date"], f"{r['source']} {r['source_id']}", r["account"], core.account_name(r) if r["name"] else "",
                    r["contact"] or "", cur.plain(r["amount"]) if r["amount"] > 0 else "",
                    cur.plain(-r["amount"]) if r["amount"] < 0 else "", r["memo"] or "") for r in reversed(journal(db, start, end))))

