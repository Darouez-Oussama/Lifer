# Business accounts

A business account turns Lifer into a small business manager for **one owner and one currency**: sales, purchases,
stock, cash and bank, accounting, staff and payroll, and tasks with points and rewards for employees. Everything is
local, and it can sync to your own cloud database like a personal account.

This page is the complete guide to that part of Lifer. The first half is for people **using** it, the second half for
people **changing** it.

- [What it is, and what it is not](#what-it-is-and-what-it-is-not)
- **Using it**
  - [First start](#first-start)
  - [Contacts and products](#contacts-and-products)
  - [Selling and buying: documents](#selling-and-buying-documents)
  - [Money in and out: payments, credits, write-offs](#money-in-and-out-payments-credits-write-offs)
  - [Stock](#stock)
  - [Cash, bank and expenses](#cash-bank-and-expenses)
  - [Accounting: reports, entries, closing](#accounting-reports-entries-closing)
  - [Staff, leave and payroll](#staff-leave-and-payroll)
  - [Tasks, points and rewards for employees](#tasks-points-and-rewards-for-employees)
  - [Several devices](#several-devices)
  - [With Claude](#with-claude)
  - [Reminders](#reminders)
- [Rules reference](#rules-reference)
- **Changing it**
  - [Code map](#code-map)
  - [Amounts: whole numbers only](#amounts-whole-numbers-only)
  - [Data model](#data-model)
  - [Immutability: the lock triggers](#immutability-the-lock-triggers)
  - [The books are views](#the-books-are-views)
  - [The journal, record by record](#the-journal-record-by-record)
  - [Sync, number series and the check of the books](#sync-number-series-and-the-check-of-the-books)
  - [Adding a table, a column or a rule](#adding-a-table-a-column-or-a-rule)
  - [Tests](#tests)
- [Known limits](#known-limits)

---

## What it is, and what it is not

**It is** bookkeeping that keeps itself right: you issue invoices, record bills and payments, and Lifer writes the
double-entry books, the stock and the reports from them. Nothing that was issued can be edited or deleted. Mistakes
are corrected by a new, dated record, as an accountant would do.

**It is not** certified accounting or payroll software. It knows no country's tax, payroll or invoicing law. You set
your own taxes, payroll deductions and number prefixes. Check them, and what you file, with an accountant.

**Not included:** employee logins, several currencies in one business, recurring invoices, electronic invoicing,
bank connections, depreciation, a till with a barcode reader.

Try everything with sample data: `./run.sh --demo` opens a demo folder that holds a personal account and *Lumen
Workshop*, a small lamp workshop with five months of history.

---

# Using it

## First start

Create the account from the account switcher (top of the sidebar) → **New account** → *Business*. On its first opening
a short guide asks for:

| Field | Notes |
|---|---|
| Business name | Shown on documents and in the window title. |
| Currency and decimals | **Fixed once any amount is recorded**, because amounts are stored in the currency's smallest unit. |
| Usual tax | Optional, for example `VAT` at `19`. More taxes in Settings. |
| Working week | Monday to Friday, Sunday to Thursday or Monday to Saturday. Any set of days later in Staff → Pay rules. |
| Bank account | Creates a *Bank* account next to *Cash*. |

If the business already syncs from another device, choose **I already use the cloud** instead and connect it under
Settings → Cloud sync.

Everything else is in **Settings**:
- **Business details:** logo, address, phone, email, tax number, and a footer line printed on sales documents.
- **Money and documents:** currency, payment terms (days to pay, 30 by default), number prefixes per document kind,
  and **taxes**.

### Taxes

| Kind | Rate typed as | Charged |
|---|---|---|
| **Percentage** | `19` → 19 % | on the line's net amount |
| **Per unit** | an amount | once per unit of quantity (an eco tax, an excise) |
| **Per document** | an amount | **once per document** that has it on any line (a stamp duty such as Tunisia's *timbre fiscal*) |

- A percentage or per-unit tax can be **included in your prices**: the price already contains it, so what the customer
  pays doesn't change and the net amount is computed backwards.
- A percentage tax can be **compound**: also charged on the taxes before it.
- A per-document tax is never included in prices, and no other tax is charged on it.
- Changing a tax applies to new documents. What was issued keeps the taxes it was issued with.

## Contacts and products

- **Contacts** are customers, suppliers or both, with their own payment terms if they differ from the business's.
  A contact's page shows what they owe you and what you owe them, their documents and their payments.
- **Products** have a selling price, a usual buying price (cost), sales and purchase taxes, a unit and optionally a
  reference (SKU, unique among active products). **Services** are the same without stock.
- Tick **Track stock** on a product to follow its quantity and value. Once it has stock movements, tracking can't be
  turned off.
- Set an **alert level**: at or below it the product shows on the dashboard, and **Order what is low** prepares a
  purchase order that brings each one back to twice its alert level.
- A contact or product that was ever used is **archived** instead of deleted, and can be restored.

## Selling and buying: documents

```mermaid
flowchart LR
    quote[Quote] -->|convert| inv[Invoice] -->|convert| cn[Credit note]
    order[Purchase order] -->|convert| bill[Supplier bill] -->|convert| ref[Supplier refund]
```

| Document | Turned into | When issued |
|---|---|---|
| Quote | Invoice | nothing is booked |
| **Invoice** | Credit note | income, tax, goods leave the stock |
| **Credit note** | – | takes back part of an invoice: less income and tax; goods come back **if you say so** |
| Purchase order | Supplier bill | nothing is booked |
| **Supplier bill** | Supplier refund | expense or goods into stock, tax to recover |
| **Supplier refund** | – | takes back part of a bill; goods go back **if you say so** |

**Draft, then issue.** A document is a draft that you can edit and delete until you **issue** it. Issuing:
1. checks it: at least one line, a contact (an invoice may go without one, for a cash sale), not more than what is left
   on its source document, a date outside any closed period, and for invoices and credit notes **the date order**
   (below);
2. gives the number, for example `INV-2026-0007`;
3. copies everything later reports need: the contact's details, the taxes and their rates, the ledger accounts, and the
   cost of the goods that move;
4. locks it for good.

Quotes and orders can be reopened as drafts, accepted, declined or cancelled, as long as nothing was made from them.

**Converting** makes a new draft with whatever has not been carried over yet, so a quote can be invoiced in several
parts but never twice. A credit note can't exceed what is left of its invoice, in quantity per line and in total.
A per-document tax is not copied onto a credit note or refund. Add it on the lines if it should be given back.

### Credit notes and refunds: goods or price only

Each line of a stocked product on a credit note or supplier refund has a switch:

- **The goods come back into stock** (credit note) / **The goods go back to the supplier** (refund), **on** by default:
  the quantity moves. Goods come back at the cost they left with. Goods sent back leave at the current average cost,
  and any difference with what the supplier refunds goes to *Stock differences*.
- **Off: the price only changes.** A discount after the sale, a correction, a supplier's lower price. Stock, its value
  and the cost of goods sold stay as they are. On a refund, the lower cost is booked to *Stock differences*.

The issued document marks those lines *Price only: no goods move*. A price-only line still uses up the quantity it
names on the original document.

### Numbers

`prefix-series-year-sequence`, for example `INV-2026-0007` or `INV-B-2026-0003`:
- one sequence per **kind**, **series** and **year of the document's date**, starting at 0001;
- the series is empty on the first device and `B`, `C`… on other synced devices (see [Several devices](#several-devices));
- a number is never given twice. Deleting a draft leaves no gap, because drafts have no number.

**Invoices and credit notes follow their dates.** Issuing one dated *before* the last issued one of the same series
and year is refused: *"INV-2026-0012 is dated Mar 14, 2026. A new one can't be dated before it."* Many countries
require it. Backdating into an earlier year is fine, since that year has its own sequence. Invoices entered as
*Before Lifer* balances are numbered in their own series (`INV-OB-…`) and are exempt.

### PDF

Every document and payslip exports as an A4 PDF in the language of the app, laid out right to left in Arabic, with
your logo, details, the contact's copied details, lines, taxes, totals and footer.

## Money in and out: payments, credits, write-offs

- **Record a payment** from a customer or to a supplier into a cash or bank account. Match it with one or several open
  documents (oldest due first by default) or leave part of it unmatched.
- **Advances:** what is not matched stays with the contact as an advance and can be used on a later document.
- **Credit notes and supplier refunds** are used on an open invoice or bill of the same contact, or paid back in cash.
- **Give up the rest** of an invoice (it becomes *Unpaid by customers*, a loss) or **drop a small difference** on a bill
  (it becomes *Other income*).
- **Mistakes:** reverse a payment (an opposite payment is recorded and its documents are to be paid again), or undo one
  match, write-off or use of a credit. Nothing is ever erased.

A document's state follows from what settled it: *Open*, *Partly paid*, *Overdue* (past its due date), *Paid*; credit
notes are *Open* or *Used*.

## Stock

- Stock moves **when an invoice, bill, credit note or refund is issued**. There are no separate delivery notes.
- **Average cost:** goods leave at the average cost of what is on hand at that moment, frozen into the document line.
  A bill entered late doesn't change the cost of past sales.
- Selling more than you have is allowed. What is missing is costed at the product's usual buying price, and the
  quantity goes below zero until the next bill.
- **Corrections:** count the shelf (Lifer books the difference), record a loss, take goods for your own use, or enter
  the stock you had before Lifer (*Opening balances*).

## Cash, bank and expenses

- **Cash and bank** shows each account's balance and movements. **Tick** movements against your bank statement: the
  ticked total must match the statement, and what is left unticked is what the bank hasn't seen yet.
- **Transfers** between accounts, **owner's money in** (capital) and **out** (drawings).
- **Expenses** are for what is paid on the spot without a supplier bill (rent, fuel, bank fees): an amount paid, tax
  included, split into net and tax by the tax you choose. They can also pay *Tax to pay*, loans, equipment, and the
  salaries and contributions of a payroll. Use a supplier bill for goods that go into stock or that you pay later.
- An expense or transfer recorded by mistake is **reversed**, not deleted.

## Accounting: reports, entries, closing

- **Profit and loss** and **balance sheet** for any period, from the journal. The balance sheet adds this year's result
  and earlier results to equity, so it always balances.
- **Who owes what:** per contact, what is not yet due, late by 1–30, 31–60, 61–90 and over 90 days, minus their
  advances and unused credits.
- **Taxes:** tax on sales and on purchases per tax, by **document date** (not payment date), and the difference to pay or
  get back. Per-document taxes have their own row with no taxed amount. A renamed tax keeps one row.
- **Journal** and the **list of accounts** (you can add accounts and switch off unused ones; the ones Lifer uses itself
  stay). Every report exports to **CSV** that opens in Excel or LibreOffice with accents intact.
- **Entries by hand** for anything else: debits must equal credits. They can't touch *Owed by customers*, *Owed to
  suppliers* or *Stock*, which only documents, payments and stock records move.
- **Before Lifer:** opening cash and bank balances, stock, and unpaid invoices and bills, all against *Opening
  balances*, so they don't count in this year's result.
- **Closing a period** (a past date) refuses anything dated up to that day. Drafts dated in it must be issued or
  deleted first. You can **reopen** later; the history of closings is kept.

## Staff, leave and payroll

**Employees** have a monthly gross salary, a start date (and an end date when they leave), yearly paid leave, and
details printed on payslips.

**Working week** (Staff → Pay rules): the days people work. Payroll for part of a month, unpaid leave and the default
length of a leave count only these days. Choose any days, or a quick choice (Monday to Friday, Sunday to Thursday,
Monday to Saturday).

**Leave** is paid, sick or unpaid; requested, approved or refused; counted in half days. Two leaves of one person
can't overlap. Paid leave left = yearly days + days won as rewards − approved paid leave taken that year.

**Payroll**, once a month:

```mermaid
flowchart LR
    prep["Prepare the month<br/>(draft: one payslip per person<br/>who worked in it)"] --> check["Check, change bonuses,<br/>Calculate again"] --> issue["Issue<br/>(booked, locked)"] --> pay["Pay salaries and<br/>contributions"]
    issue -->|mistake| rev["Reverse<br/>(after reversing its payments)"]
```

For each person and month:

```
salary      = monthly salary × working days worked in the month ÷ working days of the month
absence     = monthly salary × unpaid leave (half days) ÷ (2 × working days of the month), at most the salary
gross       = salary + bonus − absence
deductions  = Σ your "taken from the salary" rules   (percent of gross, or a fixed amount)
employer    = Σ your "paid by the business" rules    (percent of gross, or a fixed amount)
net         = gross − deductions                      (a payroll with a negative net can't be issued)
```

The rules are yours (Staff → Pay rules). Issuing books salaries and employer contributions as costs, with *Salaries to
pay* and *Payroll contributions to pay* as debts. Paying them through the payroll page clears those debts.

## Tasks, points and rewards for employees

- **Tasks** go to one employee (or nobody yet), with a priority, points and an optional due date.
- A finished task gives its employee **all its points if done on time, half (rounded up) if late**. Reopening takes
  them back. Points can also be given or taken by hand, with a reason.
- **Rewards** (Staff → Rewards) cost points and give **days of leave**, a **salary bonus** or anything else you name.
  An employee needs enough points. What a reward costs and gives is copied when it is given.
- Leave won adds to the paid leave of that year. A bonus goes into the next payroll prepared for that month or later.
  Its payslip bonus can't be set below the rewards it pays. If that payroll is deleted or reversed, the bonus waits for
  the next one.
- Cancelling a reward returns its points, unless its bonus is already in a payroll.

## Several devices

A business syncs like a personal account (Settings → Cloud sync), to its **own** cloud database: Lifer refuses one that
another account on the device uses, or that belongs to a personal account.

- Each extra device numbers documents in its **own series** (`INV-B-2026-0001`), so two devices that work offline
  never give the same number.
- Sync never refuses what another device recorded, or the devices would disagree for good. After each sync, Lifer
  **checks the books** and lists anything to look at under **To check in your books** on the dashboard: the same invoice
  paid twice on two devices, a record that arrived in a closed period, a document whose lines haven't all arrived yet,
  numbers out of date order. It warns and changes nothing.

## With Claude

The MCP server ([MCP.md](MCP.md)) gives Claude in claude.ai the same business tools, with the same rules and locks.
The server is one more device, so it numbers documents in its own series.

- **Preview, then confirm.** Every tool that writes to the books (issuing a document, a payment, an expense, a transfer,
  an entry, a reversal, a stock adjustment, a payroll, closing a period) takes `confirm`. Without it, the tool runs on a
  throwaway copy of the business and returns the number the document would get, every journal line and every stock
  move. Claude shows you this and only confirms once you agree. Drafts, contacts, products and settings don't touch the
  books, so they need no confirmation.
- Amounts are given and shown as decimals in the business's currency (`"1250.500"`), quantities as decimals, rates as
  percents. Claude never sees the whole-number scales.
- Claude can't change anything issued either: it corrects with a credit note or a reversal, as you would.
- PDFs come as a download link from your server, valid 15 minutes.

## Reminders

With notifications on (Settings → Notifications), at the morning time:
- invoices that became overdue yesterday;
- supplier bills due tomorrow;
- employees' tasks due today.

Each one can be switched off. Reminders of every account on the device arrive, named by account.

---

# Rules reference

| Subject | Rule | Where |
|---|---|---|
| Rounding | To the nearest unit, halves away from zero. Each tax is rounded once per document, then spread over the lines so they add up to the totals. | `money.compute` |
| Included tax | The price contains it; the net is computed backwards and what the customer pays never changes. | `money.compute` |
| Per-document tax | Charged once per document on the first line that carries it; base 0; never included, never compounded; not copied to credit notes and refunds. | `money.compute`, `docs.convert` |
| Numbers | `prefix-series-year-seq`; seq = highest of that kind, series and year + 1. | `docs._next_number` |
| Date order | Invoices and credit notes can't be issued before the last issued one of their series and year; opening documents use series `OB…` and are exempt. | `docs._check_order` |
| Source limits | Invoiced ≤ quoted, billed ≤ ordered, credited ≤ invoiced, per line (quantity) and per document (total). | `docs._check_source` |
| Stock cost | Average cost at the moment goods leave; beyond what is on hand, the usual buying price. Returns come back at the cost they left with. | `docs._Stock`, `docs._returned_cost` |
| Price-only lines | `restock = 0` on a credit note or refund line: no stock movement, no cost of goods sold; refunds book the difference to 5100. | `docs.issue` |
| Payment terms | Due date = document date + the contact's days, or the business's (30). | `docs.due_for` |
| Write-offs | Invoices to 6200 *Unpaid by customers*, bills to 4100 *Other income*. | `docs.write_off` |
| Currency | Can't change once an item, document, payment, expense, entry, employee or transfer exists. | `core.set_currency` |
| Closing | Only past days; drafts in the period must go first; anything dated up to the lock date is refused. | `ledger.close_period`, triggers |
| Working days | The weekdays in `biz_workdays` (Monday = 0), Monday to Friday by default. | `core.workdays_set`, `hr.workdays` |
| Payroll | See the formula above; issue refuses a negative net. | `hr._slip`, `hr.issue_run` |
| Points | All on time, half rounded up when late; reopening takes them back; balance = earned + given − rewards. | `work._earned`, `work.balance` |

---

# Changing it

## Code map

The rules live in `src/lifer/business/` and never import Flet (the tests and the background notifier run without a
UI). The screens live in `src/lifer/ui/business/`, one module per screen, each exposing `view(app)`.

| Module | Holds |
|---|---|
| `business/schema.py` | Tables, `ADDED_COLUMNS`, `TABLES` (synced), lock triggers, the views (`biz_stock_moves`, `biz_stock`, `biz_balances`, `biz_journal`) |
| `business/money.py` | Scales, parsing and formatting, `Tax`, `Line`, `compute()` (every tax kind) |
| `business/core.py` | Business settings (`DEFAULTS`), currency, ledger accounts (codes as constants), taxes, contacts, products, cash accounts, working days, lock date |
| `business/docs.py` | Drafts, issuing, numbers and series, stock cost, conversions, payments, advances, credits, write-offs, reversals, lists |
| `business/ledger.py` | Expenses, transfers, entries by hand, opening balances, closing, reports, tax report, aged balances, CSV, `problems()` |
| `business/hr.py` | Employees, leave, pay rules, payroll runs and payslips |
| `business/work.py` | Employee tasks, points, rewards, and what `hr.py` reads (leave won, bonuses) |
| `business/pdf.py`, `arabic.py` | PDF documents and payslips with fpdf2; Arabic letter joining (no HarfBuzz build exists for Android) |
| `business/demo.py` | The sample business |
| `ui/business/setup.py` | First-start guide; business cards in Settings (details, taxes, numbers) |
| `ui/business/documents.py` | Document lists, the editor (lines, taxes, restock switch), the viewer with its payments |
| `ui/business/sales.py`, `purchases.py` | Tabs of documents and payments on each side |
| `ui/business/products.py`, `stock.py` | Catalog; stock, movements, counts, low stock |
| `ui/business/contacts.py`, `cash.py` | Contacts; cash and bank with statement ticking |
| `ui/business/accounting.py`, `records.py` | Reports, journal, accounts, entries, closing; one record and its reversal |
| `ui/business/staff.py`, `work.py`, `points.py` | Employees, leave, payroll, pay rules and working week; tasks; rewards |
| `ui/business/dashboard.py`, `common.py` | Dashboard and *To check in your books*; shared widgets |

Other files involved: `db.py` loads the business schema, triggers and columns when `kind == "business"`; `accounts.py`
holds the list of accounts; `sync.py` syncs `db.synced_tables` and calls `docs.ensure_series`; `reminders.py` has the
business reminders.

## Amounts: whole numbers only

No floats anywhere. Every amount is an `int` at a fixed scale, and division goes through `Fraction`.

| Value | Stored as | Example |
|---|---|---|
| money | smallest unit of the currency | 12.50 EUR → `1250`; 1.000 TND → `1000` |
| quantity | thousandths | 1.5 kg → `1500` |
| unit price | hundredths of the smallest unit | 0.0125 EUR → `125` |
| percentage | thousandths of a percent | 19 % → `19000` |

In the journal a **debit is positive and a credit negative**, so every record sums to zero.

## Data model

All tables start with `biz_` and are synced (they are in `schema.TABLES`). Ids come from the device's id range like
every synced table.

| Table | One row per | Changes after creation? |
|---|---|---|
| `biz_accounts` | ledger account (code is the key, so every device seeds the same rows) | name, active |
| `biz_contacts`, `biz_items`, `biz_taxes`, `biz_cash_accounts` | contact, product or service, tax, cash or bank account | yes (issued records keep copies) |
| `biz_docs` | quote, invoice, credit note, order, bill, refund | only while `draft` (quotes and orders: status) |
| `biz_doc_lines` | line of a document: frozen `account`, `stocked`, `net`, `tax`, `cost_total`; `restock` | only while the document is a draft |
| `biz_doc_taxes` | tax of an issued document: copied name, kind, rate, base, amount | never |
| `biz_payments` | money from a customer or to a supplier; negative = the other way; `reverses_id` | never |
| `biz_allocations` | what settles what: a payment, a credit (`credit_id`) or a write-off (`account`) against a document | never |
| `biz_expenses`, `biz_transfers` | money spent at once; money moved between accounts | never |
| `biz_stock_adjustments` | count, loss, own use, opening stock | never |
| `biz_entries`, `biz_entry_lines` | entry by hand and its lines | never |
| `biz_closings` | a lock date; the latest row decides | never |
| `biz_cleared` | a cash movement ticked against the bank statement | yes |
| `biz_devices` | the number series of each synced device | no |
| `biz_employees`, `biz_leaves`, `biz_pay_rules` | employee, leave, pay rule | yes |
| `biz_payroll_runs`, `biz_payslips` | monthly payroll and its payslips (copies of the employee and rules) | only while `draft` |
| `biz_tasks`, `biz_points`, `biz_rewards`, `biz_reward_claims` | employee task, points given by hand, reward, reward given | yes |

Business settings are ordinary synced settings named `biz_…` (`core.DEFAULTS`). The device's own number series is
`device_series`, which is never synced.

## Immutability: the lock triggers

`schema.lock_triggers()` returns SQLite triggers, installed by `db._install_triggers()` next to the personal ones:

- an issued invoice, credit note, bill or refund can't be updated or deleted; a non-draft document can't be deleted
  or inserted directly;
- lines and taxes of a non-draft document, and payslips of an issued run, can't be inserted, updated or deleted. An
  update checks **both** the old and the new parent, so a row can't be moved into an issued document;
- payments, allocations, expenses, transfers, stock adjustments, entries and their lines, and closings can never be
  updated or deleted;
- nothing dated up to the lock date can be inserted or issued.

Like the personal locks, they step aside only while sync writes accepted data (`_sync_state.applying = 1`). **Never
weaken them** to make a feature easier: add a reversing record instead.

## The books are views

Nothing that changes is stored as a running total. Totals are SQL views over the frozen records, so two devices can't
overwrite each other's totals and the journal can't disagree with the documents:

```mermaid
flowchart LR
    inv[Invoices, credit notes,<br/>bills, refunds] --> moves[(biz_stock_moves)] --> stock[(biz_stock)]
    adj[Stock adjustments] --> moves
    pay[Payments] --> alloc[biz_allocations] --> bal[(biz_balances)]
    inv --> bal
    inv & pay & adj --> journal[(biz_journal)]
    exp[Expenses, transfers] --> journal
    entry[Entries by hand] --> journal
    run[Issued payroll runs] --> journal
    journal --> reports[Profit and loss, balance sheet,<br/>cash balances, taxes, months]
```

- `biz_balances.balance` = total − allocations. It uses `doc_id` for invoices and bills and `credit_id` for credit
  notes and refunds, through two indexed subqueries. Don't merge them into one `CASE` match: no index can serve that,
  and lists slow down to a scan per document.
- Views read only frozen columns, so changing a tax, a cost or an account later never rewrites history.
- `schema.install_views()` replaces a view only when its definition changed.

## The journal, record by record

The accounts are the codes in `core.py` (`1000` Cash, `1010` Bank, `1100` Owed by customers, `1200` Stock, `1300` Tax
to recover, `2000` Owed to suppliers, `2100` Tax to pay, `2300` Salaries to pay, `2310` Contributions to pay, `3000`
Owner's money in, `3100` Owner's money out, `3200` Opening balances, `4000` Sales, `4100` Other income, `5000` Cost of
goods sold, `5100` Stock differences, `6100` Salaries, `6110` Employer contributions, `6200` Unpaid by customers,
`6900` Other expenses).

| Record | Debit | Credit |
|---|---|---|
| Invoice | 1100 total | line accounts (4000…) net; 2100 tax |
| … stocked lines | 5000 cost | 1200 cost |
| Credit note | line accounts net; 2100 tax | 1100 total |
| … lines with goods back | 1200 cost | 5000 cost |
| Supplier bill | line accounts net (1200 for stocked goods); 1300 tax | 2000 total |
| Supplier refund | 2000 total | line accounts net; 1300 tax |
| … goods sent back | 5100 cost − refunded net (a credit when the supplier refunds more) | 1200 cost (instead of net) |
| … price only, stocked product | 2000 | 5100 net; 1300 tax |
| Customer payment | 1000/1010 | 1100 |
| Supplier payment | 2000 | 1000/1010 |
| Write-off of an invoice | 6200 | 1100 |
| Difference dropped on a bill | 2000 | 4100 |
| Expense | account net; 1300 tax | 1000/1010 amount |
| Transfer | receiving account | sending account |
| Stock adjustment (in; out is the opposite) | 1200 | 3200 opening, 3100 own use, else 5100 |
| Issued payroll | 6100 gross; 6110 employer | 2300 net; 2310 deductions + employer |
| Paying a payroll | 2300 / 2310 (as an expense) | 1000/1010 |
| Entry by hand | as typed (never 1100, 2000, 1200) | as typed |

Cash and bank lines go to 1000 or 1010 by the cash account's kind, which can't change once the account is used.
Reversals are the same rows with opposite amounts.

## Sync, number series and the check of the books

```mermaid
flowchart TD
    connect["Connect or replace the cloud copy"] --> series["docs.ensure_series()<br/>own series from biz_devices:<br/>'' for the first device, then B, C…"]
    series --> work["Issue offline: numbers in your own series"]
    work --> sync["Sync: rows from other devices<br/>written as they are (locks step aside)"]
    sync --> check["ledger.problems():<br/>double numbers, missing lines,<br/>unbalanced records, overpaid documents,<br/>over-invoiced lines, late records in a<br/>closed period, numbers out of date order"]
    check --> dash["Dashboard: To check in your books"]
```

- Document numbers have **no UNIQUE constraint**: sync writes with `INSERT OR REPLACE`, which would silently delete the
  other document. Series keep them apart instead.
- `problems()` caches its answer until the database changes (`conn.total_changes` and the language), because the
  dashboard asks on every refresh.
- A cloud database serves one account of one kind (`CloudSync._check_owner`).

## Adding a table, a column or a rule

- **New table:** add it to `schema.SCHEMA` (`CREATE TABLE IF NOT EXISTS`) and to `schema.TABLES` so it syncs. If it holds
  the owner's own work, add it to `CONTENT_TABLES` too, so connecting the cloud knows the account isn't empty.
- **New column:** add it to the table in `SCHEMA` **and** to `schema.ADDED_COLUMNS`, which `db._add_columns()` applies
  to existing files. Sync adds it to the cloud copy and fetches its values once on devices that update
  (`CloudSync._fetch_new_tables`). Never rename or drop a column: other devices and the cloud still use it.
- **New view** or a change to one: edit `VIEWS`. It is replaced on the next start.
- **A record that touches the books:** make it immutable (add its table to the lock loop in `lock_triggers`), give it
  a date and a `reverses_id`, add its rows to `biz_journal` so every record sums to zero, and extend `problems()` if two
  devices could create something inconsistent with it.
- **A user-visible rule** (a number, a limit, an account): update this page and `docs/FEATURES.md`.
- **Texts:** wrap them in `_()` / `N_()`, with French and Arabic in `lang_fr.py` and `lang_ar.py` (enforced by
  `tests/test_i18n.py`). Default account names are stored in English with `E_()` and translated when shown.

## Tests

`tests/test_business.py` covers the arithmetic, every document flow, stock, payments, the ledger, closing, payroll,
points and the PDFs. Its `shop` fixture ends every test with `books_balance()`: each record sums to zero, the stock
account equals the stock view, and receivables and payables equal open documents minus advances.
`test_random_trading_keeps_the_books_balanced` issues random documents, payments, credits (with and without goods),
reversals and write-offs. `test_two_devices_sell_offline` syncs two devices through `tests/hrana_mock.py`.
`tests/test_accounts.py` covers accounts and cloud ownership. Run them with `.venv/bin/python -m pytest -q`.

---

## Known limits

- **Closing across devices:** the lock in force is the latest row of `biz_closings` by its creation time, which comes
  from each device's clock. Devices with clocks far apart, or closing and reopening offline at the same time, can pick
  a different lock than you expect. Close and reopen from one device.
- **Numbers issued before a device's first sync:** two devices that both issued documents *before* connecting use the
  same empty series, so they may have the same numbers. Issued documents can't be renumbered. The check of the books
  lists them. Connect every device to the cloud before issuing on it.
- **Negative stock:** selling what isn't in stock costs it at the usual buying price. The next bill can then move the
  average cost away from the real one. Keep stock and bills up to date, or count the shelf.
- **Price-only credit notes use up quantity:** a price-only line still counts against what is left to credit on the
  original line, so a later return of the same goods needs a credit note within what is left.
- **Taxes by document date:** the tax report counts invoices, not payments. Cash-basis tax isn't supported.
- **One currency, no multi-company consolidation, no employee logins** (see [What it is not](#what-it-is-and-what-it-is-not)).
