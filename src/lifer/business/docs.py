"""Quotes, invoices, purchase orders, bills, credit notes and the payments that settle them.

A document is a draft until it is issued. Issuing gives it its number, copies everything later reports need (contact,
taxes, accounts, stock cost) and locks it. What is wrong in an issued document is corrected by a credit note; a wrong
payment is reversed. Both are new records with their own date."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction
from typing import Optional

from ..db import Database, d2s, now_s, s2d
from ..i18n import N_, _, dt
from . import core
from .money import Line, Totals, amount_of, compute, rnd

QUOTE, INVOICE, CREDIT, ORDER, BILL, REFUND = "quote", "invoice", "credit", "order", "bill", "refund"
SALES_KINDS, BUY_KINDS = (QUOTE, INVOICE, CREDIT), (ORDER, BILL, REFUND)
BOOKED = (INVOICE, CREDIT, BILL, REFUND)          # the ones that go into the books
KIND_NAMES = {QUOTE: N_("Quote"), INVOICE: N_("Invoice"), CREDIT: N_("Credit note"), ORDER: N_("Purchase order"),
              BILL: N_("Supplier bill"), REFUND: N_("Supplier refund")}
NEXT = {QUOTE: INVOICE, ORDER: BILL, INVOICE: CREDIT, BILL: REFUND}   # what each one can be turned into
DRAFT, ISSUED, ACCEPTED, DECLINED, CANCELLED = "draft", "issued", "accepted", "declined", "cancelled"


def side_of(kind: str) -> str:
    return "customer" if kind in SALES_KINDS else "supplier"


def doc(db: Database, doc_id: int):
    return db.one("SELECT d.*, b.balance AS balance FROM biz_docs d LEFT JOIN biz_balances b ON b.doc_id=d.id "
                  "WHERE d.id=?", (doc_id,))


def _need(db: Database, doc_id: int):
    d = doc(db, doc_id)
    if d is None:
        raise ValueError(_("This document no longer exists."))
    return d


def lines(db: Database, doc_id: int) -> list:
    return db.q("SELECT * FROM biz_doc_lines WHERE doc_id=? ORDER BY position, id", (doc_id,))


def doc_taxes(db: Database, doc_id: int) -> list:
    return db.q("SELECT * FROM biz_doc_taxes WHERE doc_id=? ORDER BY tax_id", (doc_id,))


def contact_name(db: Database, d) -> str:
    c = json.loads(d["contact"] or "{}")
    if not c.get("name") and d["contact_id"]:
        c = core.contact(db, d["contact_id"]) or {"name": ""}
    return c["name"] if c and c["name"] else _("No contact")


def title(d) -> str:
    return f"{_(KIND_NAMES[d['kind']])} {d['number']}" if d["number"] else _("{0} (draft)", _(KIND_NAMES[d["kind"]]))


# ---------------------------------------------------------------- drafts
def totals(db: Database, rows: list[dict]) -> tuple[Totals, list[Line]]:
    tx = core.tax_map(db)
    ls = [Line(r["qty"], r["price"], r.get("discount", 0), [tx[i] for i in r.get("tax_ids", []) if i in tx]) for r in rows]
    return compute(ls), ls


def due_for(db: Database, contact_id: Optional[int], day: date) -> date:
    c = core.contact(db, contact_id)
    days = c["terms_days"] if c and c["terms_days"] is not None else int(core.get(db, "biz_terms") or 0)
    return day + timedelta(days=days)


def line_from_item(db: Database, item_id: int, kind: str) -> dict:
    """A document line filled from the catalog."""
    it = core.item(db, item_id)
    buying = kind in BUY_KINDS
    return {"item_id": item_id, "description": it["name"] + (f"\n{it['description']}" if it["description"] else ""),
            "qty": 1000, "unit": it["unit"], "price": it["cost"] if buying else it["price"], "discount": 0,
            "tax_ids": core.ids(it["buy_tax_ids"] if buying else it["tax_ids"]), "source_line_id": None, "account": "",
            "restock": 1}


def line_dict(r) -> dict:
    return {"item_id": r["item_id"], "description": r["description"], "qty": r["qty"], "unit": r["unit"],
            "price": r["price"], "discount": r["discount"], "tax_ids": core.ids(r["tax_ids"]),
            "source_line_id": r["source_line_id"], "account": r["account"], "restock": r["restock"]}


def save_draft(db: Database, kind: str, rows: list[dict], *, doc_id: Optional[int] = None, contact_id: Optional[int] = None,
               day: Optional[date] = None, due: Optional[date] = None, ref: str = "", note: str = "",
               source_id: Optional[int] = None) -> int:
    """Create a draft, or replace the content of one."""
    if kind not in KIND_NAMES:
        raise ValueError(kind)
    day = day or date.today()
    if due and due < day:
        raise ValueError(_("The due date is before the document's date."))
    for r in rows:
        if r["qty"] <= 0:
            raise ValueError(_("Every line needs a quantity above zero."))
        if not 0 <= r.get("discount", 0) <= 100_000 or r["price"] < 0:
            raise ValueError(_("Not a valid number"))
        if not (r.get("description") or "").strip():
            raise ValueError(_("Every line needs a description."))
    t, computed = totals(db, rows)
    head = {"contact_id": contact_id, "date": d2s(day), "due_date": d2s(due) if due else None, "ref": ref.strip(),
            "note": note.strip(), "net": t.net, "tax": t.tax, "total": t.total, "line_count": len(rows)}
    with db.tx() as c:
        if doc_id:
            old = c.execute("SELECT kind, status FROM biz_docs WHERE id=?", (doc_id,)).fetchone()
            if old is None or old["status"] != DRAFT or old["kind"] != kind:
                raise ValueError(_("Only a draft can be edited."))
            c.execute(f"UPDATE biz_docs SET {', '.join(f'{k}=?' for k in head)} WHERE id=?", (*head.values(), doc_id))
            c.execute("DELETE FROM biz_doc_lines WHERE doc_id=?", (doc_id,))
        else:
            head = {"kind": kind, "source_id": source_id, **head}
            doc_id = c.execute(f"INSERT INTO biz_docs({','.join(head)}) VALUES({','.join('?' * len(head))})",
                               tuple(head.values())).lastrowid
        for i, (r, ln) in enumerate(zip(rows, computed)):
            c.execute("INSERT INTO biz_doc_lines(doc_id,position,item_id,description,qty,unit,price,discount,tax_ids,"
                      "account,net,tax,source_line_id,restock) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (doc_id, i, r.get("item_id"), r["description"].strip(), r["qty"], r.get("unit", ""), r["price"],
                       r.get("discount", 0), json.dumps(r.get("tax_ids", [])), r.get("account") or "", ln.net, ln.tax,
                       r.get("source_line_id"), int(bool(r.get("restock", 1)))))
    return doc_id


def delete_draft(db: Database, doc_id: int) -> None:
    with db.tx() as c:
        d = c.execute("SELECT status, number FROM biz_docs WHERE id=?", (doc_id,)).fetchone()
        if d is None or d["status"] != DRAFT:
            raise ValueError(_("Only a draft can be deleted."))
        c.execute("DELETE FROM biz_doc_taxes WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM biz_doc_lines WHERE doc_id=?", (doc_id,))
        c.execute("DELETE FROM biz_docs WHERE id=?", (doc_id,))


# ---------------------------------------------------------------- numbers
def ensure_series(db: Database) -> str:
    """This device's number series: '' for the first synced device, then B, C… so two devices that issue offline
    never give the same number. Called when sync connects or the cloud copy was replaced."""
    dev = db.get_setting("cloud_device")
    mine = db.get_setting("device_series")
    if not dev or db.scalar("SELECT enabled FROM _sync_state WHERE id=1") != 1:
        return mine
    own = db.scalar("SELECT series FROM biz_devices WHERE device=?", (dev,))
    if own is None:
        used = {r[0] for r in db.q("SELECT series FROM biz_devices")}
        own = mine
        if own in used:
            n = 1
            while own in used:
                n += 1
                own = _letters(n)
        db.x("INSERT INTO biz_devices(device,series) VALUES(?,?)", (dev, own))
    if own != mine:
        db.set_setting("device_series", own)
    return own


def _letters(n: int) -> str:
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


OPENING_SERIES = "OB"     # invoices and bills from before Lifer: their own series, so they never break the date order
DATED = (INVOICE, CREDIT)  # numbers that must follow the dates of the documents


def _series(db: Database, opening: bool = False) -> str:
    own = db.get_setting("device_series")
    return OPENING_SERIES + own if opening else own


def _next_number(db: Database, kind: str, day: date, opening: bool = False) -> tuple[str, int, int, str]:
    """(series, year, seq, number). The counter is the highest number given in that year, so a number is never given
    twice."""
    series = _series(db, opening)
    seq = db.scalar("SELECT max(seq) FROM biz_docs WHERE kind=? AND series=? AND year=?", (kind, series, day.year), 0) + 1
    return series, day.year, seq, "-".join(x for x in (core.get(db, f"biz_prefix_{kind}"), series, str(day.year),
                                                       f"{seq:04d}") if x)


# ---------------------------------------------------------------- stock cost
class _Stock:
    """Quantities and values while one document is being issued (an item may be on several lines)."""

    def __init__(self, db: Database):
        self.db, self.seen = db, {}

    def _at(self, item) -> list[int]:
        if item["id"] not in self.seen:
            r = self.db.one("SELECT qty, value FROM biz_stock WHERE item_id=?", (item["id"],))
            self.seen[item["id"]] = [r["qty"], r["value"]] if r else [0, 0]
        return self.seen[item["id"]]

    def take(self, item, qty: int) -> int:
        """Value of `qty` leaving at the average cost. Beyond what is in stock, the usual buying price is used."""
        s = self._at(item)
        have, value = s
        if have <= 0:
            cost = amount_of(qty, item["cost"])
        elif qty >= have:
            cost = value + amount_of(qty - have, item["cost"])
        else:
            cost = rnd(Fraction(value * qty, have))
        s[0] -= qty
        s[1] -= cost
        return cost

    def average(self, item, qty: int) -> int:
        have, value = self._at(item)
        return rnd(Fraction(value * qty, have)) if have > 0 else amount_of(qty, item["cost"])

    def put(self, item, qty: int, value: int) -> None:
        s = self._at(item)
        s[0] += qty
        s[1] += value


def adjust_stock(db: Database, item_id: int, qty: int, reason: str, day: Optional[date] = None, note: str = "",
                 cost: Optional[int] = None) -> int:
    """Add (or take off, when negative) stock outside of a purchase or sale. `cost`: price per unit of what is added."""
    it = core.item(db, item_id)
    if it is None or not it["stocked"]:
        raise ValueError(_("The stock of this product is not tracked."))
    if not qty:
        raise ValueError(_("The quantity doesn't change anything."))
    with db._lock:
        st = _Stock(db)
        if qty < 0:
            value = -st.take(it, -qty)
        else:
            value = amount_of(qty, cost) if cost is not None else st.average(it, qty)
        return db.x("INSERT INTO biz_stock_adjustments(date,item_id,qty,cost_total,reason,note) VALUES(?,?,?,?,?,?)",
                    (d2s(day or date.today()), item_id, qty, value, reason, note.strip()))


def count_stock(db: Database, item_id: int, counted: int, day: Optional[date] = None, note: str = "") -> int:
    """Set the stock to what was counted. Returns the difference."""
    with db._lock:
        diff = counted - (db.scalar("SELECT qty FROM biz_stock WHERE item_id=?", (item_id,), 0))
        if diff:
            adjust_stock(db, item_id, diff, "count", day, note)
        return diff


# ---------------------------------------------------------------- issuing
def used_qty(db: Database, line_id: int, issued_only: bool = True) -> int:
    """How much of a line was already carried to the next document (invoiced, credited…)."""
    return db.scalar("SELECT sum(l.qty) FROM biz_doc_lines l JOIN biz_docs d ON d.id=l.doc_id WHERE l.source_line_id=?"
                     + (" AND d.status='issued'" if issued_only else ""), (line_id,), 0)


def _check_order(db: Database, kind: str, day: date, series: str) -> None:
    """Invoices and credit notes are numbered in the order of their dates: refuse one dated before the last one of its
    series and year (the law of many countries asks for it)."""
    last = db.one("SELECT number, date FROM biz_docs WHERE kind=? AND series=? AND year=? AND status='issued' AND date>? "
                  "ORDER BY date DESC, seq DESC LIMIT 1", (kind, series, day.year, d2s(day)))
    if last:
        raise ValueError(_("{0} is dated {1}. A new one can't be dated before it: the numbers follow the dates.",
                           last["number"], dt(s2d(last["date"]), "%b %d, %Y")))


def issue(db: Database, doc_id: int, opening: bool = False) -> str:
    """Give a draft its number and lock it. Returns the number. `opening`: an invoice or bill from before Lifer, numbered
    in its own series and exempt from the date order."""
    with db.tx() as c:
        d = _need(db, doc_id)
        kind = d["kind"]
        if d["status"] != DRAFT:
            raise ValueError(_("This document is already issued."))
        rows = lines(db, doc_id)
        if not rows:
            raise ValueError(_("Add at least one line first."))
        con = core.contact(db, d["contact_id"])
        if con is None and kind != INVOICE:
            raise ValueError(_("Choose a contact first."))
        day = s2d(d["date"])
        if kind in DATED and not opening:
            _check_order(db, kind, day, _series(db))
        t, computed = totals(db, [line_dict(r) for r in rows])
        _check_source(db, d, rows, t)
        stock = _Stock(db)
        for r, ln in zip(rows, computed):
            it = core.item(db, r["item_id"])
            price_only = kind in (CREDIT, REFUND) and not r["restock"]   # no goods come back or go back
            stocked = int(bool(it and it["stocked"])) if kind in BOOKED and not price_only else 0
            cost = 0
            if stocked:
                if kind == BILL:
                    cost = ln.net
                    stock.put(it, r["qty"], cost)
                elif kind == CREDIT:
                    cost = _returned_cost(db, r, stock, it)
                    stock.put(it, r["qty"], cost)
                else:
                    cost = stock.take(it, r["qty"])
            if side_of(kind) == "customer":
                acc = r["account"] or (it["income_account"] if it else core.SALES)
            elif price_only and it and it["stocked"]:
                acc = core.STOCK_DIFF       # a lower price on goods already received: their cost goes down
            else:
                acc = core.STOCK if stocked else r["account"] or (it["expense_account"] if it else core.OTHER_COSTS)
            c.execute("UPDATE biz_doc_lines SET account=?, stocked=?, net=?, tax=?, cost_total=? WHERE id=?",
                      (acc, stocked, ln.net, ln.tax, cost, r["id"]))
        c.execute("DELETE FROM biz_doc_taxes WHERE doc_id=?", (doc_id,))
        for tax, base, amt in t.taxes:
            c.execute("INSERT INTO biz_doc_taxes(doc_id,tax_id,name,kind,rate,base,amount) VALUES(?,?,?,?,?,?,?)",
                      (doc_id, tax.id, tax.name, tax.kind, tax.rate, base, amt))
        if d["number"] and d["year"] == day.year:                    # a quote or order that was reopened keeps its number
            series, year, seq, number = d["series"], d["year"], d["seq"], d["number"]
        else:
            series, year, seq, number = _next_number(db, kind, day, opening)
        copy = {k: con[k] for k in ("name", "address", "tax_no", "email", "phone", "company")} if con else {}
        due = d["due_date"] or (d2s(due_for(db, d["contact_id"], day)) if kind in (INVOICE, BILL) else None)
        c.execute("UPDATE biz_docs SET status='issued', number=?, series=?, year=?, seq=?, contact=?, due_date=?, net=?, "
                  "tax=?, total=?, line_count=?, issued_at=? WHERE id=?",
                  (number, series, year, seq, json.dumps(copy, ensure_ascii=False), due, t.net, t.tax, t.total, len(rows),
                   now_s(), doc_id))
        if kind == INVOICE and d["source_id"]:
            c.execute("UPDATE biz_docs SET status='accepted' WHERE id=? AND kind='quote' AND status='issued'",
                      (d["source_id"],))
    return number


def _check_source(db: Database, d, rows, t: Totals) -> None:
    """Never invoice a quote line, bill an order line or credit an invoice line for more than there is."""
    per: dict[int, int] = {}
    for r in rows:
        if r["source_line_id"]:
            per[r["source_line_id"]] = per.get(r["source_line_id"], 0) + r["qty"]
    for sid, qty in per.items():
        src = db.one("SELECT qty, description FROM biz_doc_lines WHERE id=?", (sid,))
        if src and qty > src["qty"] - used_qty(db, sid):
            raise ValueError(_("“{0}”: the quantity is more than what is left on the original document.",
                               src["description"].splitlines()[0]))
    if d["kind"] in (CREDIT, REFUND) and d["source_id"]:
        src = _need(db, d["source_id"])
        before = db.scalar("SELECT sum(total) FROM biz_docs WHERE source_id=? AND kind=? AND status='issued'",
                           (src["id"], d["kind"]), 0)
        if t.total > src["total"] - before:
            raise ValueError(_("This is more than what is left of the original document."))


def _returned_cost(db: Database, r, stock: _Stock, it) -> int:
    """Goods that come back return at the cost they left with."""
    src = db.one("SELECT qty, cost_total, stocked FROM biz_doc_lines WHERE id=?", (r["source_line_id"],)) \
        if r["source_line_id"] else None
    if src is None or not src["stocked"]:
        return stock.average(it, r["qty"])
    back = used_qty(db, r["source_line_id"])
    share = lambda q: rnd(Fraction(src["cost_total"] * q, src["qty"]))  # noqa: E731
    return share(back + r["qty"]) - share(back)


def set_status(db: Database, doc_id: int, status: str) -> None:
    """Quotes: accepted / declined. Orders: cancelled. Both: back to draft, while nothing was made from them."""
    d = _need(db, doc_id)
    allowed = {QUOTE: (ISSUED, ACCEPTED, DECLINED, DRAFT), ORDER: (ISSUED, CANCELLED, DRAFT)}.get(d["kind"], ())
    if status not in allowed or d["status"] == DRAFT:
        raise ValueError(_("This document can't change to that state."))
    if status in (DRAFT, DECLINED, CANCELLED) and db.scalar("SELECT 1 FROM biz_docs WHERE source_id=? AND kind=? LIMIT 1",
                                                            (doc_id, NEXT[d["kind"]])):
        raise ValueError(_("Other documents were made from this one."))
    db.x("UPDATE biz_docs SET status=? WHERE id=?", (status, doc_id))


def remaining(db: Database, doc_id: int) -> list[dict]:
    """The lines of a document with the quantity not yet carried to the next one."""
    out = []
    for r in lines(db, doc_id):
        left = r["qty"] - used_qty(db, r["id"])
        if left > 0:
            out.append({**line_dict(r), "qty": left, "source_line_id": r["id"], "restock": 1})
    return out


def progress(db: Database, doc_id: int) -> str:
    """'none' | 'part' | 'all' of a quote or order was invoiced or billed."""
    rows = lines(db, doc_id)
    used = [used_qty(db, r["id"]) for r in rows]
    if not any(used):
        return "none"
    return "all" if all(u >= r["qty"] for u, r in zip(used, rows)) else "part"


def convert(db: Database, doc_id: int) -> int:
    """Quote → invoice, order → bill, invoice → credit note, bill → supplier refund: a new draft with what is left."""
    d = _need(db, doc_id)
    to = NEXT.get(d["kind"])
    if to is None or d["status"] not in (ISSUED, ACCEPTED):
        raise ValueError(_("Issue the document first."))
    rows = remaining(db, doc_id)
    if not rows:
        raise ValueError(_("Nothing is left on this document."))
    if d["kind"] in (QUOTE, ORDER):
        for r in rows:
            r["account"] = ""        # decided when the new document is issued
    else:                            # a credit note or refund: a stamp duty is not charged back unless you add it
        stamps = {t.id for t in core.taxes(db, active=False) if t.kind == "document"}
        for r in rows:
            r["tax_ids"] = [i for i in r["tax_ids"] if i not in stamps]
    today = date.today()
    return save_draft(db, to, rows, contact_id=d["contact_id"], day=today,
                      due=due_for(db, d["contact_id"], today) if to in (INVOICE, BILL) else None,
                      note=d["note"] if to == INVOICE else "", source_id=doc_id)


def duplicate(db: Database, doc_id: int) -> int:
    d = _need(db, doc_id)
    rows = [{**line_dict(r), "source_line_id": None, "account": ""} for r in lines(db, doc_id)]
    today = date.today()
    return save_draft(db, d["kind"], rows, contact_id=d["contact_id"], day=today, note=d["note"],
                      due=due_for(db, d["contact_id"], today) if d["kind"] in (INVOICE, BILL) else None)


# ---------------------------------------------------------------- lists
@dataclass
class Row:
    id: int
    kind: str
    status: str
    number: str
    date: str
    due: Optional[str]
    contact: str
    total: int
    balance: Optional[int]
    ref: str

    @property
    def state(self) -> str:
        """draft | sent | accepted | declined | cancelled | paid | part | late | open | used"""
        if self.status != ISSUED:
            return self.status
        if self.kind not in BOOKED:
            return "sent"
        if self.kind in (CREDIT, REFUND):
            return "used" if not self.balance else "open"
        if self.balance <= 0:
            return "paid"
        if self.due and self.due < d2s(date.today()):
            return "late"
        return "part" if self.balance < self.total else "open"


STATE_NAMES = {"draft": N_("Draft"), "sent": N_("Sent"), "accepted": N_("Accepted"), "declined": N_("Declined"),
               "cancelled": N_("Cancelled"), "paid": N_("Paid"), "part": N_("Partly paid"), "late": N_("Overdue"),
               "open": N_("Open"), "used": N_("Used")}


def listing(db: Database, *kinds: str, contact_id: Optional[int] = None, query: str = "") -> list[Row]:
    from ..search import _fold
    sql = ("SELECT d.id, d.kind, d.status, d.number, d.date, d.due_date, d.total, d.ref, b.balance AS balance, "
           "coalesce(nullif(json_extract(d.contact, '$.name'), ''), c.name) AS name "
           "FROM biz_docs d LEFT JOIN biz_balances b ON b.doc_id=d.id "
           f"LEFT JOIN biz_contacts c ON c.id=d.contact_id WHERE d.kind IN ({','.join('?' * len(kinds))})")
    params: list = list(kinds)
    if contact_id:
        sql += " AND d.contact_id=?"
        params.append(contact_id)
    out = []
    for r in db.q(sql + " ORDER BY d.status='draft' DESC, d.date DESC, d.id DESC", params):
        out.append(Row(r["id"], r["kind"], r["status"], r["number"], r["date"], r["due_date"], r["name"] or _("No contact"), r["total"],
                       r["balance"], r["ref"]))
    words = _fold(query).split()
    return [r for r in out if all(w in _fold(f"{r.number} {r.contact} {r.ref}") for w in words)]


def open_docs(db: Database, kind: str, contact_id: Optional[int] = None) -> list:
    """Issued documents with something left to settle, oldest due first."""
    return db.q("SELECT * FROM biz_balances WHERE kind=? AND balance>0" + (" AND contact_id=?" if contact_id else "") +
                " ORDER BY due_date, doc_id", (kind, contact_id) if contact_id else (kind,))


# ---------------------------------------------------------------- payments
def payment_left(db: Database, payment_id: int) -> int:
    """What is not yet matched to a document (an advance or an overpayment)."""
    return db.scalar("SELECT p.amount - coalesce((SELECT sum(CASE WHEN a.credit_id IS NULL THEN a.amount ELSE -a.amount "
                     "END) FROM biz_allocations a WHERE a.payment_id=p.id), 0) FROM biz_payments p WHERE p.id=?",
                     (payment_id,), 0)


def advances(db: Database, side: str, contact_id: int) -> list:
    """Payments of a contact that still have money not matched to a document: (payment row, amount left)."""
    rows = db.q("SELECT * FROM biz_payments p WHERE side=? AND contact_id IS ? AND amount>0 AND NOT EXISTS "
                "(SELECT 1 FROM biz_payments r WHERE r.reverses_id=p.id) ORDER BY date, id", (side, contact_id))
    return [(r, left) for r in rows if (left := payment_left(db, r["id"])) > 0]


def spread(db: Database, kind: str, contact_id: int, amount: int) -> dict[int, int]:
    """Match an amount with a contact's open documents, oldest due first."""
    out = {}
    for r in open_docs(db, kind, contact_id):
        if amount <= 0:
            break
        out[r["doc_id"]] = min(amount, r["balance"])
        amount -= out[r["doc_id"]]
    return out


