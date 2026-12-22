"""The business itself: its details, ledger accounts, taxes, contacts and the product catalog."""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Optional

from ..db import Database
from ..i18n import E_, N_, _
from .money import CURRENCIES, Currency, Tax

# ---------------------------------------------------------------- settings
DEFAULTS = {
    "biz_name": "", "biz_address": "", "biz_phone": "", "biz_email": "", "biz_tax_no": "", "biz_logo": "",
    "biz_currency": "EUR", "biz_decimals": "2", "biz_terms": "30", "biz_footer": "", "biz_ready": "0",
    "biz_prefix_quote": "Q", "biz_prefix_invoice": "INV", "biz_prefix_credit": "CN", "biz_prefix_order": "PO",
    "biz_prefix_bill": "BILL", "biz_prefix_refund": "SR",
    "biz_workdays": "0,1,2,3,4",      # days of the week people work (Monday = 0): payroll and leave count them
}
# Quick choices for the working week (Monday = 0 … Sunday = 6).
WEEKS = {"mon_fri": (0, 1, 2, 3, 4), "sun_thu": (6, 0, 1, 2, 3), "mon_sat": (0, 1, 2, 3, 4, 5)}


def get(db: Database, key: str) -> str:
    return db.scalar("SELECT value FROM settings WHERE key=?", (key,), DEFAULTS[key])


def put(db: Database, key: str, value) -> None:
    if key not in DEFAULTS:
        raise KeyError(key)
    db.set_setting(key, value)


def workdays_set(db: Database) -> frozenset[int]:
    """The working days of the week (Monday = 0). Never empty."""
    try:
        days = frozenset(int(x) for x in get(db, "biz_workdays").split(",") if x.strip())
    except ValueError:
        days = frozenset()
    return days if days and days <= set(range(7)) else frozenset(WEEKS["mon_fri"])


def set_workdays(db: Database, days) -> None:
    days = sorted(set(int(d) for d in days))
    if not days or not set(days) <= set(range(7)):
        raise ValueError(_("Choose at least one working day."))
    put(db, "biz_workdays", ",".join(map(str, days)))


def currency(db: Database) -> Currency:
    return Currency(get(db, "biz_currency"), int(get(db, "biz_decimals")))


def has_amounts(db: Database) -> bool:
    """Any record with an amount: from then on the currency is fixed, since amounts are counted in its units."""
    return any(db.scalar(f"SELECT 1 FROM {t} LIMIT 1") for t in
               ("biz_items", "biz_docs", "biz_payments", "biz_expenses", "biz_entries", "biz_employees", "biz_transfers"))


