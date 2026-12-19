"""The business account: money arithmetic, catalog, documents, stock, ledger, payroll, sync."""
import random
import sys
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lifer.business import core, money  # noqa: E402
from lifer.business.money import Currency, Line, Tax, compute  # noqa: E402
from lifer.db import BUSINESS, Database  # noqa: E402

T = date.today()
EUR, TND = Currency("EUR", 2), Currency("TND", 3)


@pytest.fixture
def db():
    d = Database(":memory:", BUSINESS)
    yield d
    d.close()


# ---------------------------------------------------------------- numbers
def test_reading_and_writing_numbers():
    assert EUR.parse("1 234,50") == EUR.parse("1,234.50") == EUR.parse("1.234,50") == 123450
    assert EUR.parse("12.345") is None and TND.parse("12.345") == 12345        # more decimals than the currency has
    assert EUR.parse("٣٫٥") == 350 and EUR.parse("-3") == -300
    assert all(EUR.parse(x) is None for x in ("", "abc", "1e5", "--2", ".", None))
    assert EUR.fmt(-123456789) == "\u200e−1\u202f234\u202f567.89\u00a0EUR" and Currency("JPY", 0).fmt(1500, False) == "1\u202f500"
    assert money.fmt_qty(1500) == "1.5" and money.fmt_rate(19000) == "19%"
    for n in (0, 5, 99, 100, -1050, 123456):
        assert EUR.parse(EUR.plain(n)) == n and TND.parse(TND.plain(n)) == n
    assert money.rnd(Fraction(5, 2)) == 3 and money.rnd(Fraction(-5, 2)) == -3 and money.rnd(Fraction(12, 5)) == 2


def test_taxes_on_top_included_fixed_and_compound():
    vat, inc = Tax(1, "VAT", 20000), Tax(2, "Incl", 20000, included=True)
    eco, levy = Tax(3, "Eco", 50, kind="fixed"), Tax(4, "Levy", 10000, compound=True)
    t = compute([Line(2000, 1000 * 100, taxes=[vat])])
    assert (t.net, t.tax, t.total) == (2000, 400, 2400)
    t = compute([Line(1000, 12000 * 100, taxes=[inc])])
    assert (t.net, t.tax, t.total) == (10000, 2000, 12000)
    t = compute([Line(3000, 1000 * 100, taxes=[eco, vat])])                      # VAT is not charged on the eco tax
    assert (t.tax, t.total) == (150 + 600, 3750)
    t = compute([Line(1000, 10000 * 100, taxes=[vat, levy])])                   # 10% of 100 + 20
    assert (t.tax, t.total) == (2000 + 1200, 13200) and t.taxes[1][1] == 12000
    t = compute([Line(1000, 10000 * 100, discount=25000, taxes=[vat])])
    assert (t.net, t.tax) == (7500, 1500)


def test_a_stamp_duty_is_charged_once_per_document():
    vat, inc = Tax(1, "VAT", 19000), Tax(2, "Incl", 19000, included=True)
    stamp, levy = Tax(5, "Stamp", 1000, kind="document"), Tax(4, "Levy", 10000, compound=True)
    t = compute([Line(1000, 10000 * 100, taxes=[vat, stamp]), Line(2000, 5000 * 100, taxes=[stamp, vat])])
    assert (t.net, t.tax, t.total) == (20000, 3800 + 1000, 24800)               # 1.000 TND once, not twice
    assert [x[2] for x in t.taxes] == [3800, 1000] and t.taxes[1][1] == 0         # its base is 0
    t = compute([Line(1000, 11900 * 100, taxes=[stamp, inc, levy])])            # included and compound unaffected
    assert (t.net, t.total) == (10000, 11900 + 1000 + 1190)
    t = compute([Line(1000, 10000 * 100, taxes=[vat])])
    assert t.tax == 1900 and not [x for x in t.taxes if x[0].kind == "document"]


def test_cents_always_add_up():
    vat, inc = Tax(1, "VAT", 19000), Tax(2, "Incl", 5500, included=True)
    t = compute([Line(1000, 33 * 100, taxes=[vat]) for _i in range(3)])           # 3 x 0.0627 = 0.1881
    assert t.tax == 19 and t.net == 99
    r = random.Random(1)
    for _i in range(300):
        lines = [Line(r.randrange(1, 9000), r.randrange(1, 10 ** 6), r.choice((0, 0, 12500)),
                      r.choice(([], [vat], [inc], [inc, vat]))) for _j in range(r.randrange(1, 7))]
        t = compute(lines)
        assert t.net == sum(x.net for x in lines) and t.tax == sum(x.tax for x in lines) == sum(a for *_x, a in t.taxes)
        paid = sum(money.rnd(Fraction(x.qty * x.price, 10 ** 5) * Fraction(100000 - x.discount, 100000)) for x in lines
                   if all(q.included for q in x.taxes))
        assert paid == sum(x.net + x.tax for x in lines if all(q.included for q in x.taxes))  # price never changes
        for tax, base, amt in t.taxes:
            assert abs(amt - Fraction(base * tax.rate, 100000)) <= 1


# ---------------------------------------------------------------- catalog
def test_business_tables_exist_only_in_business_accounts(db, tmp_path):
    assert db.scalar("SELECT count(*) FROM biz_accounts") == len(core.ACCOUNTS)
    p = Database(tmp_path / "p.db")
    assert not p.scalar("SELECT 1 FROM sqlite_master WHERE name LIKE 'biz_%'")
    again = Database(tmp_path / "b.db", BUSINESS)
    again.close()
    assert Database(tmp_path / "b.db").business                                  # the file knows what it is


def test_contacts_and_items(db):
    with pytest.raises(ValueError):
        core.save_contact(db, {"name": " "})
    with pytest.raises(ValueError):
        core.save_contact(db, {"name": "X", "customer": False, "supplier": False})
    c = core.save_contact(db, {"name": "Café  Étoile", "supplier": True, "phone": "71 000"})
    assert core.contacts(db, "supplier", "etoile")[0]["name"] == "Café Étoile" and not core.contacts(db, query="zzz")
    assert core.remove_contact(db, c) and not core.contacts(db)

    a = core.save_item(db, {"name": "Lamp", "sku": "L1", "price": 10000, "stocked": True, "tax_ids": [1]})
    with pytest.raises(ValueError):
        core.save_item(db, {"name": "Other", "sku": "L1"})
    s = core.save_item(db, {"name": "Repair", "type": core.SERVICE, "stocked": True})
    assert core.item(db, a)["on_hand"] == 0 and core.item(db, s)["on_hand"] is None
    assert core.ids(core.item(db, a)["tax_ids"]) == [1]