def _settle(c, db: Database, day: str, doc_id: int, amount: int, **by) -> None:
    b = db.one("SELECT * FROM biz_balances WHERE doc_id=?", (doc_id,))
    if b is None or b["kind"] not in (INVOICE, BILL):
        raise ValueError(_("This document no longer exists."))
    if not 0 < amount <= b["balance"]:
        raise ValueError(_("{0}: the amount is more than what is left to pay.", b["number"]))
    cols = {"date": day, "doc_id": doc_id, "amount": amount, **by}
    c.execute(f"INSERT INTO biz_allocations({','.join(cols)}) VALUES({','.join('?' * len(cols))})", tuple(cols.values()))


def pay(db: Database, side: str, cash_id: int, amount: int, *, contact_id: Optional[int] = None,
        day: Optional[date] = None, docs: Optional[dict[int, int]] = None, method: str = "", ref: str = "",
        note: str = "") -> int:
    """Record money received from a customer or paid to a supplier. `docs`: document id -> part of the amount.
    What is not matched stays as an advance of the contact."""
    docs = {k: v for k, v in (docs or {}).items() if v}
    if side not in ("customer", "supplier"):
        raise ValueError(side)
    if amount <= 0:
        raise ValueError(_("Type an amount above zero."))
    if sum(docs.values()) > amount:
        raise ValueError(_("The documents add up to more than the payment."))
    if sum(docs.values()) < amount and not contact_id:
        raise ValueError(_("Choose a contact for the part that is not matched to a document."))
    if not db.scalar("SELECT 1 FROM biz_cash_accounts WHERE id=?", (cash_id,)):
        raise ValueError(_("Choose a cash or bank account."))
    ds = d2s(day or date.today())
    with db.tx() as c:
        pid = c.execute("INSERT INTO biz_payments(side,contact_id,cash_id,date,amount,method,ref,note) "
                        "VALUES(?,?,?,?,?,?,?,?)", (side, contact_id, cash_id, ds, amount, method.strip(), ref.strip(),
                                                    note.strip())).lastrowid
        for did, part in docs.items():
            d = _need(db, did)
            if side_of(d["kind"]) != side or (contact_id and d["contact_id"] != contact_id):
                raise ValueError(_("This document belongs to another contact."))
            _settle(c, db, ds, did, part, payment_id=pid)
    return pid


