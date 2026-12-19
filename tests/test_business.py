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
    assert EUR.fmt(-123456789) == "−1\u202f234\u202f567.89\u00a0EUR" and Currency("JPY", 0).fmt(1500, False) == "1\u202f500"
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
