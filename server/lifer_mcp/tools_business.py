"""Business account tools: setup, contacts, products and stock, documents, payments, expenses, the books, reports,
payroll and employee work. Every rule is the app's own (src/lifer/business); these functions only translate
arguments and results.

Amounts go in and out as decimal strings in the account's currency ("1250.50"), quantities as decimals ("1.5"), rates
as percents ("19"), leave as days ("1.5"). Every tool that writes to the books takes `confirm`: without it, the same
domain function runs on an in-memory copy of the account and the tool returns what it would change."""
import json
from datetime import date, timedelta
from typing import Annotated, Any, Callable, Literal, Optional, Union

from mcp.server.mcpserver import MCPServer
from pydantic import BaseModel, Field

from lifer.business import core, docs, hr, ledger, money, pdf, work
from lifer.business.money import Currency
from lifer.db import BUSINESS, Database, d2s
from lifer.i18n import stored

from . import dryrun
from .common import AccountArg, ConfirmArg, Ctx, DateArg, need, pday, register, today_or

PRIORITY = ["urgent", "high", "medium", "low"]
WEEK = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
Num = Union[str, float, int]
AmountArg = Annotated[Num, Field(description="An amount in the account's currency, like \"1250.50\".")]
CashArg = Annotated[Optional[Union[int, str]], Field(
    description="Cash or bank account: id or name (see get_business_settings). May be left out when there is only one.")]
ContactArg = Annotated[Union[int, str], Field(description="Contact id or name.")]
KindArg = Literal["quote", "invoice", "credit", "order", "bill", "refund"]
NOTHING_SAVED = "Nothing was saved. Show this to the user and call again with confirm=true once they agree."


# ---- arguments ------------------------------------------------------------------------------
class LineSpec(BaseModel):
    """A document line. With `item`, the missing fields come from the catalog (name, price, taxes, unit)."""
    item: Optional[Union[int, str]] = Field(None, description="Product or service: id, name or reference (SKU).")
    description: Optional[str] = None
    qty: Num = Field("1", description="Quantity, like \"2\" or \"1.5\".")
    price: Optional[Num] = Field(None, description="Unit price before tax (unless the tax is included in prices).")
    discount_percent: Num = "0"
    taxes: Optional[list[Union[int, str]]] = Field(None, description="Tax ids or names. Left out: the item's usual "
                                                                     "taxes, or none.")
    unit: Optional[str] = None
    account: Optional[str] = Field(None, description="Ledger account code for this line (rarely needed; issuing "
                                                     "picks the usual one).")
    restock: bool = Field(True, description="Credit notes and supplier refunds only: false when no goods come back "
                                            "(a lower price only).")


class DocPart(BaseModel):
    doc_id: int
    amount: Num


class EntryLine(BaseModel):
    account: str = Field(description="Ledger account code or name.")
    debit: Optional[Num] = None
    credit: Optional[Num] = None
    cash: Optional[Union[int, str]] = Field(None, description="For the cash (1000) and bank (1010) accounts: which "
                                                              "cash or bank account.")


class BonusSpec(BaseModel):
    employee: Union[int, str]
    amount: Num


# ---- conversions ------------------------------------------------------------------------------
def _num(x: Optional[Num], scale: int, what: str) -> Optional[int]:
    if x is None or (isinstance(x, str) and not x.strip()):
        return None
    if isinstance(x, float):
        x = repr(x)
    v = money.parse(str(x), scale)
    if v is None:
        raise ValueError(f"{what}: {x!r} is not a number this account can hold (too many decimals?).")
    return v


def _qty(x: Num, what: str = "Quantity") -> int:
    return need(_num(x, money.QTY, what), what)


def _rate(x: Num, what: str = "Rate") -> int:
    return need(_num(x, money.RATE, what), what)


def _half_days(x: Optional[Num]) -> Optional[int]:
    return _num(x, 2, "Days")


def _days(half: Optional[int]) -> Optional[str]:
    return None if half is None else money.plain(half * 5, 10)


def _qty_s(q: Optional[int]) -> Optional[str]:
    return None if q is None else money.fmt_qty(q)


def _ids(x) -> list[int]:
    return core.ids(x) if isinstance(x, str) or x is None else list(x)


def _weekdays(days) -> list[int]:
    out = []
    for d in days:
        if isinstance(d, int) or str(d).isdigit():
            out.append(int(d))
            continue
        key = str(d).strip().casefold()[:3]
        hit = next((i for i, w in enumerate(WEEK) if w.startswith(key)), None)
        if hit is None or len(key) < 3:
            raise ValueError(f"Not a weekday: {d!r}")
        out.append(hit)
    return out