def use_advance(db: Database, payment_id: int, doc_id: int, amount: int, day: Optional[date] = None) -> None:
    p = db.one("SELECT * FROM biz_payments WHERE id=?", (payment_id,))
    d = _need(db, doc_id)
    if p is None or p["contact_id"] != d["contact_id"] or p["side"] != side_of(d["kind"]):
        raise ValueError(_("This document belongs to another contact."))
    with db.tx() as c:
        if amount > payment_left(db, payment_id):
            raise ValueError(_("This is more than what is left of the payment."))
        _settle(c, db, d2s(day or date.today()), doc_id, amount, payment_id=payment_id)


def use_credit(db: Database, credit_id: int, doc_id: int, amount: int, day: Optional[date] = None) -> None:
    """Pay (part of) an invoice with a credit note, or a bill with a supplier refund."""
    cr, d = _need(db, credit_id), _need(db, doc_id)
    if cr["kind"] not in (CREDIT, REFUND) or side_of(cr["kind"]) != side_of(d["kind"]) or cr["contact_id"] != d["contact_id"]:
        raise ValueError(_("This document belongs to another contact."))
    with db.tx() as c:
        if amount > (doc(db, credit_id)["balance"] or 0):
            raise ValueError(_("This is more than what is left of the credit."))
        _settle(c, db, d2s(day or date.today()), doc_id, amount, credit_id=credit_id)


