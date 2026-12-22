"""A sample business for `--demo`: a small lamp workshop with five months of history."""
from __future__ import annotations

import random
from datetime import date, timedelta

from ..db import Database, d2s
from . import core, docs, hr, ledger, work


def seed(db: Database) -> None:
    if core.get(db, "biz_ready") == "1":
        return
    rnd = random.Random(11)
    T = date.today()
    start = (T.replace(day=1) - timedelta(days=125)).replace(day=1)

    def ago(n: int) -> date:
        return T - timedelta(days=n)
    core.set_currency(db, "EUR")
    for k, v in (("biz_name", "Lumen Workshop"), ("biz_address", "12 Example Street\n1000 Sampletown"),
                 ("biz_email", "hello@example.com"), ("biz_phone", "+00 000 000 000"), ("biz_tax_no", "000000000"),
                 ("biz_footer", "Thank you for your order."), ("biz_ready", "1")):
        core.put(db, k, v)
    vat = core.save_tax(db, "VAT 20%", 20_000)
    till, bank = core.save_cash_account(db, "Till", "cash"), core.save_cash_account(db, "Business bank", "bank")

    def person(name, **kw):
        return core.save_contact(db, {"name": name, "email": f"{name.split()[0].lower()}@example.com", **kw})
    cafe, hotel, studio = person("Corner Café"), person("Harbour Hotel", terms_days=45), person("Studio North")
    ann = person("Ann Example", company=False, terms_days=0)
    parts, wood = (person(n, customer=False, supplier=True) for n in ("Parts & Co", "Timber Supplies"))

    def item(name, price, cost=0, **kw):
        return core.save_item(db, {"name": name, "price": price * 100, "cost": cost * 100, "tax_ids": [vat], "buy_tax_ids": [vat],
                                   **kw})
    desk = item("Desk lamp", 8900, 3800, sku="L-100", unit="pc", stocked=True, reorder_qty=8000)
    floor = item("Floor lamp", 18900, 8200, sku="L-200", unit="pc", stocked=True, reorder_qty=4000)
    shade = item("Linen shade", 2900, 1100, sku="S-010", unit="pc", stocked=True, reorder_qty=10000)
    repair = item("Repair", 4500, type=core.SERVICE, unit="h")

    ledger.owner_money(db, bank, 1_500_000, True, start, "Starting capital")
    ledger.transfer(db, bank, till, 20_000, start, "Change for the till")

    def make(kind, contact, day, *rows, issue=True, due=None, note=""):
        lines = []
        for iid, qty in rows:
            ln = docs.line_from_item(db, iid, kind)
            ln["qty"] = qty * 1000
            lines.append(ln)
        did = docs.save_draft(db, kind, lines, contact_id=contact, day=day, note=note, due=due or (
            docs.due_for(db, contact, day) if kind in (docs.INVOICE, docs.BILL) else None))
        if issue:
            docs.issue(db, did)
        return did

    def settle(did, day, side="customer", cash=bank, part=1.0):
        if day <= T:
            b = docs.doc(db, did)
            docs.pay(db, side, cash, int(b["balance"] * part), contact_id=b["contact_id"], day=day,
                     docs={did: int(b["balance"] * part)}, method="Transfer" if cash == bank else "Cash")

    def left(iid) -> int:
        return (core.item(db, iid)["on_hand"] or 0) // 1000
    # staff first, so that each month's payroll finds them
    lina = hr.save_employee(db, {"name": "Lina Sample", "job": "Maker", "salary": 175_000, "leave_days": 50, "start_date": d2s(start)})
    sam = hr.save_employee(db, {"name": "Sam Specimen", "job": "Sales, part time", "salary": 80_000, "leave_days": 30,
                                "start_date": d2s(start)})
    hr.save_rule(db, "Social security", "deduction", "percent", 9_000)
    hr.save_rule(db, "Income tax", "deduction", "percent", 8_000)
    hr.save_rule(db, "Employer social security", "employer", "percent", 17_000)

    day, n = start, 0
    while day <= T:
        first = day.day == 1
        if first:
            # fill the shelves up again
            bill = make(docs.BILL, parts, day, *((i, level - left(i)) for i, level in ((desk, 42), (floor, 24), (shade, 18))
                                                 if left(i) < level))
            settle(bill, day + timedelta(days=24), "supplier")
            ledger.add_expense(db, bank, "6000", 72_000, day=day, description="Workshop rent", tax_id=vat)
        if day.day == 12:
            ledger.add_expense(db, bank, "6010", rnd.randrange(8_000, 14_000), day=day, description="Electricity", tax_id=vat)
        if day.day == 20:
            ledger.add_expense(db, till, "6020", rnd.randrange(2_000, 6_000), day=day, description="Screws, wire, packaging")
        if day.weekday() < 5 and rnd.random() < 0.8:
            who = rnd.choice((cafe, hotel, hotel, studio, studio, ann))
            rows = [(desk, rnd.randint(1, 4)), (floor, rnd.randint(1, 2))] if who in (hotel, studio) else [(desk, 1), (shade, 1)]
            if rnd.random() < 0.3:
                rows.append((repair, rnd.randint(1, 3)))
            rows = [(i, q) for i, q in rows if i == repair or left(i) >= q] or [(repair, 2)]
            inv = make(docs.INVOICE, who, day, *rows)
            n += 1
            if who == ann:
                settle(inv, day, cash=till)
            elif n % 7:
                settle(inv, day + timedelta(days=rnd.randint(8, 38)), part=0.5 if n % 11 == 0 else 1.0)
        next_day = day + timedelta(days=1)
        if next_day.day == 1 and next_day <= T:
            run = hr.start_run(db, f"{day:%Y-%m}")
            hr.issue_run(db, run)
            hr.pay_run(db, run, "salaries", bank, hr.due(db, run)[0], day)
            if next_day + timedelta(days=14) <= T:
                hr.pay_run(db, run, "contributions", bank, hr.due(db, run)[1], next_day + timedelta(days=14))
        day = next_day
    # a bit of everything that is still open
    docs.set_status(db, make(docs.QUOTE, studio, ago(12), (floor, 6), due=T + timedelta(days=18)), docs.ACCEPTED)
    make(docs.QUOTE, cafe, ago(3), (desk, 8), (shade, 8), due=T + timedelta(days=27), note="Delivery within 10 days.")
    make(docs.ORDER, wood, ago(2), (shade, 40))
    make(docs.INVOICE, hotel, T, (floor, 2), issue=False)
    docs.pay(db, "customer", bank, 30_000, contact_id=studio, day=ago(1), method="Transfer", note="Deposit for the order")
    old = next((r for r in docs.listing(db, docs.INVOICE, contact_id=cafe) if r.number), None)
    if old:
        credit = docs.convert(db, old.id)
        rows = [docs.line_dict(r) for r in docs.lines(db, credit)][:1]
        docs.save_draft(db, docs.CREDIT, [{**rows[0], "qty": 1000}], doc_id=credit, contact_id=cafe, day=T, note="One lamp returned")
        docs.issue(db, credit)
    docs.adjust_stock(db, desk, -1000, "loss", ago(6), "Broken in transport")
    docs.count_stock(db, shade, max(0, left(shade) - 1) * 1000, ago(1), "Monthly count")
    hr.save_leave(db, lina, "paid", ago(30), ago(26))
    hr.save_leave(db, sam, "paid", T + timedelta(days=14), T + timedelta(days=18), status="requested", note="Family visit")
    # tasks, points and rewards
    for name, kind, cost, value in (("Half a day of leave", "leave", 50, 1), ("A day of leave", "leave", 100, 2),
                                    ("Bonus of 50", "bonus", 120, 5_000), ("Lunch for two", "other", 60, 0)):
        work.save_reward(db, name, kind, cost, value)
    for n, (title, who, pts, took) in enumerate((
            ("Assemble ten desk lamps", lina, 40, -1), ("Call the customers with late invoices", sam, 20, 0), ("Clean the workshop", lina, 15, 2),
            ("Update the price list", sam, 25, 0), ("Pack the hotel order", lina, 30, 0), ("Photograph the new shade", sam, 20, 1))):
        due = ago(40 - 7 * n)
        work.save_task(db, {"title": title, "employee_id": who, "points": pts, "due_date": d2s(due), "status": "done",
                            "done_at": d2s(due + timedelta(days=took))})
    work.add_points(db, lina, 15, "Helped a new customer", ago(9))
    work.give(db, lina, 1, ago(4))
    for title, who, pts, due, prio, status in (
            ("Order packing material", sam, 15, ago(1), 1, "todo"), ("Finish the floor lamp for the showroom", lina, 40, T, 0, "doing"),
            ("Count the stock of shades", sam, 20, T + timedelta(days=3), 2, "todo"), ("Sharpen the cutting tools", None, 10, None, 3, "todo")):
        work.save_task(db, {"title": title, "employee_id": who, "points": pts, "due_date": d2s(due) if due else None,
                            "priority": prio, "status": status})