def test_currency_is_fixed_once_amounts_exist(db):
    core.set_currency(db, "tnd")
    assert core.currency(db) == TND
    with pytest.raises(ValueError):
        core.set_currency(db, "EURO")
    core.save_item(db, {"name": "Lamp", "price": 1})
    with pytest.raises(ValueError):
        core.set_currency(db, "EUR")
    core.set_currency(db, "TND", 3)                                              # unchanged: fine


def test_ledger_accounts(db):
    core.save_account(db, "6035", "Fuel", core.COSTS, new=True)
    with pytest.raises(ValueError):
        core.save_account(db, "6035", "Again", core.COSTS, new=True)
    with pytest.raises(ValueError):
        core.save_account(db, core.SALES, "Sales", core.COSTS)
    with pytest.raises(ValueError):
        core.set_account_active(db, core.SALES, False)
    core.set_account_active(db, "6035", False)
    assert "6035" not in [a["code"] for a in core.accounts(db, core.COSTS)]


# ---------------------------------------------------------------- documents
from lifer.business import docs  # noqa: E402


def books_balance(db):
    """Every record in the journal is balanced, and stock and receivables agree with it."""
    off = db.q("SELECT source, source_id, sum(amount) s FROM biz_journal GROUP BY source, source_id HAVING s<>0")
    assert not off, [tuple(r) for r in off]
    bal = lambda code: db.scalar("SELECT sum(amount) FROM biz_journal WHERE account=?", (code,), 0)  # noqa: E731
    assert bal(core.STOCK) == db.scalar("SELECT sum(value) FROM biz_stock_moves", (), 0)
    for kinds, code, sign, side in ((("invoice", "credit"), core.RECEIVABLE, 1, "customer"),
                                    (("bill", "refund"), core.PAYABLE, -1, "supplier")):
        docs_left = (db.scalar("SELECT sum(balance) FROM biz_balances WHERE kind=?", (kinds[0],), 0)
                     - db.scalar("SELECT sum(balance) FROM biz_balances WHERE kind=?", (kinds[1],), 0))
        free = sum(docs.payment_left(db, r[0]) for r in db.q("SELECT id FROM biz_payments WHERE side=?", (side,)))
        assert sign * bal(code) == docs_left - free


def balance(db, code):
    return db.scalar("SELECT sum(amount) FROM biz_journal WHERE account=?", (code,), 0)


@pytest.fixture
def shop(db):
    """A business with a tax, a customer, a supplier, a stocked product, a service, cash and bank."""
    db.vat = core.save_tax(db, "VAT 20%", 20000)
    db.ann = core.save_contact(db, {"name": "Ann", "address": "1 Main St"})
    db.sup = core.save_contact(db, {"name": "Parts Ltd", "customer": False, "supplier": True})
    db.lamp = core.save_item(db, {"name": "Lamp", "price": 100_00_00, "cost": 60_00_00, "stocked": True,
                                  "tax_ids": [db.vat], "buy_tax_ids": [db.vat]})
    db.work = core.save_item(db, {"name": "Repair", "type": "service", "price": 50_00_00, "tax_ids": [db.vat]})
    db.cash, db.bank = core.save_cash_account(db, "Till"), core.save_cash_account(db, "Bank", "bank")
    yield db
    books_balance(db)


def make(db, kind, contact, *rows, day=None, issue=True, **kw):
    """rows: (item id, quantity, price or None)"""
    ls = []
    for item, qty, price in rows:
        ln = docs.line_from_item(db, item, kind)
        ls.append({**ln, "qty": qty * 1000, "price": ln["price"] if price is None else price})
    did = docs.save_draft(db, kind, ls, contact_id=contact, day=day, **kw)
    if issue:
        docs.issue(db, did)
    return did


def test_invoice_gets_number_copy_and_lock(shop):
    db = shop
    did = make(db, "invoice", db.ann, (db.work, 2, None), issue=False)
    assert docs.doc(db, did)["number"] == "" and balance(db, core.SALES) == 0    # a draft is not in the books
    assert docs.issue(db, did) == f"INV-{T.year}-0001"
    d = docs.doc(db, did)
    assert (d["net"], d["tax"], d["total"], d["balance"]) == (10000, 2000, 12000, 12000)
    assert d["due_date"] == str(T + timedelta(days=30))
    core.save_contact(db, {"name": "Ann Renamed"}, db.ann)                       # later changes don't touch it
    core.save_tax(db, "VAT 25%", 25000, tax_id=db.vat)
    assert docs.contact_name(db, docs.doc(db, did)) == "Ann"
    assert [(t["name"], t["amount"]) for t in docs.doc_taxes(db, did)] == [("VAT 20%", 2000)]
    for sql in ("UPDATE biz_docs SET total=1", "DELETE FROM biz_docs", "UPDATE biz_doc_lines SET net=1",
                "DELETE FROM biz_doc_lines", "INSERT INTO biz_doc_lines(doc_id) VALUES(%d)" % did,
                "DELETE FROM biz_doc_taxes", "INSERT INTO biz_docs(kind,status,date) VALUES('invoice','issued','2020-01-01')"):
        with pytest.raises(Exception, match="cannot be changed"):
            db.x(sql)
    with pytest.raises(ValueError):
        docs.issue(db, did)
    with pytest.raises(ValueError):
        docs.delete_draft(db, did)
    other = make(db, "invoice", db.ann, (db.work, 1, None), issue=False)
    with pytest.raises(Exception, match="cannot be changed"):                    # a draft line can't join an issued invoice
        db.x("UPDATE biz_doc_lines SET doc_id=? WHERE doc_id=?", (did, other))
    docs.delete_draft(db, other)
    assert (balance(db, core.RECEIVABLE), balance(db, core.SALES), balance(db, core.TAX_OUT)) == (12000, -10000, -2000)


def test_numbers_never_repeat_when_backdating(shop):
    db = shop
    d0 = date(T.year, 1, 1)
    last = date(T.year - 1, 6, 1)
    n = [docs.doc(db, make(db, "invoice", db.ann, (db.work, 1, None), day=d))["number"] for d in (d0, last, d0, last, d0)]
    y, p = T.year, T.year - 1
    assert n == [f"INV-{y}-0001", f"INV-{p}-0001", f"INV-{y}-0002", f"INV-{p}-0002", f"INV-{y}-0003"]
    make(db, "invoice", db.ann, (db.work, 1, None), issue=False)
    assert docs.doc(db, make(db, "quote", db.ann, (db.work, 1, None)))["number"] == f"Q-{y}-0001"