def pay_back(db: Database, credit_id: int, cash_id: int, amount: int, day: Optional[date] = None, note: str = "") -> int:
    """Give a customer their money back for a credit note (or receive it from a supplier)."""
    cr = _need(db, credit_id)
    if cr["kind"] not in (CREDIT, REFUND) or not 0 < amount <= (cr["balance"] or 0):
        raise ValueError(_("This is more than what is left of the credit."))
    ds = d2s(day or date.today())
    with db.tx() as c:
        pid = c.execute("INSERT INTO biz_payments(side,contact_id,cash_id,date,amount,note) VALUES(?,?,?,?,?,?)",
                        (side_of(cr["kind"]), cr["contact_id"], cash_id, ds, -amount, note.strip())).lastrowid
        c.execute("INSERT INTO biz_allocations(date,payment_id,credit_id,amount) VALUES(?,?,?,?)", (ds, pid, credit_id, amount))
    return pid


def write_off(db: Database, doc_id: int, amount: int, day: Optional[date] = None, account: str = "") -> None:
    """Give up on (part of) what is left to pay on an invoice, or drop a small difference on a bill."""
    d = _need(db, doc_id)
    acc = account or (core.BAD_DEBTS if d["kind"] == INVOICE else core.OTHER_INCOME)
    with db.tx() as c:
        _settle(c, db, d2s(day or date.today()), doc_id, amount, account=acc)