def setup(server: MCPServer, ctx: Ctx) -> None:
    hub = ctx.hub

    # ---- helpers -------------------------------------------------------------------------
    class Biz:
        """One account opened for a call: the database, its currency, and lookups by id or name."""

        def __init__(self, account: Optional[str], sync: bool = True):
            acc, self.db = hub.get(account, BUSINESS)
            self.aid = acc.id
            if sync:
                hub.fresh(acc.id)
            self.cur: Currency = core.currency(self.db)

        # amounts
        def amt(self, x: Optional[Num], what: str = "Amount") -> Optional[int]:
            return _num(x, self.cur.unit, what)

        def need_amt(self, x: Optional[Num], what: str = "Amount") -> int:
            return need(self.amt(x, what), what)

        def price(self, x: Optional[Num], what: str = "Price") -> Optional[int]:
            return _num(x, self.cur.unit * money.PRICE, what)

        def m(self, v: Optional[int]) -> Optional[str]:
            return None if v is None else self.cur.plain(v)

        def p(self, v: Optional[int]) -> Optional[str]:
            return None if v is None else self.cur.plain_price(v)

        # lookups
        def _pick(self, rows: list, ref, what: str, keys=("name",)) -> Any:
            if ref is None or (isinstance(ref, str) and not ref.strip()):
                raise ValueError(f"Choose a {what}.")
            if isinstance(ref, int) or str(ref).strip().isdigit():
                hit = next((r for r in rows if r["id"] == int(ref)), None)
                if hit is not None:
                    return hit
            want = str(ref).strip().casefold()
            exact = [r for r in rows if any((r[k] or "").casefold() == want for k in keys)]
            if len(exact) == 1:
                return exact[0]
            part = exact or [r for r in rows if any(want in (r[k] or "").casefold() for k in keys)]
            if len(part) == 1:
                return part[0]
            names = ", ".join(f"{r['name']} (id {r['id']})" for r in (part or rows)[:20])
            raise ValueError(f"{'Several' if part else 'No'} {what}s match {ref!r}. "
                             f"{'Candidates' if part else 'Known'}: {names or 'none yet'}.")

        def contact(self, ref) -> Any:
            return self._pick(core.contacts(self.db, active=False), ref, "contact")

        def item(self, ref) -> Any:
            return self._pick(core.items(self.db, active=False), ref, "product or service", ("name", "sku"))

        def employee(self, ref) -> Any:
            return self._pick(hr.employees(self.db, None), ref, "employee")

        def cash(self, ref) -> Any:
            rows = core.cash_accounts(self.db)
            if ref is None and len(rows) == 1:
                return rows[0]
            if ref is None:
                raise ValueError("Choose a cash or bank account: " + ", ".join(f"{r['name']} (id {r['id']})" for r in rows)
                                 if rows else "Create a cash or bank account first (save_cash_account).")
            return self._pick(rows, ref, "cash or bank account")

        def account_code(self, ref: str) -> str:
            rows = core.accounts(self.db, active=False)
            s = str(ref).strip()
            if any(a["code"] == s for a in rows):
                return s
            want = s.casefold()
            hits = [a for a in rows if core.account_name(a).casefold() == want or a["name"].casefold() == want] or \
                [a for a in rows if want in core.account_name(a).casefold()]
            if len(hits) == 1:
                return hits[0]["code"]
            raise ValueError(f"No single ledger account matches {ref!r}. "
                             + ", ".join(f"{a['code']} {core.account_name(a)}" for a in (hits or rows)))

        def tax_ids(self, refs) -> list[int]:
            taxes = core.taxes(self.db, active=False)
            out = []
            for ref in refs or []:
                if isinstance(ref, int) or str(ref).isdigit():
                    t = next((t for t in taxes if t.id == int(ref)), None)
                else:
                    t = next((t for t in taxes if t.name.casefold() == str(ref).strip().casefold()), None)
                if t is None:
                    raise ValueError(f"No tax {ref!r}. Taxes: " +
                                     (", ".join(f"{t.name} (id {t.id})" for t in taxes) or "none yet (save_tax)"))
                out.append(t.id)
            return out

        def doc(self, doc_id: int):
            return need(docs.doc(self.db, doc_id), f"Document {doc_id}")

        # results
        def fmt_row(self, name: str, r: dict) -> dict:
            """Rows of a preview, in the account's units."""
            if name == "journal":
                a = r.pop("amount")
                r["account_name"] = stored(r["account_name"] or "")
                return {**r, "debit": self.m(a) if a > 0 else None, "credit": self.m(-a) if a < 0 else None}
            for k in ("total", "value", "gross", "net"):
                if k in r and r[k] is not None:
                    r[k] = self.m(r[k])
            if "qty" in r:
                r["qty"] = _qty_s(r["qty"])
            return r

        def books(self, fn: Callable[[Database], Any], confirm: bool) -> dict:
            """Run `fn` for real (confirm) or on a copy, with the changes to the books it makes."""
            if not confirm:
                result, changes = dryrun.preview(self.db, fn, dryrun.BOOKS, self.fmt_row)
                return {"preview": {"result": result, "changes": changes, "note": NOTHING_SAVED}}
            result = fn(self.db)
            hub.changed(self.aid)
            return {"done": result}

        def wrote(self) -> None:
            hub.changed(self.aid)

        # documents
        def doc_line(self, r) -> dict:
            tx = core.tax_map(self.db)
            out = {"line_id": r["id"], "description": r["description"], "qty": _qty_s(r["qty"]), "unit": r["unit"],
                   "price": self.p(r["price"]), "net": self.m(r["net"]), "tax": self.m(r["tax"]),
                   "taxes": [tx[i].name for i in core.ids(r["tax_ids"]) if i in tx]}
            if r["discount"]:
                out["discount_percent"] = money.plain(r["discount"], money.RATE)
            if r["item_id"]:
                out["item_id"] = r["item_id"]
            if r["account"]:
                out["account"] = r["account"]
            return out

        def doc_head(self, d, db: Optional[Database] = None) -> dict:
            row = docs.Row(d["id"], d["kind"], d["status"], d["number"], d["date"], d["due_date"], "", d["total"],
                           d["balance"], d["ref"])
            out = {"id": d["id"], "kind": d["kind"], "number": d["number"] or None, "state": row.state,
                   "date": d["date"], "due": d["due_date"], "contact_id": d["contact_id"],
                   "contact": docs.contact_name(db or self.db, d), "net": self.m(d["net"]), "tax": self.m(d["tax"]),
                   "total": self.m(d["total"])}
            if d["balance"] is not None:
                out["left_to_pay" if d["kind"] in (docs.INVOICE, docs.BILL) else "left_to_use"] = self.m(d["balance"])
            for k in ("ref", "note"):
                if d[k]:
                    out[k] = d[k]
            if d["source_id"]:
                out["made_from"] = d["source_id"]
            return out

        def document(self, doc_id: int) -> dict:
            d = self.doc(doc_id)
            out = self.doc_head(d)
            rows = docs.lines(self.db, doc_id)
            out["lines"] = [self.doc_line(r) for r in rows]
            if d["status"] != docs.DRAFT:
                out["taxes"] = [{"name": t["name"], "base": self.m(t["base"]) if t["kind"] != "document" else None,
                                 "amount": self.m(t["amount"])} for t in docs.doc_taxes(self.db, doc_id)]
            else:
                t, _ls = docs.totals(self.db, [docs.line_dict(r) for r in rows])
                out["taxes"] = [{"name": tax.name, "base": self.m(base), "amount": self.m(a)} for tax, base, a in t.taxes]
            if d["kind"] in docs.BOOKED and d["status"] == docs.ISSUED:
                out["settlements"] = [self.settlement(a) for a in docs.settlements(self.db, doc_id)]
            if d["kind"] in (docs.QUOTE, docs.ORDER) and d["status"] != docs.DRAFT:
                out["carried_over"] = docs.progress(self.db, doc_id)
            made = self.db.q("SELECT id, kind, status, number FROM biz_docs WHERE source_id=? ORDER BY id", (doc_id,))
            if made:
                out["made_into"] = [dict(r) for r in made]
            if docs.NEXT.get(d["kind"]) and d["status"] in (docs.ISSUED, docs.ACCEPTED):
                out["can_convert_to"] = docs.NEXT[d["kind"]]
            return out

        def settlement(self, a) -> dict:
            if a["credit_id"] and a["doc_id"]:
                how = f"credit {a['credit_number']}"
            elif a["account"]:
                how = f"written off to {a['account']}"
            elif a["payment_id"] and not a["doc_id"]:
                how = "paid back"
            else:
                how = f"payment {a['payment_id']}" + (f" ({a['cash']})" if a["cash"] else "")
            return {"allocation_id": a["id"], "date": a["date"], "amount": self.m(a["amount"]), "by": how,
                    "doc_number": a["doc_number"]}

        def lines(self, kind: str, specs: list[LineSpec]) -> list[dict]:
            if not specs:
                raise ValueError("Add at least one line.")
            rows = []
            for s in specs:
                base = {"item_id": None, "description": "", "qty": 1000, "unit": "", "price": 0, "discount": 0,
                        "tax_ids": [], "source_line_id": None, "account": "", "restock": 1}
                if s.item is not None:
                    base = docs.line_from_item(self.db, self.item(s.item)["id"], kind)
                    base["description"] = base["description"].strip()
                elif s.price is None:
                    raise ValueError(f"Line {s.description!r}: give a price or an item.")
                if s.description is not None:
                    base["description"] = s.description
                base["qty"] = _qty(s.qty)
                if s.price is not None:
                    base["price"] = need(self.price(s.price), "Price")
                base["discount"] = _rate(s.discount_percent, "Discount")
                if s.taxes is not None:
                    base["tax_ids"] = self.tax_ids(s.taxes)
                if s.unit is not None:
                    base["unit"] = s.unit
                if s.account:
                    base["account"] = self.account_code(s.account)
                base["restock"] = int(s.restock)
                rows.append(base)
            return rows

        # people and items
        def contact_out(self, r, deep: bool = False) -> dict:
            out = {k: r[k] for k in ("id", "name", "email", "phone", "address", "tax_no", "note") if r[k]}
            out["roles"] = [k for k in ("customer", "supplier") if r[k]]
            if r["company"]:
                out["company"] = True
            if r["terms_days"] is not None:
                out["payment_terms_days"] = r["terms_days"]
            if not r["active"]:
                out["archived"] = True
            owe_us, we_owe = docs.contact_balance(self.db, r["id"])
            out["owes_us"], out["we_owe"] = self.m(owe_us), self.m(we_owe)
            if deep:
                out["open_documents"] = [
                    {"id": d["doc_id"], "kind": d["kind"], "number": d["number"], "due": d["due_date"],
                     "total": self.m(d["total"]), "left": self.m(d["balance"])}
                    for k in docs.BOOKED for d in docs.open_docs(self.db, k, r["id"])]
                out["unmatched_payments"] = [{"payment_id": p["id"], "date": p["date"], "left": self.m(left)}
                                             for side in ("customer", "supplier") for p, left in
                                             docs.advances(self.db, side, r["id"])]
                out["recent_documents"] = [self.row_out(x) for x in docs.listing(
                    self.db, *docs.KIND_NAMES, contact_id=r["id"])[:15]]
            return out

        def item_out(self, r) -> dict:
            tx = core.tax_map(self.db)
            out = {"id": r["id"], "type": r["type"], "name": r["name"], "price": self.p(r["price"]),
                   "cost": self.p(r["cost"]), "sale_taxes": [tx[i].name for i in _ids(r["tax_ids"]) if i in tx],
                   "purchase_taxes": [tx[i].name for i in _ids(r["buy_tax_ids"]) if i in tx]}
            for k in ("sku", "unit", "description"):
                if r[k]:
                    out[k] = r[k]
            if r["stocked"]:
                out["stock"] = {"on_hand": _qty_s(r["on_hand"] or 0), "value": self.m(r["stock_value"] or 0)}
                if r["reorder_qty"]:
                    out["stock"]["alert_at"] = _qty_s(r["reorder_qty"])
                    out["stock"]["low"] = (r["on_hand"] or 0) <= r["reorder_qty"]
            if not r["active"]:
                out["archived"] = True
            return out

        def row_out(self, x: docs.Row) -> dict:
            out = {"id": x.id, "kind": x.kind, "number": x.number or None, "state": x.state, "date": x.date,
                   "due": x.due, "contact": x.contact, "total": self.m(x.total)}
            if x.balance is not None:
                out["left"] = self.m(x.balance)
            if x.ref:
                out["ref"] = x.ref
            return out

        def link(self, what: str, ref: int) -> str:
            if ctx.store is None:
                raise ValueError("Downloads are not available on this server.")
            tok = ctx.store.add_download(self.aid, what, ref)
            return f"{ctx.public_url}/files/{tok}"

    def accounts_out(rows) -> list:
        return [{"code": a["code"], "name": core.account_name(a), "type": a["type"],
                 **({"used_by_lifer": True} if a["system"] else {}), **({} if a["active"] else {"inactive": True})}
                for a in rows]

    def amount_rows(b: Biz, pairs) -> list:
        return [{"code": a["code"], "name": core.account_name(a), "amount": b.m(x)} for a, x in pairs]

    def rate_text(b: Biz, kind: str, rate: int) -> str:
        return money.plain(rate, money.RATE) + "%" if kind == "percent" else b.m(rate)

    # ================================================================ overview and setup
    @register(server, read=True, title="Business overview")
    def business_overview(account: AccountArg = None) -> dict:
        """The business at a glance: cash and bank balances, what customers owe and what is owed to suppliers,
        overdue invoices, bills due within a week, this month's result, the last 6 months, drafts to finish, low
        stock, late employee tasks, leave requests and any problem found in the books. Start here."""
        b = Biz(account)
        db, today = b.db, date.today()
        month = ledger.profit_loss(db, today.replace(day=1), today)
        drafts = db.q("SELECT kind, count(*) n FROM biz_docs WHERE status='draft' GROUP BY kind")
        low = [i for i in core.items(db, core.PRODUCT) if i["stocked"] and i["reorder_qty"] and
               (i["on_hand"] or 0) <= i["reorder_qty"]]
        return {
            "business": core.get(db, "biz_name") or hub.title(hub.find(b.aid)), "today": today,
            "set_up": core.get(db, "biz_ready") == "1", "currency": b.cur.code,
            "cash": [{"id": c["id"], "name": c["name"], "kind": c["kind"], "balance": b.m(c["balance"])}
                     for c in core.cash_accounts(db)],
            "customers_owe": b.m(sum(r["total"] for r in ledger.aged(db, "customer"))),
            "we_owe_suppliers": b.m(sum(r["total"] for r in ledger.aged(db, "supplier"))),
            "overdue_invoices": [{"id": r["doc_id"], "number": r["number"], "contact": r["contact"],
                                  "due": r["due_date"], "left": b.m(r["balance"])} for r in docs.overdue(db)][:20],
            "bills_due_within_7_days": [{"id": r["doc_id"], "number": r["number"], "due": r["due_date"],
                                         "left": b.m(r["balance"])} for r in docs.open_docs(db, docs.BILL)
                                        if r["due_date"] <= d2s(today + timedelta(days=7))],
            "this_month": {"income": b.m(month["income_total"]), "costs": b.m(month["costs_total"]),
                           "profit": b.m(month["profit"])},
            "last_6_months": [{"month": f.strftime("%Y-%m"), "income": b.m(i), "costs": b.m(c)}
                              for f, i, c in ledger.months(db, 6)],
            "drafts": {r["kind"]: r["n"] for r in drafts},
            "low_stock": [{"id": i["id"], "name": i["name"], "on_hand": _qty_s(i["on_hand"] or 0)} for i in low],
            "late_employee_tasks": len(work.late(db)),
            "leave_requests": [{"leave_id": x["id"], "employee": x["name"], "start": x["start_date"],
                                "end": x["end_date"]} for x in hr.leaves(db) if x["status"] == "requested"],
            "closed_until": core.lock_date(db),
            "problems_in_books": ledger.problems(db),
        }

    @register(server, read=True, title="Business settings")
    def get_business_settings(account: AccountArg = None) -> dict:
        """Business details, currency, document number prefixes, working days, taxes, cash and bank accounts, the
        chart of ledger accounts and the payroll rules."""
        b = Biz(account)
        db = b.db
        keys = ("biz_name", "biz_address", "biz_phone", "biz_email", "biz_tax_no", "biz_terms", "biz_footer")
        active_taxes = {t.id for t in core.taxes(db)}
        return {
            "details": {k[4:]: core.get(db, k) for k in keys},
            "set_up": core.get(db, "biz_ready") == "1",
            "currency": {"code": b.cur.code, "decimals": b.cur.decimals, "can_change": not core.has_amounts(db)},
            "number_prefixes": {k: core.get(db, f"biz_prefix_{k}") for k in docs.KIND_NAMES},
            "workdays": [WEEK[d] for d in sorted(core.workdays_set(db))],
            "taxes": [{"id": t.id, "name": t.name, "kind": t.kind, "rate": rate_text(b, t.kind, t.rate),
                       "included_in_prices": t.included, "compound": t.compound, "active": t.id in active_taxes}
                      for t in core.taxes(db, active=False)],
            "cash_accounts": [{"id": c["id"], "name": c["name"], "kind": c["kind"], "balance": b.m(c["balance"]),
                               **({} if c["active"] else {"inactive": True})} for c in core.cash_accounts(db, False)],
            "ledger_accounts": accounts_out(core.accounts(db, active=False)),
            "payroll_rules": [{"id": r["id"], "name": r["name"], "side": r["side"], "kind": r["kind"],
                               "rate": rate_text(b, r["kind"], r["rate"]), **({} if r["active"] else {"inactive": True})}
                              for r in hr.rules(db, active=False)],
            "closed_until": core.lock_date(db),
        }

    @register(server, title="Set up a business")
    def setup_business(name: str,
                       currency: Annotated[str, Field(description="Three-letter code, like EUR, USD, TND.")],
                       decimals: Annotated[Optional[int], Field(ge=0, le=3, description="Left out: the usual number "
                                                                "for this currency.")] = None,
                       tax_name: Annotated[str, Field(description="The usual sales tax (VAT…), if any.")] = "",
                       tax_rate_percent: Optional[Num] = None,
                       bank_account: Annotated[bool, Field(description="Also create a bank account next to the "
                                                                       "cash box.")] = True,
                       workdays: Annotated[list[Union[int, str]], Field(description="Working days (0 = Monday, or "
                                                                        "names); payroll and leave count them.")]
                       = [0, 1, 2, 3, 4],
                       account: AccountArg = None) -> dict:
        """The first setup of a new business account, as the app's setup guide does it: name, currency (fixed once
        amounts exist), usual tax, working week, a cash box and a bank account. The app then skips its own guide."""
        b = Biz(account)
        db = b.db
        rate = _rate(tax_rate_percent, "Tax rate") if tax_rate_percent not in (None, "") else None
        if not name.strip():
            raise ValueError("Give it a name.")
        core.set_currency(db, currency, decimals)
        core.put(db, "biz_name", name.strip())
        core.set_workdays(db, _weekdays(workdays))
        if rate is not None and not core.taxes(db, active=False):
            core.save_tax(db, tax_name.strip() or f"Tax {money.fmt_rate(rate)}", rate)
        if not core.cash_accounts(db, active=False):
            core.save_cash_account(db, "Cash", "cash")
            if bank_account:
                core.save_cash_account(db, "Bank", "bank")
        core.put(db, "biz_ready", 1)
        b.wrote()
        return {"ready": True, "settings": get_business_settings(b.aid)}

    @register(server, idempotent=True, title="Change business details")
    def update_business_settings(name: Optional[str] = None, address: Optional[str] = None,
                                 phone: Optional[str] = None, email: Optional[str] = None,
                                 tax_no: Annotated[Optional[str], Field(description="Tax / VAT number.")] = None,
                                 payment_terms_days: Annotated[Optional[int], Field(ge=0, le=365)] = None,
                                 footer: Annotated[Optional[str], Field(description="Text at the bottom of documents "
                                                                                    "(bank details…).")] = None,
                                 currency: Optional[str] = None,
                                 decimals: Annotated[Optional[int], Field(ge=0, le=3)] = None,
                                 workdays: Optional[list[Union[int, str]]] = None,
                                 number_prefixes: Annotated[Optional[dict[KindArg, str]], Field(
                                     description="Prefix of the numbers per document kind, like {\"invoice\": "
                                                 "\"INV\"}.")] = None,
                                 account: AccountArg = None) -> dict:
        """Change the business details shown on documents, the default payment terms, the currency (only while no
        amount is recorded), the working days or the number prefixes. Only the fields given change."""
        b = Biz(account)
        db = b.db
        for key, val in (("biz_name", name), ("biz_address", address), ("biz_phone", phone), ("biz_email", email),
                         ("biz_tax_no", tax_no), ("biz_footer", footer)):
            if val is not None:
                core.put(db, key, val.strip())
        if payment_terms_days is not None:
            core.put(db, "biz_terms", payment_terms_days)
        if currency is not None or decimals is not None:
            core.set_currency(db, currency or b.cur.code, decimals)
        if workdays is not None:
            core.set_workdays(db, _weekdays(workdays))
        for kind, prefix in (number_prefixes or {}).items():
            prefix = prefix.strip()
            if not prefix or len(prefix) > 12:
                raise ValueError(f"Prefix for {kind}: 1 to 12 characters.")
            core.put(db, f"biz_prefix_{kind}", prefix)
        b.wrote()
        return {"settings": get_business_settings(b.aid)}

    @register(server, title="Save a tax")
    def save_tax(name: str,
                 rate: Annotated[Num, Field(description="kind percent: a percent like \"19\". fixed: an amount per "
                                                        "unit. document: an amount once per document (stamp duty).")],
                 kind: Literal["percent", "fixed", "document"] = "percent",
                 included_in_prices: bool = False,
                 compound: Annotated[bool, Field(description="Computed on the price plus the taxes before it.")] = False,
                 active: bool = True,
                 tax_id: Annotated[Optional[int], Field(description="To change an existing tax.")] = None,
                 account: AccountArg = None) -> dict:
        """Create or change a tax. Issued documents keep the rate they were issued with."""
        b = Biz(account)
        r = _rate(rate) if kind == "percent" else b.need_amt(rate, "Rate")
        tid = core.save_tax(b.db, name, r, kind, included_in_prices, compound, tax_id)
        core.set_tax_active(b.db, tid, active)
        b.wrote()
        return {"tax_id": tid, "taxes": get_business_settings(b.aid)["taxes"]}

    @register(server, title="Save a cash or bank account")
    def save_cash_account(name: str, kind: Literal["cash", "bank"] = "cash", active: bool = True,
                          cash_id: Annotated[Optional[int], Field(description="To change an existing one.")] = None,
                          account: AccountArg = None) -> dict:
        """Create, rename or close a cash box or bank account (closing needs a zero balance)."""
        b = Biz(account)
        cid = core.save_cash_account(b.db, name, kind, cash_id)
        if cash_id or not active:
            core.set_cash_active(b.db, cid, active)
        b.wrote()
        return {"cash_id": cid}

    @register(server, title="Save a ledger account")
    def save_ledger_account(code: Annotated[str, Field(description="3 to 8 digits.")], name: str,
                            type: Literal["asset", "liability", "equity", "income", "expense"],
                            new: Annotated[bool, Field(description="true: refuse if the code exists.")] = True,
                            active: bool = True, account: AccountArg = None) -> dict:
        """Add or rename an account of the chart of accounts (for example a new expense category)."""
        b = Biz(account)
        core.save_account(b.db, code, name, type, new)
        core.set_account_active(b.db, code.strip(), active)
        b.wrote()
        return {"saved": code.strip()}

    @register(server, title="Save a payroll rule")
    def save_pay_rule(name: str, side: Annotated[Literal["deduction", "employer"], Field(
                          description="deduction: taken from the employee's gross pay. employer: paid by the employer "
                                      "on top.")],
                      kind: Literal["percent", "fixed"], rate: Annotated[Num, Field(
                          description="A percent of the gross pay, or a fixed amount.")],
                      active: bool = True, rule_id: Optional[int] = None, account: AccountArg = None) -> dict:
        """Create or change a payroll contribution rule. Lifer knows no country's rules: the user sets them."""
        b = Biz(account)
        r = _rate(rate) if kind == "percent" else b.need_amt(rate, "Rate")
        rid = hr.save_rule(b.db, name, side, kind, r, rule_id)
        hr.set_rule_active(b.db, rid, active)
        b.wrote()
        return {"rule_id": rid}

    # ================================================================ contacts and catalog
    @register(server, read=True, title="List contacts")
    def list_contacts(role: Literal["", "customer", "supplier"] = "", query: str = "",
                      include_archived: bool = False, account: AccountArg = None) -> dict:
        """Customers and suppliers with what they owe us and what we owe them."""
        b = Biz(account)
        return {"contacts": [b.contact_out(r) for r in core.contacts(b.db, role, query, not include_archived)]}

    @register(server, read=True, title="Contact details")
    def get_contact(contact: ContactArg, account: AccountArg = None) -> dict:
        """A contact with balances, open documents, payments not yet matched and recent documents."""
        b = Biz(account)
        return b.contact_out(b.contact(contact), deep=True)

    @register(server, title="Save a contact")
    def save_contact(name: Optional[str] = None, customer: Optional[bool] = None, supplier: Optional[bool] = None,
                     company: Optional[bool] = None, email: Optional[str] = None, phone: Optional[str] = None,
                     address: Optional[str] = None, tax_no: Optional[str] = None,
                     payment_terms_days: Annotated[Optional[int], Field(
                         ge=0, le=365, description="Left out: the business default.")] = None,
                     note: Optional[str] = None,
                     contact: Annotated[Optional[Union[int, str]], Field(
                         description="To change an existing contact: its id or name.")] = None,
                     restore: bool = False, account: AccountArg = None) -> dict:
        """Create a contact (a customer unless told otherwise) or change one. Only the fields given change."""
        b = Biz(account)
        cid = b.contact(contact)["id"] if contact is not None else None
        data = {k: v for k, v in (("name", name), ("customer", customer), ("supplier", supplier), ("company", company),
                                  ("email", email), ("phone", phone), ("address", address), ("tax_no", tax_no),
                                  ("terms_days", payment_terms_days), ("note", note)) if v is not None}
        if cid is None and supplier and customer is None:
            data["customer"] = False
        cid = core.save_contact(b.db, data, cid)
        if restore:
            core.restore_contact(b.db, cid)
        b.wrote()
        return {"contact": b.contact_out(core.contact(b.db, cid))}

    @register(server, title="Remove a contact")
    def remove_contact(contact: ContactArg, account: AccountArg = None) -> dict:
        """Delete a contact never used; one with history is archived instead (save_contact restore=true undoes it)."""
        b = Biz(account)
        c = b.contact(contact)
        deleted = core.remove_contact(b.db, c["id"])
        b.wrote()
        return {"deleted" if deleted else "archived": c["name"]}

    @register(server, read=True, title="List products and services")
    def list_items(type: Literal["", "product", "service"] = "", query: str = "", include_archived: bool = False,
                   account: AccountArg = None) -> dict:
        """The catalog with prices, taxes and stock on hand."""
        b = Biz(account)
        return {"items": [b.item_out(r) for r in core.items(b.db, type, query, not include_archived)]}

    @register(server, title="Save a product or service")
    def save_item(name: Optional[str] = None, type: Optional[Literal["product", "service"]] = None,
                  price: Annotated[Optional[Num], Field(description="Selling price per unit.")] = None,
                  cost: Annotated[Optional[Num], Field(description="Usual buying price per unit.")] = None,
                  sku: Annotated[Optional[str], Field(description="Reference / SKU, unique.")] = None,
                  unit: Optional[str] = None, description: Optional[str] = None,
                  sale_taxes: Optional[list[Union[int, str]]] = None,
                  purchase_taxes: Optional[list[Union[int, str]]] = None,
                  track_stock: Optional[bool] = None,
                  alert_at_qty: Annotated[Optional[Num], Field(description="Low stock alert level.")] = None,
                  income_account: Optional[str] = None, expense_account: Optional[str] = None,
                  item: Annotated[Optional[Union[int, str]], Field(description="To change an existing item.")] = None,
                  restore: bool = False, account: AccountArg = None) -> dict:
        """Create a product or service, or change one. Only the fields given change."""
        b = Biz(account)
        iid = b.item(item)["id"] if item is not None else None
        data: dict = {}
        for k, v in (("name", name), ("type", type), ("sku", sku), ("unit", unit), ("description", description)):
            if v is not None:
                data[k] = v
        if price is not None:
            data["price"] = b.price(price)
        if cost is not None:
            data["cost"] = b.price(cost, "Cost")
        if sale_taxes is not None:
            data["tax_ids"] = b.tax_ids(sale_taxes)
        if purchase_taxes is not None:
            data["buy_tax_ids"] = b.tax_ids(purchase_taxes)
        if track_stock is not None:
            data["stocked"] = track_stock
        if alert_at_qty is not None:
            data["reorder_qty"] = _qty(alert_at_qty, "Alert level")
        if income_account:
            data["income_account"] = b.account_code(income_account)
        if expense_account:
            data["expense_account"] = b.account_code(expense_account)
        if iid is None:
            data.setdefault("type", "product")
            data.setdefault("price", 0)
            data.setdefault("cost", 0)
            data.setdefault("income_account", core.SALES)
            data.setdefault("expense_account", core.OTHER_COSTS)
        iid = core.save_item(b.db, data, iid)
        if restore:
            core.restore_item(b.db, iid)
        b.wrote()
        return {"item": b.item_out(core.item(b.db, iid))}

    @register(server, title="Remove a product or service")
    def remove_item(item: Union[int, str], account: AccountArg = None) -> dict:
        """Delete an item never used; one with history is archived instead."""
        b = Biz(account)
        it = b.item(item)
        deleted = core.remove_item(b.db, it["id"])
        b.wrote()
        return {"deleted" if deleted else "archived": it["name"]}

    @register(server, destructive=True, title="Adjust stock")
    def adjust_stock(item: Union[int, str],
                     qty: Annotated[Num, Field(description="Added (positive) or taken off (negative).")],
                     reason: Annotated[str, Field(description="Like 'damaged', 'gift', 'found', 'start'.")] = "adjustment",
                     unit_cost: Annotated[Optional[Num], Field(description="For stock added: cost per unit (default: "
                                                                           "the average cost).")] = None,
                     day: DateArg = None, note: str = "", confirm: ConfirmArg = False,
                     account: AccountArg = None) -> dict:
        """Add or take off stock outside a purchase or sale. Moves the stock value in the books."""
        b = Biz(account)
        iid, q, cost = b.item(item)["id"], _qty(qty), b.price(unit_cost, "Cost")
        return b.books(lambda d: {"adjustment_id": docs.adjust_stock(d, iid, q, reason, pday(day), note, cost)}, confirm)

    @register(server, destructive=True, title="Count stock")
    def count_stock(item: Union[int, str], counted: Num, day: DateArg = None, note: str = "",
                    confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Set the stock of a product to what was counted; the difference is booked."""
        b = Biz(account)
        iid, q = b.item(item)["id"], _qty(counted, "Counted")
        return b.books(lambda d: {"difference": _qty_s(docs.count_stock(d, iid, q, pday(day), note))}, confirm)

    # ================================================================ documents
    @register(server, read=True, title="List documents")
    def list_documents(kinds: Annotated[list[KindArg], Field(description="Document kinds.")] = ["invoice"],
                       contact: Optional[ContactArg] = None, query: str = "",
                       state: Annotated[Optional[Literal["draft", "sent", "accepted", "declined", "cancelled", "paid",
                                                         "part", "late", "open", "used"]], Field(
                           description="part = partly paid, late = overdue, open = nothing paid yet, used = a credit "
                                       "fully used.")] = None,
                       limit: Annotated[int, Field(ge=1, le=500)] = 50, account: AccountArg = None) -> dict:
        """Quotes, invoices, credit notes, purchase orders, bills or supplier refunds, drafts first, newest first."""
        b = Biz(account)
        cid = b.contact(contact)["id"] if contact is not None else None
        rows = [r for r in docs.listing(b.db, *kinds, contact_id=cid, query=query) if not state or r.state == state]
        return {"count": len(rows), "documents": [b.row_out(r) for r in rows[:limit]]}

    @register(server, read=True, title="Document details")
    def get_document(doc_id: int, account: AccountArg = None) -> dict:
        """A document with its lines, taxes, totals, what settled it and what was made from it."""
        return Biz(account).document(doc_id)

    @register(server, title="Save a draft document")
    def save_draft(kind: KindArg, lines: list[LineSpec], contact: Optional[ContactArg] = None,
                   day: DateArg = None,
                   due: Annotated[Optional[str], Field(description="Due date (invoices and bills). Left out: from the "
                                                                   "contact's payment terms when issued.")] = None,
                   ref: Annotated[str, Field(description="The customer's order or the supplier's bill number.")] = "",
                   note: str = "",
                   doc_id: Annotated[Optional[int], Field(description="To replace the content of an existing "
                                                                      "draft.")] = None,
                   account: AccountArg = None) -> dict:
        """Create or replace a draft. A draft changes nothing in the books; issue_document numbers and books it.
        The result shows the totals the document will have."""
        b = Biz(account)
        cid = b.contact(contact)["id"] if contact is not None else None
        if doc_id and contact is None:
            cid = b.doc(doc_id)["contact_id"]
        did = docs.save_draft(b.db, kind, b.lines(kind, lines), doc_id=doc_id, contact_id=cid, day=pday(day),
                              due=pday(due), ref=ref, note=note)
        b.wrote()
        return {"draft": b.document(did), "next": "issue_document (preview first) when the user is happy with it."}

    @register(server, title="Delete a draft")
    def delete_draft(doc_id: int, account: AccountArg = None) -> dict:
        """Delete a draft. Issued documents can't be deleted (correct them with a credit note)."""
        b = Biz(account)
        docs.delete_draft(b.db, doc_id)
        b.wrote()
        return {"deleted": doc_id}

    @register(server, destructive=True, title="Issue a document")
    def issue_document(doc_id: int,
                       opening: Annotated[bool, Field(description="An invoice or bill from before the business used "
                                                                  "Lifer: its own number series.")] = False,
                       confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Give a draft its number and lock it for good. Invoices, credit notes, bills and refunds go into the books.
        The preview shows the number it will get and every journal line."""
        b = Biz(account)

        def fn(d: Database) -> dict:
            number = docs.issue(d, doc_id, opening)
            head = b.doc_head(docs.doc(d, doc_id), d)
            return {"number": number, "total": head["total"], "due": head["due"]}
        return b.books(fn, confirm)

    @register(server, title="Make the next document")
    def convert_document(doc_id: int, account: AccountArg = None) -> dict:
        """Quote → invoice, purchase order → bill, invoice → credit note, bill → supplier refund: a new draft with
        what is left of the original (edit it with save_draft, then issue it)."""
        b = Biz(account)
        did = docs.convert(b.db, doc_id)
        b.wrote()
        return {"draft": b.document(did)}

    @register(server, title="Duplicate a document")
    def duplicate_document(doc_id: int, account: AccountArg = None) -> dict:
        """A new draft with the same lines, dated today."""
        b = Biz(account)
        did = docs.duplicate(b.db, doc_id)
        b.wrote()
        return {"draft": b.document(did)}

    @register(server, idempotent=True, title="Set a quote or order state")
    def set_document_status(doc_id: int, status: Annotated[Literal["issued", "accepted", "declined", "cancelled",
                                                                   "draft"], Field(
                                description="Quotes: accepted, declined, issued (sent) or draft. Orders: cancelled, "
                                            "issued or draft.")],
                            account: AccountArg = None) -> dict:
        """Mark a quote accepted or declined, cancel a purchase order, or take one back to draft."""
        b = Biz(account)
        docs.set_status(b.db, doc_id, status)
        b.wrote()
        return {"document": b.doc_head(b.doc(doc_id))}

    @register(server, read=True, title="Document PDF")
    def document_pdf(doc_id: int, account: AccountArg = None) -> dict:
        """A download link for the PDF of a document, valid 15 minutes. Give the link to the user."""
        b = Biz(account)
        d = b.doc(doc_id)
        return {"file": pdf.file_name(d), "url": b.link("doc", doc_id), "expires_in_min": 15}

    # ================================================================ payments
    def _payment(b: Biz, p) -> dict:
        out = {"payment_id": p["id"], "side": p["side"], "date": p["date"], "amount": b.m(p["amount"]),
               "contact": p["contact"], "cash": p["cash"], "unmatched": b.m(docs.payment_left(b.db, p["id"]))}
        for k in ("method", "ref", "note"):
            if p[k]:
                out[k] = p[k]
        if p["reversed"]:
            out["reversed"] = True
        if p["reverses_id"]:
            out["reverses"] = p["reverses_id"]
        return out

    @register(server, read=True, title="List payments")
    def list_payments(side: Literal["", "customer", "supplier"] = "", contact: Optional[ContactArg] = None,
                      doc_id: Optional[int] = None, limit: Annotated[int, Field(ge=1, le=500)] = 50,
                      account: AccountArg = None) -> dict:
        """Payments received from customers and made to suppliers, newest first."""
        b = Biz(account)
        cid = b.contact(contact)["id"] if contact is not None else None
        return {"payments": [_payment(b, p) for p in docs.payments(b.db, side, cid, doc_id)[:limit]]}

    @register(server, destructive=True, title="Record a payment")
    def record_payment(side: Annotated[Literal["customer", "supplier"], Field(
                           description="customer: money received from a customer. supplier: money paid to a "
                                       "supplier.")],
                       amount: AmountArg, cash: CashArg = None, contact: Optional[ContactArg] = None,
                       documents: Annotated[Optional[list[DocPart]], Field(
                           description="Which invoices (or bills) it pays and how much of each. Left out: the "
                                       "contact's open documents, oldest due first. What is left stays as an "
                                       "advance.")] = None,
                       day: DateArg = None, method: str = "", ref: str = "", note: str = "",
                       confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Record money received or paid and match it with documents."""
        b = Biz(account)
        cash_id, total = b.cash(cash)["id"], b.need_amt(amount)
        cid = b.contact(contact)["id"] if contact is not None else None
        if documents:
            parts = {p.doc_id: b.need_amt(p.amount) for p in documents}
            if cid is None:
                cid = b.doc(next(iter(parts)))["contact_id"]
        elif cid is not None:
            parts = docs.spread(b.db, docs.INVOICE if side == "customer" else docs.BILL, cid, total)
        else:
            raise ValueError("Give the contact or the documents paid.")
        matched = {did: b.m(v) for did, v in parts.items()}
        return b.books(lambda d: {"payment_id": docs.pay(d, side, cash_id, total, contact_id=cid, day=pday(day),
                                                         docs=parts, method=method, ref=ref, note=note),
                                  "matched": matched, "advance": b.m(total - sum(parts.values()))}, confirm)

    @register(server, destructive=True, title="Use an advance")
    def use_advance(payment_id: int, doc_id: int, amount: AmountArg, day: DateArg = None,
                    confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Match the unmatched part of a payment (an advance) with an invoice or bill of the same contact."""
        b = Biz(account)
        a = b.need_amt(amount)
        return b.books(lambda d: docs.use_advance(d, payment_id, doc_id, a, pday(day)) or {"matched": b.m(a)}, confirm)

    @register(server, destructive=True, title="Use a credit note")
    def use_credit(credit_id: int, doc_id: int, amount: AmountArg, day: DateArg = None,
                   confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Pay (part of) an invoice with a credit note, or a bill with a supplier refund, of the same contact."""
        b = Biz(account)
        a = b.need_amt(amount)
        return b.books(lambda d: docs.use_credit(d, credit_id, doc_id, a, pday(day)) or {"used": b.m(a)}, confirm)

    @register(server, destructive=True, title="Pay back a credit")
    def pay_back(credit_id: int, amount: AmountArg, cash: CashArg = None, day: DateArg = None, note: str = "",
                 confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Give a customer money back for a credit note (or receive money back for a supplier refund)."""
        b = Biz(account)
        cash_id, a = b.cash(cash)["id"], b.need_amt(amount)
        return b.books(lambda d: {"payment_id": docs.pay_back(d, credit_id, cash_id, a, pday(day), note)}, confirm)

    @register(server, destructive=True, title="Write off")
    def write_off(doc_id: int, amount: AmountArg, day: DateArg = None,
                  ledger_account: Annotated[Optional[str], Field(description="Default: unpaid by customers (6200) "
                                                                             "for invoices, other income for "
                                                                             "bills.")] = None,
                  confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Give up on what is left to pay on an invoice, or drop a small difference on a bill."""
        b = Biz(account)
        a = b.need_amt(amount)
        acc = b.account_code(ledger_account) if ledger_account else ""
        return b.books(lambda d: docs.write_off(d, doc_id, a, pday(day), acc) or {"written_off": b.m(a)}, confirm)

    @register(server, destructive=True, title="Reverse a payment")
    def reverse_payment(payment_id: int, day: DateArg = None, note: str = "", confirm: ConfirmArg = False,
                        account: AccountArg = None) -> dict:
        """Cancel a payment recorded by mistake with an opposite one; its documents are to be paid again."""
        b = Biz(account)
        return b.books(lambda d: {"reversal_id": docs.reverse_payment(d, payment_id, pday(day), note)}, confirm)

    @register(server, destructive=True, title="Undo a settlement")
    def unsettle(allocation_id: Annotated[int, Field(description="From the settlements of get_document.")],
                 day: DateArg = None, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Take back a write-off, a used credit, or the match of a payment with a document (the payment stays, as
        an advance)."""
        b = Biz(account)
        return b.books(lambda d: docs.unsettle(d, allocation_id, pday(day)) or {"undone": allocation_id}, confirm)

    # ================================================================ expenses, transfers, entries
    @register(server, read=True, title="List expenses")
    def list_expenses(query: str = "", limit: Annotated[int, Field(ge=1, le=500)] = 50,
                      account: AccountArg = None) -> dict:
        """Expenses paid directly (not through a supplier bill), newest first."""
        b = Biz(account)
        return {"expenses": [{"expense_id": e["id"], "date": e["date"], "account": e["account"],
                              "category": core.account_name(e) if e["name"] else e["account"],
                              "description": e["description"], "amount": b.m(e["amount"]), "tax": b.m(e["tax"]),
                              "cash": e["cash"], "contact": e["contact"],
                              **({"reversed": True} if e["reversed"] else {}),
                              **({"reverses": e["reverses_id"]} if e["reverses_id"] else {})}
                             for e in ledger.expenses(b.db, query)[:limit]]}

    @register(server, destructive=True, title="Record an expense")
    def add_expense(amount: Annotated[Num, Field(description="The amount paid, tax included.")],
                    category: Annotated[str, Field(description="Expense ledger account: code or name, like 'Rent' "
                                                               "or 6000.")],
                    cash: CashArg = None, description: str = "", contact: Optional[ContactArg] = None,
                    tax: Annotated[Optional[Union[int, str]], Field(description="A tax contained in the amount, "
                                                                                "to recover.")] = None,
                    day: DateArg = None, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Record money spent directly from a cash or bank account (rent, fuel, fees…)."""
        b = Biz(account)
        cash_id, a, code = b.cash(cash)["id"], b.need_amt(amount), b.account_code(category)
        cid = b.contact(contact)["id"] if contact is not None else None
        tid = b.tax_ids([tax])[0] if tax is not None else None
        return b.books(lambda d: {"expense_id": ledger.add_expense(d, cash_id, code, a, day=pday(day),
                                                                   description=description, contact_id=cid,
                                                                   tax_id=tid)}, confirm)

    @register(server, destructive=True, title="Transfer money")
    def transfer(amount: AmountArg, from_cash: Union[int, str], to_cash: Union[int, str], day: DateArg = None,
                 note: str = "", confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Move money between two cash or bank accounts (a deposit, a withdrawal)."""
        b = Biz(account)
        f, t, a = b.cash(from_cash)["id"], b.cash(to_cash)["id"], b.need_amt(amount)
        return b.books(lambda d: {"transfer_id": ledger.transfer(d, f, t, a, pday(day), note)}, confirm)

    @register(server, destructive=True, title="Owner's money in or out")
    def owner_money(amount: AmountArg, direction: Literal["in", "out"], cash: CashArg = None, day: DateArg = None,
                    memo: str = "", confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Money the owner puts into the business (in) or takes out for themselves (out)."""
        b = Biz(account)
        cash_id, a = b.cash(cash)["id"], b.need_amt(amount)
        return b.books(lambda d: {"entry_id": ledger.owner_money(d, cash_id, a, direction == "in", pday(day), memo)},
                       confirm)

    @register(server, destructive=True, title="Journal entry")
    def journal_entry(lines: list[EntryLine], memo: str = "", day: DateArg = None, confirm: ConfirmArg = False,
                      account: AccountArg = None) -> dict:
        """An entry by hand: debits must equal credits. Customer, supplier and stock accounts are moved only by
        documents, payments and stock counts."""
        b = Biz(account)
        rows = []
        for ln in lines:
            dr, cr = b.amt(ln.debit, "Debit") or 0, b.amt(ln.credit, "Credit") or 0
            if dr and cr:
                raise ValueError("A line has either a debit or a credit.")
            rows.append((b.account_code(ln.account), dr - cr, b.cash(ln.cash)["id"] if ln.cash is not None else None))
        return b.books(lambda d: {"entry_id": ledger.add_entry(d, rows, memo, pday(day))}, confirm)

    @register(server, destructive=True, title="Reverse a record")
    def reverse_record(kind: Literal["expense", "transfer", "entry"], record_id: int, day: DateArg = None,
                       confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Cancel an expense, a transfer or a journal entry with an opposite record. A payroll payment is an
        expense."""
        b = Biz(account)
        return b.books(lambda d: {"reversal_id": ledger.reverse(d, kind, record_id, pday(day))}, confirm)

    @register(server, destructive=True, title="Opening balance")
    def opening_balance(what: Annotated[Literal["cash", "invoice", "bill"], Field(
                            description="cash: what a cash or bank account held when the business started using "
                                        "Lifer. invoice / bill: an unpaid one from before, so its payment can be "
                                        "recorded.")],
                        amount: AmountArg, day: Annotated[str, Field(description="YYYY-MM-DD")],
                        cash: CashArg = None, contact: Optional[ContactArg] = None, ref: str = "",
                        due: Optional[str] = None, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Balances from before the business used Lifer."""
        b = Biz(account)
        a, dday = b.need_amt(amount), need(pday(day), "day")
        if what == "cash":
            cash_id = b.cash(cash)["id"]
            return b.books(lambda d: {"entry_id": ledger.opening_cash(d, cash_id, a, dday)}, confirm)
        cid = b.contact(need(contact, "contact"))["id"]
        return b.books(lambda d: {"doc_id": ledger.opening_document(d, what, cid, a, ref, dday, pday(due))}, confirm)

    @register(server, read=True, title="Cash account movements")
    def cash_moves(cash: CashArg = None, limit: Annotated[int, Field(ge=1, le=500)] = 50,
                   account: AccountArg = None) -> dict:
        """Movements of a cash or bank account, newest first, with the balance and what was found on the bank
        statement (cleared)."""
        b = Biz(account)
        c = b.cash(cash)
        rows = ledger.cash_moves(b.db, c["id"])
        return {"cash": c["name"], "balance": b.m(c["balance"]),
                "cleared_balance": b.m(sum(r["amount"] for r in rows if r["cleared"])),
                "moves": [{"date": r["date"], "source": r["source"], "source_id": r["source_id"],
                           "amount": b.m(r["amount"]), "memo": r["memo"], "contact": r["contact"],
                           "cleared": bool(r["cleared"])} for r in rows[:limit]]}

    @register(server, idempotent=True, title="Mark as on the bank statement")
    def set_cleared(source: str, source_id: int, cleared: bool = True, cash: CashArg = None,
                    account: AccountArg = None) -> dict:
        """Tick (or untick) a movement of cash_moves as found on the bank statement."""
        b = Biz(account)
        ledger.set_cleared(b.db, source, source_id, b.cash(cash)["id"], cleared)
        b.wrote()
        return {"cleared": cleared}

    # ================================================================ reports and periods
    @register(server, read=True, title="Business report")
    def business_report(report: Annotated[Literal["profit_loss", "balance_sheet", "tax", "aged_receivables",
                                                  "aged_payables", "overdue", "months", "journal", "account",
                                                  "check"], Field(
                            description="profit_loss and tax: between start and end. balance_sheet, aged_* and "
                                        "overdue: on end. months: the last `months` months. journal: every line "
                                        "between start and end. account: the moves of ledger_account. check: "
                                        "problems in the books (after offline work on two devices).")],
                        start: DateArg = None, end: DateArg = None,
                        ledger_account: Optional[str] = None,
                        months: Annotated[int, Field(ge=1, le=36)] = 12,
                        limit: Annotated[int, Field(ge=1, le=2000)] = 300,
                        account: AccountArg = None) -> dict:
        """Reports of the books. Dates default to this year (start) and today (end)."""
        b = Biz(account)
        db, e = b.db, today_or(end)
        s = pday(start, e.replace(month=1, day=1))
        if report == "profit_loss":
            r = ledger.profit_loss(db, s, e)
            return {"start": s, "end": e, "income": amount_rows(b, r["income"]), "costs": amount_rows(b, r["costs"]),
                    "income_total": b.m(r["income_total"]), "costs_total": b.m(r["costs_total"]),
                    "profit": b.m(r["profit"])}
        if report == "balance_sheet":
            r = ledger.balance_sheet(db, e)
            return {"on": e, "assets": amount_rows(b, r["assets"]), "liabilities": amount_rows(b, r["liabilities"]),
                    "equity": amount_rows(b, r["equity"]), "profit_this_year": b.m(r["profit_year"]),
                    "profit_before": b.m(r["profit_before"]), "assets_total": b.m(r["assets_total"]),
                    "liabilities_total": b.m(r["liabilities_total"]), "equity_total": b.m(r["equity_total"])}
        if report == "tax":
            r = ledger.tax_report(db, s, e)

            def rows(xs):
                return [{"tax": n, "taxed_amount": b.m(base) if kind != "document" else None, "tax_amount": b.m(t)}
                        for n, base, t, kind in xs]
            return {"start": s, "end": e, "on_sales": rows(r["sales"]), "on_purchases": rows(r["purchases"]),
                    "sales_total": b.m(r["sales_total"]), "purchases_total": b.m(r["purchases_total"]),
                    "to_pay": b.m(r["to_pay"])}
        if report in ("aged_receivables", "aged_payables"):
            got = ledger.aged(db, "customer" if report == "aged_receivables" else "supplier", e)
            heads = ("not_due", "late_1_30", "late_31_60", "late_61_90", "late_over_90")
            return {"on": e, "contacts": [{"contact_id": r["contact_id"], "name": r["name"],
                                           **{h: b.m(v) for h, v in zip(heads, r["ages"])},
                                           "advances_and_credits": b.m(r["credit"]), "total": b.m(r["total"])}
                                          for r in got],
                    "total": b.m(sum(r["total"] for r in got))}
        if report == "overdue":
            return {"on": e, "invoices": [{"id": r["doc_id"], "number": r["number"], "contact": r["contact"],
                                           "due": r["due_date"], "days_late": (e - date.fromisoformat(r["due_date"])).days,
                                           "left": b.m(r["balance"])} for r in docs.overdue(db, e)]}
        if report == "months":
            return {"months": [{"month": f.strftime("%Y-%m"), "income": b.m(i), "costs": b.m(c), "profit": b.m(i - c)}
                               for f, i, c in ledger.months(db, months, e)]}
        if report == "journal":
            got = ledger.journal(db, s, e)
            return {"start": s, "end": e, "count": len(got), "lines": [
                {"date": r["date"], "source": r["source"], "source_id": r["source_id"], "account": r["account"],
                 "account_name": core.account_name(r) if r["name"] else "", "contact": r["contact"],
                 "debit": b.m(r["amount"]) if r["amount"] > 0 else None,
                 "credit": b.m(-r["amount"]) if r["amount"] < 0 else None, "memo": r["memo"]} for r in got[:limit]]}
        if report == "account":
            code = b.account_code(need(ledger_account, "ledger_account"))
            before, got = ledger.account_moves(db, code, pday(start), e)
            return {"account": code, "balance_before": b.m(before), "moves": [
                {"date": r["date"], "source": r["source"], "source_id": r["source_id"], "amount": b.m(r["amount"]),
                 "balance": b.m(r["balance"]), "memo": r["memo"], "contact": r["contact"]} for r in got[-limit:]]}
        found = ledger.problems(db)
        return {"problems": found, "ok": not found}

    @register(server, destructive=True, title="Close a period")
    def close_period(until: Annotated[str, Field(description="Last day closed, YYYY-MM-DD (in the past).")],
                     note: str = "", confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Close the books up to a day: no record dated on or before it can be added afterwards. Drafts of the
        period must be issued or deleted first."""
        b = Biz(account)
        day = need(pday(until), "until")
        return b.books(lambda d: ledger.close_period(d, day, note) or {"closed_until": day}, confirm)

    @register(server, destructive=True, title="Reopen a period")
    def reopen_period(until: Annotated[Optional[str], Field(description="The new last closed day; left out: "
                                                                        "nothing stays closed.")] = None,
                      note: str = "", confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Move the closing date back."""
        b = Biz(account)
        day = pday(until)
        return b.books(lambda d: ledger.reopen(d, day, note) or {"closed_until": day}, confirm)

    # ================================================================ employees, leave, payroll
    def _employee(b: Biz, e) -> dict:
        out = {"id": e["id"], "name": e["name"], "salary": b.m(e["salary"]), "start": e["start_date"],
               "paid_leave_days_per_year": _days(e["leave_days"]),
               "paid_leave_days_left_this_year": _days(hr.leave_left(b.db, e, date.today().year)),
               "points": work.balance(b.db, e["id"])}
        for k in ("job", "email", "phone", "id_no", "bank", "note", "end_date"):
            if e[k]:
                out[k] = e[k]
        return out

    @register(server, read=True, title="List employees")
    def list_employees(include_former: bool = False, account: AccountArg = None) -> dict:
        """Employees with salary, paid leave left this year and points."""
        b = Biz(account)
        return {"employees": [_employee(b, e) for e in hr.employees(b.db, None if include_former else True)]}

    @register(server, title="Save an employee")
    def save_employee(name: str, salary: Annotated[Num, Field(description="Gross salary per month.")],
                      start: DateArg = None, end: Annotated[Optional[str], Field(description="Last day, when they "
                                                                                             "leave.")] = None,
                      job: str = "", email: str = "", phone: str = "", id_no: str = "", bank: str = "",
                      paid_leave_days_per_year: Num = "0", note: str = "",
                      employee: Annotated[Optional[Union[int, str]], Field(description="To change an existing "
                                                                                       "one.")] = None,
                      account: AccountArg = None) -> dict:
        """Add an employee or change one (all fields are replaced)."""
        b = Biz(account)
        eid = b.employee(employee)["id"] if employee is not None else None
        data = {"name": name, "salary": b.need_amt(salary, "Salary"), "job": job, "email": email, "phone": phone,
                "id_no": id_no, "bank": bank, "note": note, "start_date": d2s(today_or(start)),
                "end_date": d2s(pday(end)) if end else None,
                "leave_days": need(_half_days(paid_leave_days_per_year), "Leave days")}
        eid = hr.save_employee(b.db, data, eid)
        b.wrote()
        return {"employee": _employee(b, hr.employee(b.db, eid))}

    @register(server, destructive=True, title="Remove an employee")
    def remove_employee(employee: Union[int, str], confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Delete an employee with no payslips, with their leave, points and rewards. One with payslips stays: set
        their last day with save_employee instead."""
        b = Biz(account)
        e = b.employee(employee)
        if not confirm:
            return {"preview": {"employee": _employee(b, e), "note": "Their leave, points and rewards are deleted "
                                "too. Call again with confirm=true."}}
        hr.remove_employee(b.db, e["id"])
        b.wrote()
        return {"removed": e["name"]}

    @register(server, read=True, title="List leave")
    def list_leave(employee: Optional[Union[int, str]] = None, account: AccountArg = None) -> dict:
        """Leave of everyone or one employee, newest first."""
        b = Biz(account)
        eid = b.employee(employee)["id"] if employee is not None else None
        return {"leave": [{"leave_id": x["id"], "employee": x["name"], "type": x["type"], "status": x["status"],
                           "start": x["start_date"], "end": x["end_date"], "days": _days(x["half_days"]),
                           **({"note": x["note"]} if x["note"] else {})} for x in hr.leaves(b.db, eid)]}

    @register(server, title="Save leave")
    def save_leave(employee: Union[int, str], type: Literal["paid", "sick", "unpaid"], start: str, end: str,
                   days: Annotated[Optional[Num], Field(description="Working days taken (halves allowed). Left "
                                                                    "out: the working days between the dates.")] = None,
                   status: Literal["requested", "approved", "refused"] = "approved", note: str = "",
                   leave_id: Optional[int] = None, account: AccountArg = None) -> dict:
        """Record leave or a leave request, or change one. Unpaid leave lowers the month's payslip."""
        b = Biz(account)
        eid = b.employee(employee)["id"]
        lid = hr.save_leave(b.db, eid, type, need(pday(start), "start"), need(pday(end), "end"), _half_days(days),
                            status, note, leave_id)
        b.wrote()
        return {"leave_id": lid, "paid_leave_days_left_this_year": _days(hr.leave_left(
            b.db, hr.employee(b.db, eid), date.today().year))}

    @register(server, title="Delete leave")
    def delete_leave(leave_id: int, account: AccountArg = None) -> dict:
        """Delete a leave record."""
        b = Biz(account)
        hr.delete_leave(b.db, leave_id)
        b.wrote()
        return {"deleted": leave_id}

    def _run(b: Biz, r, deep: bool = False) -> dict:
        out = {"run_id": r["id"], "month": r["month"], "status": r["status"], "date": r["date"],
               "people": r["line_count"], "gross": b.m(r["gross"]), "deductions": b.m(r["deductions"]),
               "employer_contributions": b.m(r["employer"]), "net": b.m(r["net"])}
        if r["reversed"]:
            out["reversed"] = True
        if r["reverses_id"]:
            out["reverses"] = r["reverses_id"]
        if r["status"] == "issued" and not r["reversed"] and not r["reverses_id"]:
            sal, con = hr.due(b.db, r["id"])
            out["left_to_pay"] = {"salaries": b.m(sal), "contributions": b.m(con)}
            out["payments"] = [{"expense_id": x["id"], "date": x["date"], "part": "salaries" if x["account"] ==
                                core.SALARIES_DUE else "contributions", "amount": b.m(x["amount"])}
                               for x in b.db.q("SELECT * FROM biz_expenses WHERE run_id=? ORDER BY id", (r["id"],))]
        if deep:
            out["payslips"] = []
            for s in hr.slips(b.db, r["id"]):
                who = json.loads(s["employee"])
                out["payslips"].append({
                    "slip_id": s["id"], "employee_id": s["employee_id"], "employee": who.get("name"),
                    **{k: b.m(s[k]) for k in ("salary", "bonus", "absence", "gross", "deductions", "employer", "net")},
                    "rules": [{"name": x["name"], "side": x["side"], "amount": b.m(x["amount"])}
                              for x in json.loads(s["lines"] or "[]")]})
        return out

    @register(server, read=True, title="List payrolls")
    def list_payrolls(account: AccountArg = None) -> dict:
        """Monthly payrolls, newest first."""
        b = Biz(account)
        return {"payrolls": [_run(b, r) for r in hr.runs(b.db)]}

    @register(server, read=True, title="Payroll details")
    def get_payroll(run_id: int, account: AccountArg = None) -> dict:
        """A payroll with every payslip and its payments."""
        b = Biz(account)
        return _run(b, need(hr.run(b.db, run_id), f"Payroll {run_id}"), deep=True)

    @register(server, title="Start a payroll")
    def start_payroll(month: Annotated[str, Field(description="YYYY-MM")], account: AccountArg = None) -> dict:
        """A draft payroll for a month: one payslip per person who worked in it, with the bonuses they won. A draft
        is not in the books yet."""
        b = Biz(account)
        rid = hr.start_run(b.db, month)
        b.wrote()
        return _run(b, hr.run(b.db, rid), deep=True)

    @register(server, title="Recalculate a payroll")
    def recompute_payroll(run_id: int, bonuses: Annotated[Optional[list[BonusSpec]], Field(
                              description="Bonus amounts to set per employee. Left out: salaries, leave and rules "
                                          "are read again and newly won bonuses added.")] = None,
                          account: AccountArg = None) -> dict:
        """Calculate a draft payroll's payslips again."""
        b = Biz(account)
        bon = {b.employee(x.employee)["id"]: b.need_amt(x.amount, "Bonus") for x in bonuses} if bonuses else None
        hr.recompute(b.db, run_id, bon)
        b.wrote()
        return _run(b, hr.run(b.db, run_id), deep=True)

    @register(server, title="Delete a draft payroll")
    def delete_payroll(run_id: int, account: AccountArg = None) -> dict:
        """Delete a draft payroll; its bonuses wait for the next one."""
        b = Biz(account)
        hr.delete_run(b.db, run_id)
        b.wrote()
        return {"deleted": run_id}

    @register(server, destructive=True, title="Issue a payroll")
    def issue_payroll(run_id: int, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Lock a payroll and book salaries and contributions as owed."""
        b = Biz(account)
        return b.books(lambda d: hr.issue_run(d, run_id) or {"issued": run_id}, confirm)

    @register(server, destructive=True, title="Pay a payroll")
    def pay_payroll(run_id: int, part: Literal["salaries", "contributions"], cash: CashArg = None,
                    amount: Annotated[Optional[Num], Field(description="Left out: all that is left.")] = None,
                    day: DateArg = None, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Pay the net salaries, or the contributions, of an issued payroll."""
        b = Biz(account)
        cash_id = b.cash(cash)["id"]
        r = need(hr.run(b.db, run_id), f"Payroll {run_id}")
        left = hr.due(b.db, run_id)[0 if part == "salaries" else 1] if r["status"] == "issued" else 0
        a = b.need_amt(amount) if amount is not None else left
        return b.books(lambda d: {"expense_id": hr.pay_run(d, run_id, part, cash_id, a, pday(day)), "paid": b.m(a)},
                       confirm)

    @register(server, destructive=True, title="Reverse a payroll")
    def reverse_payroll(run_id: int, confirm: ConfirmArg = False, account: AccountArg = None) -> dict:
        """Cancel an issued payroll with an opposite one. Reverse its payments first (reverse_record kind=expense,
        with the expense ids from get_payroll)."""
        b = Biz(account)
        return b.books(lambda d: {"reversal_run_id": hr.reverse_run(d, run_id)}, confirm)

    @register(server, read=True, title="Payslip PDF")
    def payslip_pdf(slip_id: int, account: AccountArg = None) -> dict:
        """A download link for a payslip PDF, valid 15 minutes."""
        b = Biz(account)
        need(b.db.one("SELECT id FROM biz_payslips WHERE id=?", (slip_id,)), f"Payslip {slip_id}")
        return {"url": b.link("slip", slip_id), "expires_in_min": 15}

    # ================================================================ employee work: tasks, points, rewards
    def _wtask(t) -> dict:
        out = {"id": t["id"], "title": t["title"], "status": t["status"],
               "priority": PRIORITY[t["priority"]] if 0 <= t["priority"] < 4 else t["priority"],
               "points": t["points"], "due": t["due_date"], "employee_id": t["employee_id"]}
        if "name" in t.keys() and t["name"]:
            out["employee"] = t["name"]
        if t["description"]:
            out["description"] = t["description"]
        if t["status"] == "done":
            out.update(done=t["done_at"], points_earned=t["earned"])
        return out

    @register(server, read=True, title="List employee tasks")
    def list_work_tasks(done: Annotated[Optional[bool], Field(description="false: open (default), true: finished, "
                                                                          "null: all.")] = False,
                        employee: Optional[Union[int, str]] = None, account: AccountArg = None) -> dict:
        """Tasks given to employees. A task finished on time gives all its points, a late one half."""
        b = Biz(account)
        eid = b.employee(employee)["id"] if employee is not None else None
        return {"tasks": [_wtask(t) for t in work.tasks(b.db, done, eid)]}

    @register(server, title="Save an employee task")
    def save_work_task(title: Optional[str] = None, employee: Optional[Union[int, str]] = None,
                       due: Optional[str] = None, priority: Optional[Literal["urgent", "high", "medium", "low"]] = None,
                       points: Annotated[Optional[int], Field(ge=0, le=work.MAX_POINTS)] = None,
                       description: Optional[str] = None,
                       status: Annotated[Optional[Literal["todo", "doing", "done"]], Field(
                           description="done gives the points; back to todo takes them back.")] = None,
                       task_id: Optional[int] = None, account: AccountArg = None) -> dict:
        """Create or change a task for an employee. Only the fields given change. employee "0" unassigns it."""
        b = Biz(account)
        data: dict = {}
        if title is not None:
            data["title"] = title
        if employee is not None:
            data["employee_id"] = b.employee(employee)["id"] if str(employee).strip() not in ("", "0") else None
        if due is not None:
            data["due_date"] = d2s(pday(due)) if due else None
        if priority is not None:
            data["priority"] = PRIORITY.index(priority)
        if points is not None:
            data["points"] = points
        elif task_id is None:
            data["points"] = 10
        if description is not None:
            data["description"] = description
        if status is not None:
            data["status"] = status
        tid = work.save_task(b.db, data, task_id)
        b.wrote()
        return {"task": _wtask(work.task(b.db, tid))}

    @register(server, title="Delete an employee task")
    def delete_work_task(task_id: int, account: AccountArg = None) -> dict:
        """Delete a task (one that gave points must be reopened first)."""
        b = Biz(account)
        work.delete_task(b.db, task_id)
        b.wrote()
        return {"deleted": task_id}

    @register(server, title="Give or take points")
    def give_points(employee: Union[int, str], points: Annotated[int, Field(description="Negative to take away.")],
                    reason: str = "", account: AccountArg = None) -> dict:
        """Points given (or taken) by hand."""
        b = Biz(account)
        e = b.employee(employee)
        work.add_points(b.db, e["id"], points, reason)
        b.wrote()
        return {"employee": e["name"], "balance": work.balance(b.db, e["id"])}

    @register(server, read=True, title="Points board")
    def points_board(account: AccountArg = None) -> dict:
        """The team, best of this month first: points this month, balance, tasks done; the rewards catalog and the
        rewards given."""
        b = Biz(account)

        def gives(r):
            if r["kind"] == "leave":
                return f"{_days(r['value'])} days of leave"
            return f"{b.m(r['value'])} bonus" if r["kind"] == "bonus" else None
        return {"board": work.board(b.db, hr.employees(b.db)),
                "rewards": [{"reward_id": r["id"], "name": r["name"], "kind": r["kind"], "cost_points": r["cost"],
                             "gives": gives(r)} for r in work.rewards(b.db)],
                "given": [{"claim_id": c["id"], "employee": c["employee"], "date": c["date"], "reward": c["name"],
                           "cost_points": c["cost"], "status": c["status"],
                           **({"in_payroll": c["month"]} if c["month"] else {})} for c in work.claims(b.db)[:50]]}

    @register(server, title="Save a reward")
    def save_work_reward(name: str, kind: Literal["leave", "bonus", "other"],
                         cost_points: Annotated[int, Field(ge=1, le=work.MAX_POINTS)],
                         value: Annotated[Optional[Num], Field(description="leave: days; bonus: an amount added to "
                                                                           "the next payroll; other: nothing.")] = None,
                         active: bool = True, reward_id: Optional[int] = None, account: AccountArg = None) -> dict:
        """Create or change a reward employees can buy with points."""
        b = Biz(account)
        v = 0 if kind == "other" else _half_days(value) if kind == "leave" else b.amt(value, "Bonus")
        rid = work.save_reward(b.db, name, kind, cost_points, v, reward_id)
        work.set_reward_active(b.db, rid, active)
        b.wrote()
        return {"reward_id": rid}

    @register(server, title="Give a reward")
    def give_reward(employee: Union[int, str], reward_id: int, account: AccountArg = None) -> dict:
        """Pay a reward with an employee's points (leave days are added, a bonus goes into the next payroll)."""
        b = Biz(account)
        e = b.employee(employee)
        cid = work.give(b.db, e["id"], reward_id)
        b.wrote()
        return {"claim_id": cid, "points_left": work.balance(b.db, e["id"])}

    @register(server, title="Cancel a reward")
    def cancel_reward(claim_id: int, account: AccountArg = None) -> dict:
        """Take a reward back: the points return."""
        b = Biz(account)
        work.cancel(b.db, claim_id)
        b.wrote()
        return {"cancelled": claim_id}