def test_invoice_numbers_follow_the_dates(shop):
    db = shop
    d0 = date(T.year, 1, 1)
    make(db, "invoice", db.ann, (db.work, 1, None), day=d0 + timedelta(days=10))
    late = make(db, "invoice", db.ann, (db.work, 1, None), day=d0 + timedelta(days=3), issue=False)
    with pytest.raises(ValueError, match=f"INV-{T.year}-0001 is dated"):
        docs.issue(db, late)                                                      # before the last one: refused
    assert docs.doc(db, late)["status"] == "draft"
    make(db, "invoice", db.ann, (db.work, 1, None), day=d0 + timedelta(days=10))  # the same day is fine
    make(db, "bill", db.sup, (db.lamp, 1, None), day=d0)                          # bills are not concerned
    old = ledger.opening_document(db, "invoice", db.ann, 5000, "F-17", d0 - timedelta(days=400))
    assert docs.doc(db, old)["number"] == f"INV-OB-{(d0 - timedelta(days=400)).year}-0001"
    ledger.opening_document(db, "invoice", db.ann, 5000, "F-12", d0 - timedelta(days=500))   # opening ones: any order
    assert not ledger.problems(db)
    db.x("UPDATE _sync_state SET applying=1")                                     # what sync could bring from offline devices
    db.x("UPDATE biz_docs SET date=? WHERE number=?", (d0.isoformat(), f"INV-{T.year}-0002"))
    db.x("UPDATE _sync_state SET applying=0")
    assert any("is dated before a document with a lower number" in p for p in ledger.problems(db))


def test_bad_drafts_are_refused(shop):
    db = shop
    ln = docs.line_from_item(db, db.work, "invoice")
    for bad in ({"qty": 0}, {"qty": -1}, {"discount": 100001}, {"price": -1}, {"description": " "}):
        with pytest.raises(ValueError):
            docs.save_draft(db, "invoice", [{**ln, **bad}])
    with pytest.raises(ValueError):
        docs.save_draft(db, "invoice", [ln], day=T, due=T - timedelta(days=1))
    empty = docs.save_draft(db, "invoice", [], contact_id=db.ann)
    with pytest.raises(ValueError):
        docs.issue(db, empty)
    nobody = docs.save_draft(db, "bill", [ln])
    with pytest.raises(ValueError):
        docs.issue(db, nobody)
    docs.delete_draft(db, empty)
    assert docs.doc(db, empty) is None


def test_a_quote_is_never_invoiced_twice(shop):
    db = shop
    q = make(db, "quote", db.ann, (db.work, 10, None), (db.lamp, 2, None))
    first = docs.convert(db, q)
    twin = docs.convert(db, q)                                                   # two drafts made before either is issued
    rows = [docs.line_dict(r) for r in docs.lines(db, first)]
    rows[0]["qty"] = 4000
    docs.save_draft(db, "invoice", rows, doc_id=first, contact_id=db.ann)
    docs.issue(db, first)
    assert docs.doc(db, q)["status"] == "accepted" and docs.progress(db, q) == "part"
    with pytest.raises(ValueError, match="more than what is left"):
        docs.issue(db, twin)
    docs.delete_draft(db, twin)
    rest = docs.convert(db, q)
    assert [(r["description"], r["qty"]) for r in docs.lines(db, rest)] == [("Repair", 6000)]
    docs.issue(db, rest)
    assert docs.progress(db, q) == "all"
    with pytest.raises(ValueError):
        docs.convert(db, q)
    with pytest.raises(ValueError):
        docs.set_status(db, q, "draft")


def test_payments_partial_advance_and_reversal(shop):
    db = shop
    a = make(db, "invoice", db.ann, (db.work, 1, None), due=T)                   # 60.00
    b = make(db, "invoice", db.ann, (db.work, 2, None))                          # 120.00
    docs.pay(db, "customer", db.cash, 2000, contact_id=db.ann, docs={a: 2000})
    assert docs.doc(db, a)["balance"] == 4000
    assert {r.id: r.state for r in docs.listing(db, "invoice")} == {a: "part", b: "open"}
    with pytest.raises(ValueError, match="more than what is left"):
        docs.pay(db, "customer", db.cash, 9000, contact_id=db.ann, docs={a: 4001})
    assert db.scalar("SELECT count(*) FROM biz_payments") == 1                   # nothing half recorded
    with pytest.raises(ValueError):
        docs.pay(db, "customer", db.cash, 100, docs={a: 200})
    with pytest.raises(ValueError):
        docs.pay(db, "supplier", db.cash, 100, contact_id=db.sup, docs={a: 100})

    assert docs.spread(db, "invoice", db.ann, 20000) == {a: 4000, b: 12000}      # oldest due first
    p = docs.pay(db, "customer", db.bank, 20000, contact_id=db.ann, docs=docs.spread(db, "invoice", db.ann, 20000))
    assert docs.payment_left(db, p) == 4000 and docs.contact_balance(db, db.ann) == (-4000, 0)
    c = make(db, "invoice", db.ann, (db.work, 1, None))
    docs.use_advance(db, p, c, 4000)
    assert docs.doc(db, c)["balance"] == 2000 and not docs.advances(db, "customer", db.ann)
    with pytest.raises(ValueError):
        docs.use_advance(db, p, c, 1)

    docs.reverse_payment(db, p)
    assert [docs.doc(db, x)["balance"] for x in (a, b, c)] == [4000, 12000, 6000]
    assert balance(db, core.BANK) == 0 and balance(db, core.CASH) == 2000
    with pytest.raises(ValueError):
        docs.reverse_payment(db, p)
    with pytest.raises(Exception, match="cannot be changed"):
        db.x("DELETE FROM biz_payments")