def reverse_payment(db: Database, payment_id: int, day: Optional[date] = None, note: str = "") -> int:
    """Cancel a payment recorded by mistake with an opposite one: its documents are to be paid again."""
    p = db.one("SELECT * FROM biz_payments WHERE id=?", (payment_id,))
    if p is None or p["reverses_id"] or db.scalar("SELECT 1 FROM biz_payments WHERE reverses_id=?", (payment_id,)):
        raise ValueError(_("This payment was already reversed."))
    ds = d2s(max(day or date.today(), s2d(p["date"])))
    with db.tx() as c:
        pid = c.execute("INSERT INTO biz_payments(side,contact_id,cash_id,date,amount,method,ref,note,reverses_id) "
                        "VALUES(?,?,?,?,?,?,?,?,?)", (p["side"], p["contact_id"], p["cash_id"], ds, -p["amount"], p["method"],
                                                      p["ref"], note.strip(), payment_id)).lastrowid
        for a in db.q("SELECT * FROM biz_allocations WHERE payment_id=?", (payment_id,)):
            c.execute("INSERT INTO biz_allocations(date,doc_id,payment_id,credit_id,amount) VALUES(?,?,?,?,?)",
                      (ds, a["doc_id"], pid, a["credit_id"], -a["amount"]))
    return pid


