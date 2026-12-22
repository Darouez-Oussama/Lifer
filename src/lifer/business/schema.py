"""Tables, locks and views of a business account.

Rules that keep the books right, offline and with several synced devices:

- Whole numbers only. Money is in the currency's smallest unit; quantities, unit prices and tax rates have their
  own scale (see money.py).
- Nothing that changes is stored as a running total. Stock, unpaid balances and the journal are views over issued
  documents, payments and adjustments.
- The views read only values frozen when a record was made (accounts, taxes, costs), so a later change of a setting
  never rewrites history.
- Issued documents, payments and the like never change (triggers). A mistake is corrected by a new, dated record.
- No UNIQUE on document numbers: sync writes with INSERT OR REPLACE, which would silently delete the other document.
"""
from __future__ import annotations

SCHEMA = """
-- Ledger accounts. The code is the key, so every device seeds the same rows.
CREATE TABLE IF NOT EXISTS biz_accounts (
    code    TEXT PRIMARY KEY,
    name    TEXT NOT NULL,
    type    TEXT NOT NULL,                 -- see ACCOUNT_TYPES
    system  INTEGER NOT NULL DEFAULT 0,    -- 1 = used by the app itself, cannot be switched off
    active  INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS biz_contacts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    company      INTEGER NOT NULL DEFAULT 1,
    customer     INTEGER NOT NULL DEFAULT 1,
    supplier     INTEGER NOT NULL DEFAULT 0,
    email        TEXT NOT NULL DEFAULT '',
    phone        TEXT NOT NULL DEFAULT '',
    address      TEXT NOT NULL DEFAULT '',
    tax_no       TEXT NOT NULL DEFAULT '',
    terms_days   INTEGER,                  -- NULL = the business default
    note         TEXT NOT NULL DEFAULT '',
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS biz_taxes (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL DEFAULT 'percent',   -- percent | fixed (per unit)
    rate      INTEGER NOT NULL,                  -- percent x 1000, or money per unit
    included  INTEGER NOT NULL DEFAULT 0,        -- 1 = prices already contain it
    compound  INTEGER NOT NULL DEFAULT 0,        -- 1 = also charged on the taxes before it
    active    INTEGER NOT NULL DEFAULT 1,
    position  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS biz_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    type         TEXT NOT NULL DEFAULT 'product',  -- product | service
    name         TEXT NOT NULL,
    sku          TEXT NOT NULL DEFAULT '',
    unit         TEXT NOT NULL DEFAULT '',
    description  TEXT NOT NULL DEFAULT '',
    price        INTEGER NOT NULL DEFAULT 0,       -- selling price (price scale)
    cost         INTEGER NOT NULL DEFAULT 0,       -- usual buying price (price scale)
    tax_ids      TEXT NOT NULL DEFAULT '[]',       -- JSON list, for sales
    buy_tax_ids  TEXT NOT NULL DEFAULT '[]',
    stocked      INTEGER NOT NULL DEFAULT 0,       -- 1 = quantities are tracked
    reorder_qty  INTEGER NOT NULL DEFAULT 0,       -- alert at or below (quantity scale), 0 = no alert
    income_account   TEXT NOT NULL DEFAULT '4000',
    expense_account  TEXT NOT NULL DEFAULT '6900',
    active       INTEGER NOT NULL DEFAULT 1,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Every sales and purchase document.
CREATE TABLE IF NOT EXISTS biz_docs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,                 -- quote | invoice | credit | order | bill | refund
    status      TEXT NOT NULL DEFAULT 'draft', -- draft | issued | accepted | declined | cancelled
    number      TEXT NOT NULL DEFAULT '',      -- given when issued
    series      TEXT NOT NULL DEFAULT '',
    year        INTEGER,
    seq         INTEGER,
    date        TEXT NOT NULL,
    due_date    TEXT,
    contact_id  INTEGER,
    contact     TEXT NOT NULL DEFAULT '{}',    -- JSON copy of the contact when issued
    ref         TEXT NOT NULL DEFAULT '',      -- the other party's reference
    note        TEXT NOT NULL DEFAULT '',
    source_id   INTEGER,                       -- quote -> invoice, order -> bill, invoice -> credit
    net         INTEGER NOT NULL DEFAULT 0,
    tax         INTEGER NOT NULL DEFAULT 0,
    total       INTEGER NOT NULL DEFAULT 0,
    line_count  INTEGER NOT NULL DEFAULT 0,    -- lets a half-received document be noticed
    issued_at   TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_biz_docs_kind ON biz_docs(kind, date);
CREATE INDEX IF NOT EXISTS ix_biz_docs_contact ON biz_docs(contact_id);
CREATE TABLE IF NOT EXISTS biz_doc_lines (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id          INTEGER NOT NULL,
    position        INTEGER NOT NULL DEFAULT 0,
    item_id         INTEGER,
    description     TEXT NOT NULL DEFAULT '',
    qty             INTEGER NOT NULL DEFAULT 1000,
    unit            TEXT NOT NULL DEFAULT '',
    price           INTEGER NOT NULL DEFAULT 0,
    discount        INTEGER NOT NULL DEFAULT 0,   -- percent x 1000
    tax_ids         TEXT NOT NULL DEFAULT '[]',
    account         TEXT NOT NULL DEFAULT '',     -- frozen when issued
    stocked         INTEGER NOT NULL DEFAULT 0,   -- frozen when issued
    net             INTEGER NOT NULL DEFAULT 0,
    tax             INTEGER NOT NULL DEFAULT 0,
    cost_total      INTEGER NOT NULL DEFAULT 0,   -- stock value moved, frozen when issued
    source_line_id  INTEGER,
    restock         INTEGER NOT NULL DEFAULT 1    -- credit note / supplier refund: 0 = only the price changes, no goods move
);
CREATE INDEX IF NOT EXISTS ix_biz_lines_doc ON biz_doc_lines(doc_id);
CREATE INDEX IF NOT EXISTS ix_biz_lines_item ON biz_doc_lines(item_id);
CREATE INDEX IF NOT EXISTS ix_biz_lines_source ON biz_doc_lines(source_line_id);
CREATE TABLE IF NOT EXISTS biz_doc_taxes (
    doc_id  INTEGER NOT NULL,
    tax_id  INTEGER NOT NULL,
    name    TEXT NOT NULL,
    kind    TEXT NOT NULL,
    rate    INTEGER NOT NULL,
    base    INTEGER NOT NULL,
    amount  INTEGER NOT NULL,
    PRIMARY KEY (doc_id, tax_id)
);

CREATE TABLE IF NOT EXISTS biz_cash_accounts (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    name    TEXT NOT NULL,
    kind    TEXT NOT NULL DEFAULT 'cash',      -- cash | bank
    active  INTEGER NOT NULL DEFAULT 1
);

-- Money from customers and to suppliers. A negative amount goes the other way (a refund, or a reversal).
CREATE TABLE IF NOT EXISTS biz_payments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    side         TEXT NOT NULL,                -- customer | supplier
    contact_id   INTEGER,
    cash_id      INTEGER NOT NULL,
    date         TEXT NOT NULL,
    amount       INTEGER NOT NULL,
    method       TEXT NOT NULL DEFAULT '',
    ref          TEXT NOT NULL DEFAULT '',
    note         TEXT NOT NULL DEFAULT '',
    reverses_id  INTEGER,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
-- What settles what: a payment, a credit note (credit_id) or a write-off (account) against a document.
CREATE TABLE IF NOT EXISTS biz_allocations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    doc_id      INTEGER,                       -- invoice or bill being settled
    payment_id  INTEGER,
    credit_id   INTEGER,                       -- credit note or supplier refund being used up
    account     TEXT,                          -- write-off: the ledger account that takes the loss or gain
    amount      INTEGER NOT NULL,
    reverses_id INTEGER,
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_biz_alloc_doc ON biz_allocations(doc_id);
CREATE INDEX IF NOT EXISTS ix_biz_alloc_credit ON biz_allocations(credit_id);
CREATE INDEX IF NOT EXISTS ix_biz_alloc_payment ON biz_allocations(payment_id);

-- Money spent at once, without a supplier bill. Also pays salaries and contributions (run_id).
CREATE TABLE IF NOT EXISTS biz_expenses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT NOT NULL,
    contact_id   INTEGER,
    cash_id      INTEGER NOT NULL,
    account      TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    amount       INTEGER NOT NULL,             -- paid, tax included
    net          INTEGER NOT NULL,
    tax          INTEGER NOT NULL DEFAULT 0,
    tax_id       INTEGER,
    tax_name     TEXT NOT NULL DEFAULT '',
    run_id       INTEGER,
    reverses_id  INTEGER,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS biz_transfers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT NOT NULL,
    from_id      INTEGER NOT NULL,
    to_id        INTEGER NOT NULL,
    amount       INTEGER NOT NULL,
    note         TEXT NOT NULL DEFAULT '',
    reverses_id  INTEGER,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS biz_stock_adjustments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    date        TEXT NOT NULL,
    item_id     INTEGER NOT NULL,
    qty         INTEGER NOT NULL,              -- signed
    cost_total  INTEGER NOT NULL,              -- signed value moved
    reason      TEXT NOT NULL DEFAULT 'count', -- opening | count | loss | own_use | other
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_biz_adj_item ON biz_stock_adjustments(item_id);

-- Entries written by hand: opening balances, owner's money in and out, corrections.
CREATE TABLE IF NOT EXISTS biz_entries (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT NOT NULL,
    kind         TEXT NOT NULL DEFAULT 'manual',
    memo         TEXT NOT NULL DEFAULT '',
    line_count   INTEGER NOT NULL DEFAULT 0,
    reverses_id  INTEGER,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS biz_entry_lines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id    INTEGER NOT NULL,
    account     TEXT NOT NULL,
    amount      INTEGER NOT NULL,              -- debit > 0, credit < 0
    contact_id  INTEGER,
    cash_id     INTEGER
);
CREATE INDEX IF NOT EXISTS ix_biz_entry_lines ON biz_entry_lines(entry_id);

-- The last row made decides: records dated up to lock_date are closed. Reopening adds a row with an earlier date.
CREATE TABLE IF NOT EXISTS biz_closings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lock_date   TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%d %H:%M:%f','now','localtime'))
);
-- Cash movements found on the bank statement.
CREATE TABLE IF NOT EXISTS biz_cleared (
    source     TEXT NOT NULL,
    source_id  INTEGER NOT NULL,
    cash_id    INTEGER NOT NULL,
    PRIMARY KEY (source, source_id, cash_id)
);
-- The number series of each synced device.
CREATE TABLE IF NOT EXISTS biz_devices (
    device  TEXT PRIMARY KEY,
    series  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS biz_employees (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    name         TEXT NOT NULL,
    job          TEXT NOT NULL DEFAULT '',
    email        TEXT NOT NULL DEFAULT '',
    phone        TEXT NOT NULL DEFAULT '',
    id_no        TEXT NOT NULL DEFAULT '',
    bank         TEXT NOT NULL DEFAULT '',
    start_date   TEXT NOT NULL,
    end_date     TEXT,
    salary       INTEGER NOT NULL DEFAULT 0,   -- gross per month
    leave_days   INTEGER NOT NULL DEFAULT 0,   -- paid leave per year, in half days
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS biz_leaves (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id  INTEGER NOT NULL,
    type         TEXT NOT NULL DEFAULT 'paid',    -- paid | sick | unpaid
    start_date   TEXT NOT NULL,
    end_date     TEXT NOT NULL,
    half_days    INTEGER NOT NULL,                -- working time taken, in half days
    status       TEXT NOT NULL DEFAULT 'approved',-- requested | approved | refused
    note         TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
-- What is taken from the salary (deduction) or paid on top by the business (employer).
CREATE TABLE IF NOT EXISTS biz_pay_rules (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    side      TEXT NOT NULL DEFAULT 'deduction',  -- deduction | employer
    kind      TEXT NOT NULL DEFAULT 'percent',    -- percent | fixed
    rate      INTEGER NOT NULL,
    active    INTEGER NOT NULL DEFAULT 1,
    position  INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS biz_payroll_runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    month        TEXT NOT NULL,                   -- YYYY-MM
    date         TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'draft',   -- draft | issued
    gross        INTEGER NOT NULL DEFAULT 0,
    deductions   INTEGER NOT NULL DEFAULT 0,
    employer     INTEGER NOT NULL DEFAULT 0,
    net          INTEGER NOT NULL DEFAULT 0,
    line_count   INTEGER NOT NULL DEFAULT 0,
    reverses_id  INTEGER,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS biz_payslips (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL,
    employee_id  INTEGER NOT NULL,
    employee     TEXT NOT NULL DEFAULT '{}',      -- JSON copy: name, job, id number
    salary       INTEGER NOT NULL,
    bonus        INTEGER NOT NULL DEFAULT 0,
    absence      INTEGER NOT NULL DEFAULT 0,      -- taken off for unpaid leave
    gross        INTEGER NOT NULL,
    deductions   INTEGER NOT NULL,
    employer     INTEGER NOT NULL,
    net          INTEGER NOT NULL,
    lines        TEXT NOT NULL DEFAULT '[]'       -- JSON copy of the rules applied
);
CREATE INDEX IF NOT EXISTS ix_biz_payslips_run ON biz_payslips(run_id);
-- Work given to employees, the points it earns and the rewards they buy (business/work.py).
CREATE TABLE IF NOT EXISTS biz_tasks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    description  TEXT NOT NULL DEFAULT '',
    employee_id  INTEGER,
    due_date     TEXT,
    priority     INTEGER NOT NULL DEFAULT 2,      -- 0 urgent .. 3 low
    status       TEXT NOT NULL DEFAULT 'todo',    -- todo | doing | done
    points       INTEGER NOT NULL DEFAULT 0,
    earned       INTEGER NOT NULL DEFAULT 0,      -- what it gave when it was done
    done_at      TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_biz_tasks_employee ON biz_tasks(employee_id);
CREATE TABLE IF NOT EXISTS biz_points (           -- given or taken away by hand
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id  INTEGER NOT NULL,
    date         TEXT NOT NULL,
    points       INTEGER NOT NULL,
    reason       TEXT NOT NULL DEFAULT '',
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE TABLE IF NOT EXISTS biz_rewards (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL,                      -- leave | bonus | other
    cost      INTEGER NOT NULL,                   -- points
    value     INTEGER NOT NULL DEFAULT 0,         -- half days of leave, or money
    active    INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS biz_reward_claims (    -- rewards given; name, kind, value and cost are copies
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id  INTEGER NOT NULL,
    reward_id    INTEGER NOT NULL,
    date         TEXT NOT NULL,
    name         TEXT NOT NULL,
    kind         TEXT NOT NULL,
    value        INTEGER NOT NULL DEFAULT 0,
    cost         INTEGER NOT NULL,
    run_id       INTEGER,                         -- the payroll that pays a bonus
    status       TEXT NOT NULL DEFAULT 'given',   -- given | cancelled
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

TABLES = ["biz_accounts", "biz_contacts", "biz_taxes", "biz_items", "biz_docs", "biz_doc_lines", "biz_doc_taxes",
          "biz_cash_accounts", "biz_payments", "biz_allocations", "biz_expenses", "biz_transfers",
          "biz_stock_adjustments", "biz_entries", "biz_entry_lines", "biz_closings", "biz_cleared", "biz_devices",
          "biz_employees", "biz_leaves", "biz_pay_rules", "biz_payroll_runs", "biz_payslips",
          "biz_tasks", "biz_points", "biz_rewards", "biz_reward_claims"]
# Columns added after a table was first made: (table, column, declaration). Never rename or drop one.
ADDED_COLUMNS = [("biz_doc_lines", "restock", "INTEGER NOT NULL DEFAULT 1")]
# Tables that hold the owner's own work (the others start with default rows).
CONTENT_TABLES = ("biz_contacts", "biz_items", "biz_docs", "biz_payments", "biz_expenses", "biz_entries",
                  "biz_employees", "biz_tasks")

# ---------------------------------------------------------------- locks
_LOCKED_TO = "(SELECT coalesce((SELECT lock_date FROM biz_closings ORDER BY created_at DESC, id DESC LIMIT 1), ''))"
CLOSED = "This period is closed"
ISSUED = "Issued records cannot be changed"


def _abort(msg: str) -> str:
    return f"BEGIN SELECT RAISE(ABORT, '{msg}'); END"


def lock_triggers(not_syncing: str) -> dict[str, str]:
    """The immutability rules. `not_syncing`: the condition that steps aside while sync writes accepted data."""
    out = {
        # a draft can change; what left the draft state can only move between states that are not in the books
        "biz_lock_doc_update": "BEFORE UPDATE ON biz_docs WHEN OLD.status = 'issued' AND OLD.kind IN "
                               f"('invoice','credit','bill','refund') AND {not_syncing} {_abort(ISSUED)}",
        "biz_lock_doc_delete": f"BEFORE DELETE ON biz_docs WHEN OLD.status <> 'draft' AND {not_syncing} {_abort(ISSUED)}",
        "biz_lock_doc_issue": "BEFORE UPDATE ON biz_docs WHEN NEW.status = 'issued' AND NEW.kind IN "
                              f"('invoice','credit','bill','refund') AND NEW.date <= {_LOCKED_TO} AND {not_syncing} "
                              f"{_abort(CLOSED)}",
        "biz_lock_doc_insert": f"BEFORE INSERT ON biz_docs WHEN NEW.status <> 'draft' AND {not_syncing} {_abort(ISSUED)}",
        "biz_lock_run_update": f"BEFORE UPDATE ON biz_payroll_runs WHEN OLD.status = 'issued' AND {not_syncing} "
                               f"{_abort(ISSUED)}",
        "biz_lock_run_delete": f"BEFORE DELETE ON biz_payroll_runs WHEN OLD.status = 'issued' AND {not_syncing} "
                               f"{_abort(ISSUED)}",
        "biz_lock_run_issue": f"BEFORE UPDATE ON biz_payroll_runs WHEN NEW.status = 'issued' AND NEW.date <= {_LOCKED_TO} "
                              f"AND {not_syncing} {_abort(CLOSED)}",
        "biz_lock_run_insert": f"BEFORE INSERT ON biz_payroll_runs WHEN NEW.status <> 'draft' AND {not_syncing} "
                               f"{_abort(ISSUED)}",
    }
    for table, parent, key in (("biz_doc_lines", "biz_docs", "doc_id"), ("biz_doc_taxes", "biz_docs", "doc_id"),
                               ("biz_payslips", "biz_payroll_runs", "run_id")):
        for ev, refs in (("insert", ("NEW",)), ("update", ("OLD", "NEW")), ("delete", ("OLD",))):
            # an update checks both sides: a row may neither leave nor join an issued document
            locked = " OR ".join(f"(SELECT status FROM {parent} WHERE id = {ref}.{key}) <> 'draft'" for ref in refs)
            out[f"biz_lock_{table[4:]}_{ev}"] = (
                f"BEFORE {ev.upper()} ON {table} WHEN ({locked}) AND {not_syncing} {_abort(ISSUED)}")
    for table in ("biz_payments", "biz_allocations", "biz_expenses", "biz_transfers", "biz_stock_adjustments",
                  "biz_entries", "biz_entry_lines", "biz_closings"):
        for ev in ("update", "delete"):
            out[f"biz_lock_{table[4:]}_{ev}"] = f"BEFORE {ev.upper()} ON {table} WHEN {not_syncing} {_abort(ISSUED)}"
        if table not in ("biz_entry_lines", "biz_closings"):
            out[f"biz_lock_{table[4:]}_insert"] = (
                f"BEFORE INSERT ON {table} WHEN NEW.date <= {_LOCKED_TO} AND {not_syncing} {_abort(CLOSED)}")
    return out


# ---------------------------------------------------------------- views
VIEWS = {
    # every movement of stock: signed quantity and value
    "biz_stock_moves": """
        SELECT d.kind AS source, d.id AS source_id, d.date AS date, l.item_id AS item_id,
               CASE WHEN d.kind IN ('bill','credit') THEN l.qty ELSE -l.qty END AS qty,
               CASE WHEN d.kind IN ('bill','credit') THEN l.cost_total ELSE -l.cost_total END AS value,
               d.number AS ref, d.issued_at AS at
          FROM biz_doc_lines l JOIN biz_docs d ON d.id = l.doc_id
         WHERE d.status = 'issued' AND d.kind IN ('invoice','credit','bill','refund') AND l.stocked = 1
        UNION ALL
        SELECT 'adjustment', id, date, item_id, qty, cost_total, reason, created_at FROM biz_stock_adjustments""",
    "biz_stock": """
        SELECT i.id AS item_id, coalesce(sum(m.qty), 0) AS qty, coalesce(sum(m.value), 0) AS value
          FROM biz_items i LEFT JOIN biz_stock_moves m ON m.item_id = i.id
         WHERE i.stocked = 1 GROUP BY i.id""",
    # what is still to pay on an invoice or bill, or still to use on a credit note or supplier refund
    "biz_balances": """
        SELECT d.id AS doc_id, d.kind AS kind, d.contact_id AS contact_id, d.number AS number, d.date AS date,
               coalesce(d.due_date, d.date) AS due_date, d.total AS total,
               d.total - CASE WHEN d.kind IN ('invoice','bill')
                   THEN coalesce((SELECT sum(a.amount) FROM biz_allocations a WHERE a.doc_id = d.id), 0)
                   ELSE coalesce((SELECT sum(a.amount) FROM biz_allocations a WHERE a.credit_id = d.id), 0) END AS balance
          FROM biz_docs d WHERE d.status = 'issued' AND d.kind IN ('invoice','credit','bill','refund')""",
    # the books: one row per movement on a ledger account, debit > 0, credit < 0
    "biz_journal": """
        SELECT d.kind AS source, d.id AS source_id, d.date AS date,
               CASE WHEN d.kind IN ('invoice','credit') THEN '1100' ELSE '2000' END AS account,
               CASE WHEN d.kind IN ('invoice','refund') THEN d.total ELSE -d.total END AS amount,
               d.contact_id AS contact_id, NULL AS cash_id, d.number AS memo
          FROM biz_docs d WHERE d.status = 'issued' AND d.kind IN ('invoice','credit','bill','refund')
        UNION ALL  -- the lines: income, expense, or goods put into stock
        SELECT d.kind, d.id, d.date, l.account,
               CASE WHEN d.kind IN ('bill','credit') THEN 1 ELSE -1 END *
               CASE WHEN d.kind = 'refund' AND l.stocked = 1 THEN l.cost_total ELSE l.net END,
               d.contact_id, NULL, l.description
          FROM biz_doc_lines l JOIN biz_docs d ON d.id = l.doc_id
         WHERE d.status = 'issued' AND d.kind IN ('invoice','credit','bill','refund')
        UNION ALL  -- goods sent back to a supplier: what they give back minus what the goods were worth
        SELECT d.kind, d.id, d.date, '5100', l.cost_total - l.net, d.contact_id, NULL, l.description
          FROM biz_doc_lines l JOIN biz_docs d ON d.id = l.doc_id
         WHERE d.status = 'issued' AND d.kind = 'refund' AND l.stocked = 1 AND l.cost_total <> l.net
        UNION ALL
        SELECT d.kind, d.id, d.date, CASE WHEN d.kind IN ('invoice','credit') THEN '2100' ELSE '1300' END,
               CASE WHEN d.kind IN ('bill','credit') THEN t.amount ELSE -t.amount END, d.contact_id, NULL, t.name
          FROM biz_doc_taxes t JOIN biz_docs d ON d.id = t.doc_id
         WHERE d.status = 'issued' AND d.kind IN ('invoice','credit','bill','refund') AND t.amount <> 0
        UNION ALL  -- cost of the goods sold, and the stock they leave
        SELECT d.kind, d.id, d.date, k.account, k.s * CASE WHEN d.kind = 'invoice' THEN l.cost_total ELSE -l.cost_total END,
               d.contact_id, NULL, l.description
          FROM biz_doc_lines l JOIN biz_docs d ON d.id = l.doc_id
          JOIN (SELECT '5000' AS account, 1 AS s UNION ALL SELECT '1200', -1) k
         WHERE d.status = 'issued' AND d.kind IN ('invoice','credit') AND l.stocked = 1 AND l.cost_total <> 0
        UNION ALL
        SELECT 'payment', p.id, p.date, CASE c.kind WHEN 'bank' THEN '1010' ELSE '1000' END,
               CASE p.side WHEN 'customer' THEN p.amount ELSE -p.amount END, p.contact_id, p.cash_id, p.ref
          FROM biz_payments p LEFT JOIN biz_cash_accounts c ON c.id = p.cash_id
        UNION ALL
        SELECT 'payment', p.id, p.date, CASE p.side WHEN 'customer' THEN '1100' ELSE '2000' END,
               CASE p.side WHEN 'customer' THEN -p.amount ELSE p.amount END, p.contact_id, NULL, p.ref
          FROM biz_payments p
        UNION ALL  -- write-offs
        SELECT 'writeoff', a.id, a.date, CASE k.s WHEN 1 THEN a.account
                    WHEN -1 THEN CASE d.kind WHEN 'invoice' THEN '1100' ELSE '2000' END END,
               k.s * CASE d.kind WHEN 'invoice' THEN a.amount ELSE -a.amount END, d.contact_id, NULL, d.number
          FROM biz_allocations a JOIN biz_docs d ON d.id = a.doc_id JOIN (SELECT 1 AS s UNION ALL SELECT -1) k
         WHERE a.account IS NOT NULL
        UNION ALL
        SELECT 'expense', e.id, e.date, e.account, e.net, e.contact_id, NULL, e.description FROM biz_expenses e
        UNION ALL
        SELECT 'expense', e.id, e.date, '1300', e.tax, e.contact_id, NULL, e.tax_name FROM biz_expenses e WHERE e.tax <> 0
        UNION ALL
        SELECT 'expense', e.id, e.date, CASE c.kind WHEN 'bank' THEN '1010' ELSE '1000' END, -e.amount, e.contact_id,
               e.cash_id, e.description
          FROM biz_expenses e LEFT JOIN biz_cash_accounts c ON c.id = e.cash_id
        UNION ALL
        SELECT 'transfer', t.id, t.date, CASE c.kind WHEN 'bank' THEN '1010' ELSE '1000' END,
               k.s * t.amount, NULL, CASE k.s WHEN 1 THEN t.to_id ELSE t.from_id END, t.note
          FROM biz_transfers t JOIN (SELECT 1 AS s UNION ALL SELECT -1) k
          LEFT JOIN biz_cash_accounts c ON c.id = CASE k.s WHEN 1 THEN t.to_id ELSE t.from_id END
        UNION ALL
        SELECT 'adjustment', a.id, a.date,
               CASE k.s WHEN 1 THEN '1200' WHEN -1 THEN CASE a.reason WHEN 'opening' THEN '3200' WHEN 'own_use' THEN '3100'
                    ELSE '5100' END END,
               k.s * a.cost_total, NULL, NULL, a.note
          FROM biz_stock_adjustments a JOIN (SELECT 1 AS s UNION ALL SELECT -1) k WHERE a.cost_total <> 0
        UNION ALL
        SELECT 'entry', e.id, e.date, l.account, l.amount, l.contact_id, l.cash_id, e.memo
          FROM biz_entry_lines l JOIN biz_entries e ON e.id = l.entry_id
        UNION ALL
        SELECT 'payroll', r.id, r.date, k.account,
               CASE k.account WHEN '6100' THEN r.gross WHEN '6110' THEN r.employer WHEN '2300' THEN -r.net
                    ELSE -(r.deductions + r.employer) END, NULL, NULL, r.month
          FROM biz_payroll_runs r
          JOIN (SELECT '6100' AS account UNION ALL SELECT '6110' UNION ALL SELECT '2300' UNION ALL SELECT '2310') k
         WHERE r.status = 'issued'""",
}


def install_views(conn) -> None:
    """Create the views, or replace those whose definition changed (never dropping one that is in use as is)."""
    have = {r[0]: r[1] for r in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='view'")}
    want = {name: f"CREATE VIEW {name} AS {' '.join(_strip(body).split())}" for name, body in VIEWS.items()}
    if all(have.get(n) == sql for n, sql in want.items()):
        return
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        for name in want:
            conn.execute(f"DROP VIEW IF EXISTS {name}")
        for sql in want.values():
            conn.execute(sql)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _strip(sql: str) -> str:
    return "\n".join(line.split("--")[0] for line in sql.splitlines())