def test_credit_notes(shop):
    db = shop
    make(db, "bill", db.sup, (db.lamp, 10, 40_00_00))
    inv = make(db, "invoice", db.ann, (db.lamp, 4, None))                        # 480.00, goods cost 160.00
    assert core.item(db, db.lamp)["on_hand"] == 6000 and balance(db, core.COST_OF_SALES) == 16000
    cn = docs.convert(db, inv)
    rows = [docs.line_dict(r) for r in docs.lines(db, cn)]
    rows[0]["price"] *= 2
    docs.save_draft(db, "credit", rows, doc_id=cn, contact_id=db.ann)
    with pytest.raises(ValueError, match="more than"):                           # can't credit more than was invoiced
        docs.issue(db, cn)
    rows[0].update(price=rows[0]["price"] // 2, qty=1000)
    docs.save_draft(db, "credit", rows, doc_id=cn, contact_id=db.ann)
    docs.issue(db, cn)                                                           # one lamp back: 120.00
    assert core.item(db, db.lamp)["on_hand"] == 7000 and balance(db, core.COST_OF_SALES) == 12000
    docs.use_credit(db, cn, inv, 5000)
    docs.pay_back(db, cn, db.cash, 7000)
    assert docs.doc(db, cn)["balance"] == 0 and docs.doc(db, inv)["balance"] == 43000
    assert balance(db, core.CASH) == -7000 and docs.contact_balance(db, db.ann) == (43000, 0)
    with pytest.raises(ValueError):
        docs.pay_back(db, cn, db.cash, 1)
    docs.write_off(db, inv, 43000)
    assert docs.listing(db, "invoice")[0].state == "paid" and balance(db, core.BAD_DEBTS) == 43000


def test_a_price_only_credit_moves_no_goods(shop):
    db = shop
    make(db, "bill", db.sup, (db.lamp, 10, 40_00_00))
    inv = make(db, "invoice", db.ann, (db.lamp, 2, None))                         # stock 8, goods cost 80.00
    before = (core.item(db, db.lamp)["on_hand"], core.item(db, db.lamp)["stock_value"], balance(db, core.COST_OF_SALES))
    cn = docs.convert(db, inv)
    rows = [{**docs.line_dict(r), "price": r["price"] // 10, "restock": 0} for r in docs.lines(db, cn)]
    docs.save_draft(db, "credit", rows, doc_id=cn, contact_id=db.ann)
    docs.issue(db, cn)                                                            # 10 % off, the customer keeps the lamps
    assert (core.item(db, db.lamp)["on_hand"], core.item(db, db.lamp)["stock_value"],
            balance(db, core.COST_OF_SALES)) == before
    assert balance(db, core.SALES) == -(200_00 - 20_00) and docs.lines(db, cn)[0]["stocked"] == 0


def test_restock_switch_for_returns_and_refunds(shop):
    db = shop
    bill = make(db, "bill", db.sup, (db.lamp, 10, 40_00_00))
    inv = make(db, "invoice", db.ann, (db.lamp, 4, None))
    back = docs.save_draft(db, "credit", [{**docs.remaining(db, inv)[0], "qty": 1000}], contact_id=db.ann, source_id=inv)
    docs.issue(db, back)                                                          # the default: the lamp comes back
    assert core.item(db, db.lamp)["on_hand"] == 7000
    lower = docs.save_draft(db, "refund", [{**docs.remaining(db, bill)[0], "qty": 7000, "price": 5_00_00, "restock": 0}],
                            contact_id=db.sup, source_id=bill)
    docs.issue(db, lower)                                                         # the supplier gives 5.00 back per lamp
    assert core.item(db, db.lamp)["on_hand"] == 7000 and core.item(db, db.lamp)["stock_value"] == 28000
    assert balance(db, core.STOCK_DIFF) == -3500 and docs.lines(db, lower)[0]["account"] == core.STOCK_DIFF
    sent = docs.save_draft(db, "refund", [{**docs.remaining(db, bill)[0], "qty": 2000}], contact_id=db.sup, source_id=bill)
    docs.issue(db, sent)                                                          # two lamps go back
    assert core.item(db, db.lamp)["on_hand"] == 5000


def test_stock_at_average_cost(shop):
    db = shop
    make(db, "bill", db.sup, (db.lamp, 10, 10_00_00))
    make(db, "bill", db.sup, (db.lamp, 5, 13_00_00))                             # 15 pieces worth 165.00: 11.00 each
    inv = make(db, "invoice", db.ann, (db.lamp, 3, None))
    assert docs.lines(db, inv)[0]["cost_total"] == 3300
    make(db, "bill", db.sup, (db.lamp, 12, 20_00_00), day=T - timedelta(days=9))  # a late bill: the past cost stays
    assert docs.lines(db, inv)[0]["cost_total"] == 3300
    it = core.item(db, db.lamp)
    assert (it["on_hand"], it["stock_value"]) == (24000, 13200 + 24000)
    back = docs.save_draft(db, "refund", [{**docs.line_from_item(db, db.lamp, "refund"), "qty": 4000, "price": 20_00_00}],
                           contact_id=db.sup)
    docs.issue(db, back)
    assert core.item(db, db.lamp)["stock_value"] == 37200 - 6200 and balance(db, core.STOCK_DIFF) == 6200 - 8000
    assert docs.count_stock(db, db.lamp, 19000) == -1000 and docs.count_stock(db, db.lamp, 19000) == 0
    docs.adjust_stock(db, db.lamp, -19000, "loss")
    assert (core.item(db, db.lamp)["on_hand"], core.item(db, db.lamp)["stock_value"]) == (0, 0)   # no value left behind
    docs.adjust_stock(db, db.lamp, 2000, "opening", cost=5_00_00)
    assert balance(db, core.OPENING) == -1000
    with pytest.raises(ValueError):
        docs.adjust_stock(db, db.work, 1000, "count")


def test_selling_before_buying_uses_the_usual_price(shop):
    db = shop
    inv = make(db, "invoice", db.ann, (db.lamp, 1, None), (db.lamp, 2, None))
    assert [r["cost_total"] for r in docs.lines(db, inv)] == [6000, 12000]
    assert core.item(db, db.lamp)["on_hand"] == -3000
    with pytest.raises(ValueError):
        core.save_item(db, {"stocked": False}, db.lamp)


def test_random_trading_keeps_the_books_balanced(shop):
    db, r = shop, random.Random(4)
    for _i in range(60):
        kind = r.choice(("bill", "invoice", "invoice", "bill"))
        who = db.sup if kind == "bill" else db.ann
        did = make(db, kind, who, *[(r.choice((db.lamp, db.work)), r.randrange(1, 9), r.randrange(1, 10 ** 6))
                                    for _j in range(r.randrange(1, 4))])
        act = r.random()
        left = docs.doc(db, did)["balance"]
        if act < .3:
            docs.pay(db, docs.side_of(kind), db.bank, left + r.choice((0, 500)), contact_id=who, docs={did: left})
        elif act < .5:
            back = docs.convert(db, did)
            rows = [{**docs.line_dict(x), "restock": r.choice((0, 1))} for x in docs.lines(db, back)]
            docs.save_draft(db, docs.NEXT[kind], rows, doc_id=back, contact_id=who)
            docs.issue(db, back)
            docs.use_credit(db, back, did, left)
        elif act < .6:
            docs.reverse_payment(db, docs.pay(db, docs.side_of(kind), db.cash, left, contact_id=who, docs={did: left}))
        elif act < .7:
            docs.write_off(db, did, left)
    books_balance(db)


# ---------------------------------------------------------------- pdf
def test_arabic_letters_are_joined():
    from lifer.business.arabic import shape
    assert shape("بيت") == "\ufe91\ufef4\ufe96" and shape("لا") == "\ufefb" and shape("دار") == "\ufea9\ufe8d\ufead"
    assert shape("بلا") == "\ufe91\ufefc" and shape("INV-1") == "INV-1"
    assert shape("بَيت")[0] == "\ufe91"                                          # vowel marks don't break a joint


@pytest.mark.parametrize("lang", ["en", "fr", "ar"])
def test_pdf_in_every_language(shop, lang):
    from lifer import i18n
    from lifer.business import pdf
    db = shop
    core.put(db, "biz_name", "متجر Démo")
    core.save_contact(db, {"name": "شركة النور 日本"}, db.ann)                    # letters the fonts lack must not crash it
    did = make(db, "invoice", db.ann, *[(db.work, 1, None)] * 45, (db.lamp, 1, None), note="شكرا — thanks " * 30)
    draft = make(db, "quote", db.ann, (db.work, 1, None), issue=False)
    try:
        i18n.set_lang(lang)
        data = pdf.document(db, did)
        assert data.startswith(b"%PDF") and data.count(b"/Type /Page\n") >= 2 and len(data) < 300_000
        assert pdf.document(db, draft).startswith(b"%PDF")
    finally:
        i18n.set_lang("en")


# ---------------------------------------------------------------- sync
def test_two_devices_sell_offline(tmp_path):
    from hrana_mock import MockTurso
    from lifer.sync import CloudSync
    cloud = MockTurso()
    try:
        a, b = Database(tmp_path / "a.db", BUSINESS), Database(tmp_path / "b.db", BUSINESS)
        sa, sb = CloudSync(a), CloudSync(b)
        vat = core.save_tax(a, "VAT", 20000)
        ann = core.save_contact(a, {"name": "Ann"})
        lamp = core.save_item(a, {"name": "Lamp", "price": 10_00_00, "stocked": True, "tax_ids": [vat]})
        cash = core.save_cash_account(a, "Till")
        docs.adjust_stock(a, lamp, 10000, "opening", cost=4_00_00)
        sa.connect(cloud.url, "secret", "upload")
        sb.connect(cloud.url, "secret", "download")
        for s in (sa, sb):
            s.stop()
        cloud.offline = True
        ids = [make(x, "invoice", ann, (lamp, n, None)) for x, n in ((a, 2), (b, 3))]
        nums = [docs.doc(x, i)["number"] for x, i in zip((a, b), ids)]
        assert nums == [f"INV-{T.year}-0001", f"INV-B-{T.year}-0001"]
        cloud.offline = False
        assert sa.sync_once() and sb.sync_once() and sa.sync_once()
        docs.pay(b, "customer", cash, 2400, contact_id=ann, docs={ids[0]: 2400})      # b is paid for a's invoice
        assert sb.sync_once() and sa.sync_once()
        for x in (a, b):
            assert core.item(x, lamp)["on_hand"] == 5000
            assert [docs.doc(x, i)["balance"] for i in ids] == [0, 3600]
            books_balance(x)
            with pytest.raises(Exception, match="cannot be changed"):                # locked on both sides
                x.x("UPDATE biz_docs SET total=0")
    finally:
        cloud.close()


# ---------------------------------------------------------------- ledger
from lifer.business import hr, ledger, work  # noqa: E402

Y0, YE = date(T.year, 1, 1), date(T.year, 12, 31)


def sheet_ok(db, on=YE):
    b = ledger.balance_sheet(db, on)
    assert b["assets_total"] == b["liabilities_total"] + b["equity_total"]
    return b


def test_expenses_transfers_and_owner_money(shop):
    db = shop
    ledger.owner_money(db, db.bank, 100000, True)
    ledger.transfer(db, db.bank, db.cash, 30000)
    e = ledger.add_expense(db, db.cash, "6000", 12000, tax_id=db.vat, description="Shop rent")
    r = db.one("SELECT net, tax FROM biz_expenses")
    assert (r["net"], r["tax"]) == (10000, 2000) and balance(db, core.TAX_IN) == 2000
    ledger.owner_money(db, db.cash, 5000, False)
    assert {c["name"]: c["balance"] for c in core.cash_accounts(db)} == {"Till": 13000, "Bank": 70000}
    ledger.reverse(db, "expense", e)
    assert balance(db, "6000") == 0 and core.cash_accounts(db)[0]["balance"] == 25000
    with pytest.raises(ValueError):
        ledger.reverse(db, "expense", e)
    with pytest.raises(ValueError):
        core.set_cash_active(db, db.cash, False)                                 # still holds money
    for bad in (lambda: ledger.transfer(db, db.cash, db.cash, 5), lambda: ledger.transfer(db, db.cash, db.bank, 0),
                lambda: ledger.add_expense(db, db.cash, core.SALES, 5), lambda: ledger.add_expense(db, 0, "6000", 5)):
        with pytest.raises(ValueError):
            bad()
    sheet_ok(db)


def test_entries_by_hand(shop):
    db = shop
    e = ledger.add_entry(db, [("1500", 9000, None), (core.BANK, -9000, db.bank)], "Van")
    for bad in ([("1500", 5, None), ("2400", -4, None)], [("1500", 5, None)], [("9999", 5, None), ("1500", -5, None)],
                [(core.RECEIVABLE, 5, None), ("1500", -5, None)], [(core.CASH, 5, None), ("1500", -5, None)],
                [(core.CASH, 5, db.bank), ("1500", -5, None)]):
        with pytest.raises(ValueError):
            ledger.add_entry(db, bad)
    ledger.reverse(db, "entry", e)
    assert balance(db, "1500") == 0
    ledger.opening_cash(db, db.bank, 50000)
    inv = ledger.opening_document(db, "invoice", db.ann, 20000, "OLD-7", T - timedelta(days=40), T - timedelta(days=10))
    assert balance(db, core.OPENING) == -70000 and balance(db, core.SALES) == 0
    docs.pay(db, "customer", db.bank, 20000, contact_id=db.ann, docs={inv: 20000})
    sheet_ok(db)


def test_profit_and_balance_sheet_with_a_loss(shop):
    db = shop
    last = date(T.year - 1, 12, 15)
    make(db, "bill", db.sup, (db.lamp, 10, 60_00_00), day=last)                  # goods in stock are not an expense
    assert ledger.profit_loss(db, date(1, 1, 1), YE)["profit"] == 0
    make(db, "invoice", db.ann, (db.lamp, 1, None), day=last)                    # 100 - 60 = 40 profit last year
    ledger.add_expense(db, db.bank, "6000", 500_00, day=max(Y0, T))             # a 500 loss this year
    b = sheet_ok(db)
    assert (b["profit_before"], b["profit_year"]) == (4000, -50000) and b["equity_total"] == -46000   # a loss lowers equity
    assert sheet_ok(db, date(T.year - 1, 12, 31))["profit_year"] == 4000
    p = ledger.profit_loss(db, date(T.year - 1, 1, 1), date(T.year - 1, 12, 31))
    assert (p["income_total"], p["costs_total"], p["profit"]) == (10000, 6000, 4000)
    assert sum(i for _m, i, _o in ledger.months(db, 24)) == 10000


def test_stamp_duty_in_the_books_and_the_tax_report(shop):
    db = shop
    stamp = core.save_tax(db, "Stamp", 1000, "document", included=True, compound=True)
    assert core.tax_map(db)[stamp].included is False                             # a stamp is always on top
    inv = make(db, "invoice", db.ann, (db.work, 1, None), (db.work, 2, None), issue=False)
    rows = [{**docs.line_dict(r), "tax_ids": [db.vat, stamp]} for r in docs.lines(db, inv)]
    docs.save_draft(db, "invoice", rows, doc_id=inv, contact_id=db.ann)
    docs.issue(db, inv)
    d = docs.doc(db, inv)
    assert (d["net"], d["tax"], d["total"]) == (15000, 3000 + 1000, 19000)
    assert sum(r["tax"] for r in docs.lines(db, inv)) == d["tax"]
    cn = docs.convert(db, inv)                                                    # a credit note starts without the stamp
    assert all(stamp not in docs.line_dict(r)["tax_ids"] for r in docs.lines(db, cn))
    docs.delete_draft(db, cn)
    core.save_tax(db, "Timbre fiscal", 1000, "document", tax_id=stamp)           # renamed: still one row
    ledger.add_expense(db, db.bank, "6080", 3000, tax_id=stamp)
    r = ledger.tax_report(db, T - timedelta(days=1), T)
    assert r["sales"][-1] == ("Timbre fiscal", 0, 1000, "document") and r["purchases"] == [("Timbre fiscal", 0, 1000, "document")]
    assert r["to_pay"] == -(balance(db, core.TAX_OUT) + balance(db, core.TAX_IN)) == 3000


def test_tax_report_and_aged_balances(shop):
    db = shop
    inv = make(db, "invoice", db.ann, (db.work, 4, None), day=T - timedelta(days=100), due=T - timedelta(days=45))
    make(db, "invoice", db.ann, (db.work, 1, None), due=T)
    cn = docs.convert(db, inv)
    rows = [docs.line_dict(r) for r in docs.lines(db, cn)]
    rows[0]["qty"] = 1000
    docs.save_draft(db, "credit", rows, doc_id=cn, contact_id=db.ann)
    docs.issue(db, cn)
    make(db, "bill", db.sup, (db.lamp, 1, 10_00_00))
    ledger.add_expense(db, db.bank, "6000", 1200, tax_id=db.vat)
    r = ledger.tax_report(db, T - timedelta(days=120), T)
    assert r["sales"] == [("VAT 20%", 20000, 4000, "percent")] and r["purchases"] == [("VAT 20%", 2000, 400, "percent")]
    assert r["to_pay"] == 3600
    assert r["to_pay"] == -(balance(db, core.TAX_OUT) + balance(db, core.TAX_IN))
    docs.pay(db, "customer", db.bank, 500, contact_id=db.ann)
    a = ledger.aged(db, "customer")
    assert len(a) == 1 and a[0]["ages"] == [6000, 0, 24000, 0, 0] and a[0]["credit"] == 6500
    assert a[0]["total"] == docs.contact_balance(db, db.ann)[0] == balance(db, core.RECEIVABLE)
    assert ledger.aged(db, "supplier")[0]["total"] == 1200


def test_closing_a_period(shop):
    db = shop
    lock = T - timedelta(days=30)
    old = make(db, "invoice", db.ann, (db.work, 1, None), day=lock - timedelta(days=5))
    draft = make(db, "invoice", db.ann, (db.work, 1, None), day=lock, issue=False)
    with pytest.raises(ValueError, match="drafts"):
        ledger.close_period(db, lock)
    with pytest.raises(ValueError):
        ledger.close_period(db, T)
    docs.delete_draft(db, draft)
    ledger.close_period(db, lock)
    ledger_before = ledger.profit_loss(db, date(1, 1, 1), lock)
    late = make(db, "invoice", db.ann, (db.work, 1, None), day=lock, issue=False)
    n = db.scalar("SELECT count(*) FROM biz_journal")
    for bad in (lambda: docs.issue(db, late), lambda: docs.pay(db, "customer", db.cash, 10, contact_id=db.ann, day=lock),
                lambda: ledger.add_expense(db, db.cash, "6000", 10, day=lock), lambda: docs.write_off(db, old, 10, lock),
                lambda: docs.adjust_stock(db, db.lamp, 1000, "count", lock), lambda: ledger.transfer(db, db.cash, db.bank, 1, lock),
                lambda: ledger.owner_money(db, db.cash, 1, True, lock)):
        with pytest.raises(Exception, match="This period is closed"):
            bad()
    assert db.scalar("SELECT count(*) FROM biz_journal") == n and docs.doc(db, late)["status"] == "draft"
    docs.issue(db, docs.convert(db, old))                                        # the correction is dated today
    assert ledger.profit_loss(db, date(1, 1, 1), lock)["profit"] == ledger_before["profit"]
    with pytest.raises(ValueError):
        ledger.reopen(db, T)
    ledger.reopen(db, None)
    docs.issue(db, late)
    assert not ledger.problems(db)


def test_the_check_finds_what_sync_can_bring(shop):
    db = shop
    a = make(db, "invoice", db.ann, (db.work, 1, None))
    b = make(db, "invoice", db.ann, (db.work, 1, None))
    assert not ledger.problems(db)
    db.x("UPDATE _sync_state SET applying=1")                                    # as if it came from another device
    db.x("UPDATE biz_docs SET number=(SELECT number FROM biz_docs WHERE id=?) WHERE id=?", (a, b))
    db.x("DELETE FROM biz_doc_lines WHERE doc_id=?", (b,))
    text = " ".join(ledger.problems(db))
    assert "2 documents" in text and "have not arrived" in text and "not balanced" in text
    db.x("DELETE FROM biz_docs WHERE id=?", (b,))
    db.x("DELETE FROM biz_doc_taxes WHERE doc_id=?", (b,))
    db.x("UPDATE _sync_state SET applying=0")


def test_csv_is_safe_for_spreadsheets():
    out = ledger.to_csv(["a"], [["=1+1"], ["-5.20"], ["été, x"], [None]]).decode("utf-8-sig").splitlines()
    assert out == ["a", "'=1+1", "-5.20", '"été, x"', '""']


# ---------------------------------------------------------------- staff
def test_leave(db):
    e = hr.save_employee(db, {"name": "Lina", "salary": 300000, "leave_days": 40, "start_date": "2020-01-01"})
    mon = date(2026, 3, 2)
    lid = hr.save_leave(db, e, "paid", mon, mon + timedelta(days=6))              # a week: five working days
    assert hr.leave_left(db, hr.employee(db, e), 2026) == 30 and hr.leave_left(db, hr.employee(db, e), 2025) == 40
    with pytest.raises(ValueError):
        hr.save_leave(db, e, "sick", mon, mon)
    hr.save_leave(db, e, "paid", mon, mon, 1, leave_id=lid)
    assert hr.leave_left(db, hr.employee(db, e), 2026) == 39
    for bad in ((mon, mon - timedelta(days=1), None), (mon + timedelta(days=9), mon + timedelta(days=9), 3)):
        with pytest.raises(ValueError):
            hr.save_leave(db, e, "paid", *bad)


def test_the_working_week_is_the_business_choice(db):
    e = hr.save_employee(db, {"name": "Sami", "salary": 220000, "start_date": "2026-06-14"})   # a Sunday
    weekend = (date(2026, 3, 7), date(2026, 3, 8))                                             # Saturday and Sunday
    with pytest.raises(ValueError):
        hr.save_leave(db, e, "paid", *weekend)                                    # Monday to Friday: no working day
    assert hr.start_run(db, "2026-06") and hr.slips(db, hr.runs(db)[0]["id"])[0]["salary"] == 120000   # 12 of 22 days
    hr.delete_run(db, hr.runs(db)[0]["id"])
    core.set_workdays(db, core.WEEKS["sun_thu"])
    assert core.workdays_set(db) == {6, 0, 1, 2, 3}
    lid = hr.save_leave(db, e, "paid", *weekend)
    assert hr.leaves(db, e)[0]["half_days"] == 2                                  # Sunday is a working day now
    hr.delete_leave(db, lid)
    rid = hr.start_run(db, "2026-06")
    assert hr.slips(db, rid)[0]["salary"] == 130000                               # 13 of 22 days
    with pytest.raises(ValueError):
        core.set_workdays(db, [])


def test_payroll(shop):
    db = shop
    lina = hr.save_employee(db, {"name": "Lina", "salary": 220000, "start_date": "2020-01-01"})
    hr.save_employee(db, {"name": "Max", "salary": 220000, "start_date": "2026-06-16"})      # joins mid month
    hr.save_employee(db, {"name": "Old", "salary": 220000, "start_date": "2020-01-01", "end_date": "2026-05-31"})
    hr.save_rule(db, "Insurance", "deduction", "percent", 9180)
    hr.save_rule(db, "Meal card", "deduction", "fixed", 1000)
    hr.save_rule(db, "Employer insurance", "employer", "percent", 16570)
    hr.save_leave(db, lina, "unpaid", date(2026, 6, 1), date(2026, 6, 2))
    rid = hr.start_run(db, "2026-06")                                            # 22 working days
    s = {hr.json.loads(x["employee"])["name"]: x for x in hr.slips(db, rid)}
    assert set(s) == {"Lina", "Max"}
    assert (s["Lina"]["absence"], s["Lina"]["gross"], s["Lina"]["deductions"]) == (20000, 200000, 18360 + 1000)
    assert s["Max"]["gross"] == 110000 and s["Lina"]["employer"] == 33140
    with pytest.raises(ValueError):
        hr.start_run(db, "2026-06")
    hr.recompute(db, rid, {lina: 50000})
    assert hr.run(db, rid)["gross"] == 360000 and balance(db, core.SALARIES) == 0
    hr.issue_run(db, rid)
    r = hr.run(db, rid)
    assert balance(db, core.SALARIES) == 360000 and balance(db, core.SALARIES_DUE) == -r["net"]
    with pytest.raises(Exception, match="cannot be changed"):
        db.x("UPDATE biz_payslips SET net=0")
    draft = hr.start_run(db, "2026-07")
    with pytest.raises(Exception, match="cannot be changed"):                    # a draft payslip can't join an issued run
        db.x("UPDATE biz_payslips SET run_id=? WHERE run_id=?", (rid, draft))
    hr.delete_run(db, draft)
    with pytest.raises(ValueError):
        hr.pay_run(db, rid, "salaries", db.bank, r["net"] + 1)
    p = hr.pay_run(db, rid, "salaries", db.bank, r["net"])
    hr.pay_run(db, rid, "contributions", db.bank, 100)
    assert hr.due(db, rid) == (0, r["deductions"] + r["employer"] - 100) and balance(db, core.SALARIES_DUE) == 0
    with pytest.raises(ValueError):
        hr.reverse_run(db, rid)
    ledger.reverse(db, "expense", p)
    ledger.reverse(db, "expense", db.scalar("SELECT max(id) FROM biz_expenses WHERE amount=100"))
    hr.reverse_run(db, rid)
    assert all(balance(db, c) == 0 for c in (core.SALARIES, core.EMPLOYER, core.SALARIES_DUE, core.CONTRIBUTIONS_DUE))
    assert hr.start_run(db, "2026-06") and sheet_ok(db)

    from lifer.business import pdf
    assert pdf.payslip(db, s["Max"]["id"] if db.one("SELECT 1 FROM biz_payslips WHERE id=?", (s["Max"]["id"],)) else
                       hr.slips(db, rid)[0]["id"]).startswith(b"%PDF")
    hr.save_rule(db, "Too much", "deduction", "percent", 100000)
    new = next(x["id"] for x in hr.runs(db) if x["status"] == "draft")
    hr.recompute(db, new)
    with pytest.raises(ValueError, match="more than the pay"):
        hr.issue_run(db, new)


def test_a_write_off_or_a_match_can_be_taken_back(shop):
    db = shop
    inv = make(db, "invoice", db.ann, (db.work, 2, None))
    total = docs.doc(db, inv)["balance"]
    docs.write_off(db, inv, 1000)
    p = docs.pay(db, "customer", db.bank, 5000, contact_id=db.ann, docs={inv: 5000})
    assert docs.doc(db, inv)["balance"] == total - 6000 and len(docs.settlements(db, inv)) == 2
    for s in list(docs.settlements(db, inv)):
        docs.unsettle(db, s["id"])
        with pytest.raises(ValueError):
            docs.unsettle(db, s["id"])
    assert docs.doc(db, inv)["balance"] == total and not docs.settlements(db, inv)
    assert docs.payment_left(db, p) == 5000 and balance(db, core.BAD_DEBTS) == 0
    docs.use_advance(db, p, inv, 5000)
    docs.reverse_payment(db, p)
    assert docs.doc(db, inv)["balance"] == total and not docs.settlements(db, inv)
    assert docs.payment_left(db, p) + docs.payment_left(db, db.scalar("SELECT max(id) FROM biz_payments")) == 0
    sheet_ok(db)
    assert not ledger.problems(db)


def test_reminders_for_invoices_and_bills(shop):
    from datetime import datetime
    from lifer import reminders
    db = shop
    make(db, "invoice", db.ann, (db.work, 1, None), due=T + timedelta(days=1))
    make(db, "bill", db.sup, (db.lamp, 1, 10_00_00), due=T + timedelta(days=3))
    paid = make(db, "invoice", db.ann, (db.work, 1, None), due=T + timedelta(days=1))
    docs.pay(db, "customer", db.bank, docs.doc(db, paid)["balance"], contact_id=db.ann, docs={paid: docs.doc(db, paid)["balance"]})
    since = datetime.combine(T, datetime.min.time())
    got = [(r.key, r.body.count("(")) for r in reminders.upcoming(db, since)]
    assert got == [(f"bi:{T + timedelta(days=2)}", 1), (f"bb:{T + timedelta(days=2)}", 1)]
    db.set_setting("notif_bills", "0")
    assert len(reminders.upcoming(db, since)) == 1
    db.set_setting("notif_enabled", "0")
    assert not reminders.upcoming(db, since)


def test_the_sample_business_has_clean_books(tmp_path):
    from lifer.accounts import AccountBook
    from lifer.demo import seed_accounts
    book = AccountBook(tmp_path)
    seed_accounts(book)
    seed_accounts(book)                                                          # a second start adds nothing
    assert [a.kind for a in book.accounts] == ["personal", "business"]
    db = book.open(book.accounts[1].id)
    sheet_ok(db)
    assert not ledger.problems(db)
    assert all(i["on_hand"] >= 0 for i in core.items(db) if i["stocked"])
    assert {r.kind for r in docs.listing(db, *docs.KIND_NAMES)} >= {"quote", "invoice", "credit", "order", "bill"}
    db.close()


# ---------------------------------------------------------------- tasks, points, rewards
@pytest.fixture
def lina(db):
    return hr.save_employee(db, {"name": "Lina", "salary": 200000, "leave_days": 40, "start_date": "2020-01-01"})


def job(db, who, points=20, **kw):
    return work.save_task(db, {"title": "Pack the order", "employee_id": who, "points": points, **kw})


def test_tasks_earn_points_and_late_ones_half(db, lina):
    ago = lambda n: str(T - timedelta(days=n))  # noqa: E731
    a, b = job(db, lina, due_date=str(T)), job(db, lina, 15, due_date=ago(2))
    c = job(db, None, 50)
    assert [t["id"] for t in work.late(db)] == [b] and [t["id"] for t in work.tasks(db)] == [b, a, c]
    assert [t["id"] for t in work.tasks(db, employee_id=0)] == [c]
    assert (work.finish(db, a), work.finish(db, b), work.finish(db, c)) == (20, 8, 0)
    assert work.finish(db, a) == 20 and work.balance(db, lina) == 28                 # finishing twice pays once
    work.save_task(db, {"done_at": ago(2)}, b)                                      # it was done in time, recorded later
    assert work.balance(db, lina) == 35
    for bad in ({"done_at": str(T + timedelta(days=1))}, {"title": " "}, {"points": -1}):
        with pytest.raises(ValueError):
            work.save_task(db, bad, b)
    with pytest.raises(ValueError):
        work.delete_task(db, a)
    work.reopen(db, a)
    work.delete_task(db, a)
    assert work.balance(db, lina) == 15 and work.task(db, a) is None
    work.add_points(db, lina, -5, "Late again")
    row = work.board(db, hr.employees(db))[0]
    assert row["balance"] == 10 and [h["points"] for h in work.history(db, lina)].count(-5) == 1


def test_points_buy_leave(db, lina):
    r = work.save_reward(db, "A day of leave", "leave", 100, 2)
    work.add_points(db, lina, 150)
    e = hr.employee(db, lina)
    c = work.give(db, lina, r)
    assert work.balance(db, lina) == 50 and hr.leave_left(db, e, T.year) == 42 and hr.leave_left(db, e, T.year + 1) == 40
    with pytest.raises(ValueError):
        work.give(db, lina, r)                                                       # 50 points are not enough
    work.save_reward(db, "A day of leave", "leave", 10, 8, r)                        # later changes don't touch it
    assert work.balance(db, lina) == 50 and hr.leave_left(db, e, T.year) == 42
    work.cancel(db, c)
    assert work.balance(db, lina) == 150 and hr.leave_left(db, e, T.year) == 40
    with pytest.raises(ValueError):
        work.cancel(db, c)
    work.set_reward_active(db, r, False)
    with pytest.raises(ValueError):
        work.give(db, lina, r)
    for bad in (("", "leave", 1, 1), ("x", "leave", 0, 1), ("x", "bonus", 5, 0), ("x", "nope", 5, 1)):
        with pytest.raises(ValueError):
            work.save_reward(db, *bad)


def test_bonuses_are_paid_once_by_the_payroll(db, lina):
    r = work.save_reward(db, "Bonus", "bonus", 10, 5000)
    work.add_points(db, lina, 100)
    month = "2026-06"
    c = work.give(db, lina, r, date(2026, 6, 10))
    work.give(db, lina, r, date(2026, 7, 1))                                         # for the next month
    bonus = lambda rid: hr.slips(db, rid)[0]["bonus"]  # noqa: E731
    rid = hr.start_run(db, month)
    assert bonus(rid) == 5000
    with pytest.raises(ValueError):
        work.cancel(db, c)
    work.give(db, lina, r, date(2026, 6, 20))
    hr.recompute(db, rid)
    hr.recompute(db, rid)
    assert bonus(rid) == 10000                                                       # the new one was added, once
    hr.recompute(db, rid, {lina: 12000})
    hr.recompute(db, rid)
    assert bonus(rid) == 12000
    with pytest.raises(ValueError, match="can't be less than the rewards"):         # the two rewards stay paid
        hr.recompute(db, rid, {lina: 9000})
    hr.delete_run(db, rid)
    rid = hr.start_run(db, month)
    assert bonus(rid) == 10000
    hr.issue_run(db, rid)
    hr.reverse_run(db, rid)
    again = hr.start_run(db, month)
    assert bonus(again) == 10000
    hr.issue_run(db, again)
    assert bonus(hr.start_run(db, "2026-07")) == 5000
    sheet_ok(db)


def test_removing_an_employee_frees_the_tasks(db, lina):
    t = job(db, lina)
    work.add_points(db, lina, 100)
    work.give(db, lina, work.save_reward(db, "Lunch", "other", 50))
    hr.remove_employee(db, lina)
    assert work.task(db, t)["employee_id"] is None and not work.claims(db) and not db.q("SELECT * FROM biz_points")


def test_reminder_for_tasks_due(db, lina):
    from datetime import datetime
    from lifer import reminders
    job(db, lina, due_date=str(T + timedelta(days=1)))
    work.finish(db, job(db, lina, due_date=str(T + timedelta(days=1))))
    got = reminders.upcoming(db, datetime.combine(T, datetime.min.time()))
    assert [(r.key, r.body) for r in got] == [(f"bt:{T + timedelta(days=1)}", "Pack the order (Lina)")]
    db.set_setting("notif_tasks", "0")
    assert not reminders.upcoming(db, datetime.combine(T, datetime.min.time()))