def settlements(db: Database, doc_id: int) -> list:
    """What settled a document (or what a credit note was used for), newest first, reversals left out."""
    return db.q("SELECT a.*, p.reverses_id AS pay_reverses, p.method, k.name AS cash, c.number AS credit_number, "
                "d.number AS doc_number FROM biz_allocations a LEFT JOIN biz_payments p ON p.id=a.payment_id "
                "LEFT JOIN biz_cash_accounts k ON k.id=p.cash_id LEFT JOIN biz_docs c ON c.id=a.credit_id "
                "LEFT JOIN biz_docs d ON d.id=a.doc_id WHERE (a.doc_id=? OR a.credit_id=?) AND a.reverses_id IS NULL "
                "AND p.reverses_id IS NULL AND NOT EXISTS (SELECT 1 FROM biz_allocations r WHERE r.reverses_id=a.id) "
                "AND NOT EXISTS (SELECT 1 FROM biz_payments r WHERE r.reverses_id=a.payment_id) "
                "ORDER BY a.date DESC, a.id DESC", (doc_id, doc_id))


def unsettle(db: Database, allocation_id: int, day: Optional[date] = None) -> None:
    """Take back a write-off, a used credit, or the match of a payment with a document (the payment itself stays)."""
    a = db.one("SELECT * FROM biz_allocations WHERE id=?", (allocation_id,))
    if a is None or a["doc_id"] is None or allocation_id not in {r["id"] for r in settlements(db, a["doc_id"])}:
        raise ValueError(_("This was already reversed."))
    db.x("INSERT INTO biz_allocations(date,doc_id,payment_id,credit_id,account,amount,reverses_id) VALUES(?,?,?,?,?,?,?)",
         (d2s(max(day or date.today(), s2d(a["date"]))), a["doc_id"], a["payment_id"], a["credit_id"], a["account"],
          -a["amount"], allocation_id))