def set_currency(db: Database, code: str, decimals: Optional[int] = None) -> None:
    code = (code or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", code):
        raise ValueError(_("A currency code has three letters, like EUR."))
    decimals = CURRENCIES.get(code, 2) if decimals is None else decimals
    if not 0 <= decimals <= 3:
        raise ValueError(_("Not a valid number"))
    cur = currency(db)
    if (code, decimals) == (cur.code, cur.decimals):
        return
    if has_amounts(db):
        raise ValueError(_("The currency can't change once amounts are recorded."))
    put(db, "biz_currency", code)
    put(db, "biz_decimals", decimals)


# ---------------------------------------------------------------- ledger accounts
ASSETS, LIABILITIES, EQUITY, INCOME, COSTS = "asset", "liability", "equity", "income", "expense"
TYPE_NAMES = {ASSETS: N_("Assets"), LIABILITIES: N_("Liabilities"), EQUITY: N_("Equity"), INCOME: N_("Income"),
              COSTS: N_("Expenses")}
CASH, BANK, RECEIVABLE, STOCK, TAX_IN = "1000", "1010", "1100", "1200", "1300"
PAYABLE, TAX_OUT, SALARIES_DUE, CONTRIBUTIONS_DUE = "2000", "2100", "2300", "2310"
CAPITAL, DRAWINGS, OPENING = "3000", "3100", "3200"
SALES, OTHER_INCOME, COST_OF_SALES, STOCK_DIFF = "4000", "4100", "5000", "5100"
SALARIES, EMPLOYER, BAD_DEBTS, OTHER_COSTS = "6100", "6110", "6200", "6900"
# (code, name, type, system)
ACCOUNTS = [
    (CASH, E_("Cash"), ASSETS, 1), (BANK, E_("Bank"), ASSETS, 1), (RECEIVABLE, E_("Owed by customers"), ASSETS, 1),
    (STOCK, E_("Stock"), ASSETS, 1), (TAX_IN, E_("Tax to recover"), ASSETS, 1), ("1500", E_("Equipment"), ASSETS, 0),
    (PAYABLE, E_("Owed to suppliers"), LIABILITIES, 1), (TAX_OUT, E_("Tax to pay"), LIABILITIES, 1),
    (SALARIES_DUE, E_("Salaries to pay"), LIABILITIES, 1),
    (CONTRIBUTIONS_DUE, E_("Payroll contributions to pay"), LIABILITIES, 1), ("2400", E_("Loans"), LIABILITIES, 0),
    (CAPITAL, E_("Owner's money in"), EQUITY, 1), (DRAWINGS, E_("Owner's money out"), EQUITY, 1),
    (OPENING, E_("Opening balances"), EQUITY, 1),
    (SALES, E_("Sales"), INCOME, 1), (OTHER_INCOME, E_("Other income"), INCOME, 1),
    (COST_OF_SALES, E_("Cost of goods sold"), COSTS, 1), (STOCK_DIFF, E_("Stock differences"), COSTS, 1),
    ("6000", E_("Rent"), COSTS, 0), ("6010", E_("Electricity, water, internet"), COSTS, 0),
    ("6020", E_("Supplies"), COSTS, 0), ("6030", E_("Transport and travel"), COSTS, 0),
    ("6040", E_("Advertising"), COSTS, 0), ("6050", E_("Bank fees"), COSTS, 0),
    ("6060", E_("Professional services"), COSTS, 0), ("6070", E_("Insurance"), COSTS, 0),
    ("6080", E_("Duties and licences"), COSTS, 0), (SALARIES, E_("Salaries"), COSTS, 1),
    (EMPLOYER, E_("Employer contributions"), COSTS, 1), (BAD_DEBTS, E_("Unpaid by customers"), COSTS, 1),
    (OTHER_COSTS, E_("Other expenses"), COSTS, 1),
]


def seed(conn) -> None:
    """Default rows, when missing. Cash accounts and taxes are the user's: they come from the setup guide."""
    conn.executemany("INSERT OR IGNORE INTO biz_accounts(code,name,type,system) VALUES(?,?,?,?)", ACCOUNTS)


def accounts(db: Database, *types: str, active: bool = True) -> list:
    where = [f"type IN ({','.join('?' * len(types))})"] if types else []
    if active:
        where.append("active=1")
    return db.q("SELECT * FROM biz_accounts" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY code",
                types)


def account_name(row) -> str:
    """Default names are kept in English and shown translated; names the user typed are shown as they are."""
    from ..i18n import stored
    return stored(row["name"])


def save_account(db: Database, code: str, name: str, type_: str, new: bool = False) -> None:
    code, name = (code or "").strip(), (name or "").strip()
    if not re.fullmatch(r"\d{3,8}", code):
        raise ValueError(_("An account code has 3 to 8 digits."))
    if not name:
        raise ValueError(_("Give it a name."))
    if type_ not in TYPE_NAMES:
        raise ValueError(type_)
    old = db.one("SELECT * FROM biz_accounts WHERE code=?", (code,))
    if new and old:
        raise ValueError(_("This code is already used."))
    if old and old["type"] != type_ and (old["system"] or db.scalar(
            "SELECT 1 FROM biz_journal WHERE account=? LIMIT 1", (code,))):
        raise ValueError(_("The type of an account in use can't change."))
    db.x("INSERT INTO biz_accounts(code,name,type) VALUES(?,?,?) ON CONFLICT(code) DO UPDATE SET "
         "name=excluded.name, type=excluded.type", (code, name, type_))


def set_account_active(db: Database, code: str, on: bool) -> None:
    if not on and db.scalar("SELECT system FROM biz_accounts WHERE code=?", (code,)):
        raise ValueError(_("Lifer uses this account itself, so it stays."))
    db.x("UPDATE biz_accounts SET active=? WHERE code=?", (int(on), code))


# ---------------------------------------------------------------- taxes
TAX_KINDS = ("percent", "fixed", "document")   # a percentage, an amount per unit, an amount once per document


def _tax(r) -> Tax:
    return Tax(r["id"], r["name"], r["rate"], r["kind"], bool(r["included"]), bool(r["compound"]))


def taxes(db: Database, active: bool = True) -> list[Tax]:
    return [_tax(r) for r in db.q("SELECT * FROM biz_taxes" + (" WHERE active=1" if active else "") +
                                  " ORDER BY position, id")]


def tax_map(db: Database) -> dict[int, Tax]:
    return {t.id: t for t in taxes(db, active=False)}


def save_tax(db: Database, name: str, rate: Optional[int], kind: str = "percent", included: bool = False,
             compound: bool = False, tax_id: Optional[int] = None) -> int:
    name = (name or "").strip()
    if not name:
        raise ValueError(_("Give it a name."))
    if rate is None or rate < 0 or (kind == "percent" and rate > 1_000_000) or kind not in TAX_KINDS:
        raise ValueError(_("Not a valid number"))
    if kind == "document":            # a stamp duty: on top of the total, never on other taxes
        included = compound = False
    vals = (name, kind, rate, int(included), int(compound))
    if tax_id:
        db.x("UPDATE biz_taxes SET name=?, kind=?, rate=?, included=?, compound=? WHERE id=?", (*vals, tax_id))
        return tax_id
    pos = db.scalar("SELECT max(position) FROM biz_taxes", default=0) + 1
    return db.x("INSERT INTO biz_taxes(name,kind,rate,included,compound,position) VALUES(?,?,?,?,?,?)", (*vals, pos))


def set_tax_active(db: Database, tax_id: int, on: bool) -> None:
    db.x("UPDATE biz_taxes SET active=? WHERE id=?", (int(on), tax_id))


def ids(text: Optional[str]) -> list[int]:
    try:
        return [int(x) for x in json.loads(text or "[]")]
    except (ValueError, TypeError):
        return []


# ---------------------------------------------------------------- contacts
CONTACT_FIELDS = ("name", "company", "customer", "supplier", "email", "phone", "address", "tax_no", "terms_days", "note")


def contacts(db: Database, role: str = "", query: str = "", active: bool = True) -> list:
    from ..search import _fold
    where = ["active=1"] if active else []
    if role in ("customer", "supplier"):
        where.append(f"{role}=1")
    rows = db.q("SELECT * FROM biz_contacts" + (" WHERE " + " AND ".join(where) if where else ""))
    words = _fold(query).split()
    rows = [r for r in rows if all(w in _fold(" ".join((r["name"], r["email"], r["phone"], r["tax_no"]))) for w in words)]
    return sorted(rows, key=lambda r: _fold(r["name"]))


def contact(db: Database, contact_id: Optional[int]):
    return db.one("SELECT * FROM biz_contacts WHERE id=?", (contact_id,)) if contact_id else None


def save_contact(db: Database, data: dict, contact_id: Optional[int] = None) -> int:
    d = {k: data[k] for k in CONTACT_FIELDS if k in data}
    if "name" in d or not contact_id:
        d["name"] = " ".join((d.get("name") or "").split())
        if not d["name"]:
            raise ValueError(_("Give it a name."))
    for k in ("company", "customer", "supplier"):
        if k in d:
            d[k] = int(bool(d[k]))
    if not (d.get("customer", 1) or d.get("supplier", 0)):
        raise ValueError(_("Choose customer, supplier or both."))
    if d.get("terms_days") is not None and not 0 <= d["terms_days"] <= 365:
        raise ValueError(_("Not a valid number"))
    return _save(db, "biz_contacts", d, contact_id)


def _save(db: Database, table: str, d: dict, row_id: Optional[int]) -> int:
    if row_id:
        db.x(f"UPDATE {table} SET {', '.join(f'{k}=?' for k in d)} WHERE id=?", (*d.values(), row_id))
        return row_id
    return db.x(f"INSERT INTO {table}({','.join(d)}) VALUES({','.join('?' * len(d))})", tuple(d.values()))


def remove_contact(db: Database, contact_id: int) -> bool:
    """Delete a contact that was never used; one with history is archived instead. Returns True if deleted."""
    used = any(db.scalar(f"SELECT 1 FROM {t} WHERE contact_id=? LIMIT 1", (contact_id,)) for t in
               ("biz_docs", "biz_payments", "biz_expenses", "biz_entry_lines"))
    if used:
        db.x("UPDATE biz_contacts SET active=0 WHERE id=?", (contact_id,))
    else:
        db.x("DELETE FROM biz_contacts WHERE id=?", (contact_id,))
    return not used


def restore_contact(db: Database, contact_id: int) -> None:
    db.x("UPDATE biz_contacts SET active=1 WHERE id=?", (contact_id,))


# ---------------------------------------------------------------- products and services
PRODUCT, SERVICE = "product", "service"
ITEM_FIELDS = ("type", "name", "sku", "unit", "description", "price", "cost", "tax_ids", "buy_tax_ids", "stocked",
               "reorder_qty", "income_account", "expense_account")


def items(db: Database, type_: str = "", query: str = "", active: bool = True) -> list:
    """Products and services, with `on_hand` and `stock_value` (None when the stock is not tracked)."""
    from ..search import _fold
    where = ["i.active=1"] if active else []
    params: list = []
    if type_:
        where.append("i.type=?")
        params.append(type_)
    rows = db.q("SELECT i.*, s.qty AS on_hand, s.value AS stock_value FROM biz_items i LEFT JOIN biz_stock s "
                "ON s.item_id=i.id" + (" WHERE " + " AND ".join(where) if where else ""), params)
    words = _fold(query).split()
    rows = [r for r in rows if all(w in _fold(f"{r['name']} {r['sku']} {r['description']}") for w in words)]
    return sorted(rows, key=lambda r: _fold(r["name"]))


def item(db: Database, item_id: Optional[int]):
    return db.one("SELECT i.*, s.qty AS on_hand, s.value AS stock_value FROM biz_items i LEFT JOIN biz_stock s "
                  "ON s.item_id=i.id WHERE i.id=?", (item_id,)) if item_id else None


def save_item(db: Database, data: dict, item_id: Optional[int] = None) -> int:
    d = {k: data[k] for k in ITEM_FIELDS if k in data}
    old = item(db, item_id)
    if "name" in d or not item_id:
        d["name"] = " ".join((d.get("name") or "").split())
        if not d["name"]:
            raise ValueError(_("Give it a name."))
    for k in ("price", "cost", "reorder_qty"):
        if k in d and (d[k] is None or d[k] < 0):
            raise ValueError(_("Not a valid number"))
    if d.get("type", old["type"] if old else PRODUCT) == SERVICE:
        d["stocked"] = 0
    if "stocked" in d:
        d["stocked"] = int(bool(d["stocked"]))
        if old and old["stocked"] and not d["stocked"] and db.scalar(
                "SELECT 1 FROM biz_stock_moves WHERE item_id=? LIMIT 1", (item_id,)):
            raise ValueError(_("This product has stock movements, so its stock stays tracked."))
    for k in ("tax_ids", "buy_tax_ids"):
        if k in d and not isinstance(d[k], str):
            d[k] = json.dumps(list(d[k]))
    sku = (d.get("sku") or "").strip()
    if sku and db.scalar("SELECT 1 FROM biz_items WHERE sku=? AND active=1 AND id<>?", (sku, item_id or 0)):
        raise ValueError(_("Another product already has this reference."))
    return _save(db, "biz_items", d, item_id)


def remove_item(db: Database, item_id: int) -> bool:
    """Like remove_contact: delete if unused, otherwise archive."""
    used = (db.scalar("SELECT 1 FROM biz_doc_lines WHERE item_id=? LIMIT 1", (item_id,)) or
            db.scalar("SELECT 1 FROM biz_stock_adjustments WHERE item_id=? LIMIT 1", (item_id,)))
    if used:
        db.x("UPDATE biz_items SET active=0 WHERE id=?", (item_id,))
    else:
        db.x("DELETE FROM biz_items WHERE id=?", (item_id,))
    return not used


def restore_item(db: Database, item_id: int) -> None:
    db.x("UPDATE biz_items SET active=1 WHERE id=?", (item_id,))


# ---------------------------------------------------------------- cash and bank accounts
def cash_accounts(db: Database, active: bool = True) -> list:
    """Cash boxes and bank accounts with their balance."""
    return db.q("SELECT c.*, coalesce((SELECT sum(j.amount) FROM biz_journal j WHERE j.cash_id=c.id), 0) AS balance "
                "FROM biz_cash_accounts c" + (" WHERE c.active=1" if active else "") + " ORDER BY c.kind DESC, c.id")


def save_cash_account(db: Database, name: str, kind: str = "cash", cash_id: Optional[int] = None) -> int:
    name = " ".join((name or "").split())
    if not name:
        raise ValueError(_("Give it a name."))
    if kind not in ("cash", "bank"):
        raise ValueError(kind)
    if cash_id and db.scalar("SELECT kind FROM biz_cash_accounts WHERE id=?", (cash_id,)) != kind and \
            db.scalar("SELECT 1 FROM biz_journal WHERE cash_id=? LIMIT 1", (cash_id,)):
        raise ValueError(_("The type of an account in use can't change."))
    return _save(db, "biz_cash_accounts", {"name": name, "kind": kind}, cash_id)


def set_cash_active(db: Database, cash_id: int, on: bool) -> None:
    if not on and db.scalar("SELECT sum(amount) FROM biz_journal WHERE cash_id=?", (cash_id,), 0):
        raise ValueError(_("This account still holds money. Transfer it first."))
    db.x("UPDATE biz_cash_accounts SET active=? WHERE id=?", (int(on), cash_id))


def lock_date(db: Database) -> Optional[date]:
    v = db.scalar("SELECT lock_date FROM biz_closings ORDER BY created_at DESC, id DESC LIMIT 1")
    return date.fromisoformat(v) if v else None