def payments(db: Database, side: str = "", contact_id: Optional[int] = None, doc_id: Optional[int] = None) -> list:
    where, params = ["1=1"], []
    if side:
        where.append("p.side=?")
        params.append(side)
    if contact_id:
        where.append("p.contact_id=?")
        params.append(contact_id)
    if doc_id:
        where.append("p.id IN (SELECT payment_id FROM biz_allocations WHERE doc_id=? OR credit_id=?)")
        params += [doc_id, doc_id]
    return db.q("SELECT p.*, c.name AS contact, k.name AS cash, EXISTS(SELECT 1 FROM biz_payments r WHERE "
                "r.reverses_id=p.id) AS reversed FROM biz_payments p LEFT JOIN biz_contacts c ON c.id=p.contact_id "
                f"LEFT JOIN biz_cash_accounts k ON k.id=p.cash_id WHERE {' AND '.join(where)} "
                "ORDER BY p.date DESC, p.id DESC", params)


def contact_balance(db: Database, contact_id: int) -> tuple[int, int]:
    """(what they owe us, what we owe them), advances and unused credits taken off."""
    r = db.one("SELECT coalesce(sum(CASE WHEN account='1100' THEN amount END), 0), "
               "coalesce(sum(CASE WHEN account='2000' THEN -amount END), 0) FROM biz_journal WHERE contact_id=?",
               (contact_id,))
    return r[0], r[1]


def overdue(db: Database, on: Optional[date] = None) -> list:
    return db.q("SELECT b.*, c.name AS contact FROM biz_balances b LEFT JOIN biz_contacts c ON c.id=b.contact_id "
                "WHERE b.kind='invoice' AND b.balance>0 AND b.due_date<? ORDER BY b.due_date", (d2s(on or date.today()),))
