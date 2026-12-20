# Lifer for Claude: the MCP server

The MCP server lets you use Lifer from **claude.ai**, in a chat or in a Project. Claude can read your accounts, analyse
them and change things. It can build a goal with its sub tasks, propose and lock a schedule, log work, keep your
habits, or run a business: invoices, payments, stock, the books and payroll.

claude.ai only talks to *remote* MCP servers over public HTTPS. So the server runs on an always-on machine, keeps its own
copy of each account, and syncs with your [Turso](https://turso.tech) databases like any other device. Your phone and PC
see Claude's changes within a minute, and Claude sees theirs.

- [How it works](#how-it-works)
- [Security](#security)
- [Set it up (free)](#set-it-up-free)
- [Connect Claude](#connect-claude)
- [Your accounts on the server](#your-accounts-on-the-server)
- [What Claude can do](#what-claude-can-do)
- [The rules Claude follows](#the-rules-claude-follows)
- [Maintenance](#maintenance)
- [Run it on your PC instead](#run-it-on-your-pc-instead)
- [Troubleshooting](#troubleshooting)
- [For developers](#for-developers)

## How it works

```mermaid
sequenceDiagram
    participant C as claude.ai
    participant S as Lifer MCP server<br/>(your VM)
    participant L as Local SQLite<br/>(one file per account)
    participant T as Turso<br/>(your cloud DB)
    participant P as Phone / PC app
    C->>S: OAuth login (your password), once
    C->>S: tool call: create_goal(...)
    S->>T: pull (if the last sync is over 30 s old)
    S->>L: tasks.create_task(...) (the app's own code and rules)
    S-->>C: the goal, its projected finish and health
    S->>T: push (within seconds)
    P->>T: pull (every minute while open)
    T-->>P: the new goal
```

- The server is a thin layer over the app's domain code (`src/lifer`, `src/lifer/business`). Every rule and lock is the
  same as in the app, so Claude can't do anything the app wouldn't allow.
- Each account is an ordinary Lifer data file. The server is one more sync device, with its own id block.
- While your apps are closed, the server does the app's daily work: it scores finished days, freezes today's plan
  (only after a successful sync, as the app does) and makes the daily backup.

## Security

- **One owner, one password.** claude.ai signs in with OAuth 2.1. The login page asks for your server password. The
  password is stored as a scrypt hash. After 10 wrong passwords in 15 minutes the login locks for the rest of the
  window.
- Access tokens last 1 hour and refresh tokens 90 days. Refresh tokens rotate: each one works once. Tokens, codes and
  sessions are stored as SHA-256 hashes in `server.db`, so a copy of that file gives no access.
- **Secrets never go through the chat.** Cloud tokens are only shown or typed on the server's own web pages, behind the
  same password. Claude never sees them and never asks for them.
- **Nothing irreversible without you.** Every tool that writes to the books, locks a schedule, deletes something or
  spends credits takes `confirm`. Without it, the tool runs the real function on a throwaway in-memory copy of the
  account and returns exactly what would change: the document number, the journal lines, the stock moves. Claude shows
  you this and asks before it calls again with `confirm=true`.
- `/mcp` only accepts requests addressed to your host name (DNS rebinding protection). The web pages use an HttpOnly,
  Secure, SameSite=Lax cookie and a CSRF token on every form.
- Sign every client out at once: `python -m lifer_mcp revoke-all` (see [Maintenance](#maintenance)).

## Set it up (free)

You need: a small always-on Linux machine with a public IP, a host name, and your Turso databases (Settings → Cloud
sync in the app). The steps below use **Oracle Cloud Always Free**, a free **DuckDNS** host name and **Caddy** for HTTPS.
About 30 minutes.

### 1. A free virtual machine (Oracle Cloud Always Free)

1. Sign up at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). A card is asked for verification. Always Free
   resources cost nothing.
2. Create a compute instance: **Ubuntu 24.04**, shape **VM.Standard.A1.Flex** (Ampere) with 1 OCPU and 6 GB, or
   **VM.Standard.E2.1.Micro** if Ampere has no capacity in your region. Keep the SSH key it gives you.
3. Open ports 80 and 443: in the instance's subnet, **Security List → Add Ingress Rules** for TCP 80 and 443 from
   `0.0.0.0/0`. Then on the VM itself (Oracle's Ubuntu images block them in iptables):
   ```bash
   sudo iptables -I INPUT 6 -p tcp --dport 80 -j ACCEPT
   sudo iptables -I INPUT 6 -p tcp --dport 443 -j ACCEPT
   sudo netfilter-persistent save
   ```

> Oracle may reclaim Always Free instances that stay idle (CPU under 20% for 7 days), and this server is idle most of
> the time. Upgrading the account to **Pay As You Go** avoids this. Always Free resources stay free on it. Set a budget
> alert at $1 to be safe. Oracle has also changed the free Ampere allowance without notice, so check the
> [Always Free resources](https://docs.oracle.com/iaas/Content/FreeTier/resourceref.htm) page.

### 2. A host name (DuckDNS)

Sign in at [duckdns.org](https://www.duckdns.org), create a subdomain (for example `my-lifer.duckdns.org`) and set it to
the VM's public IP. A domain you own works too: add an `A` record.

### 3. Install the server

```bash
sudo apt update && sudo apt install -y python3-venv git
sudo useradd --system --create-home --home-dir /var/lib/lifer lifer
sudo git clone https://github.com/Darouez-Oussama/Lifer.git /opt/lifer
sudo python3 -m venv /opt/lifer/.venv
sudo /opt/lifer/.venv/bin/pip install -r /opt/lifer/server/requirements.txt
```

Make your password hash, then the settings file:

```bash
cd /opt/lifer/server && /opt/lifer/.venv/bin/python -m lifer_mcp hash-password
sudo cp /opt/lifer/server/deploy/lifer-mcp.env.example /etc/lifer-mcp.env
sudo chmod 600 /etc/lifer-mcp.env && sudo nano /etc/lifer-mcp.env
```

| Setting | Value |
|---|---|
| `LIFER_PUBLIC_URL` | `https://my-lifer.duckdns.org` |
| `LIFER_TZ` | your time zone, for example `Africa/Tunis`. Days, the noon lock of work logs and the daily plan follow it. The server refuses to start without it |
| `LIFER_PASSWORD_HASH` | the line `hash-password` printed |
| `LIFER_DATA` | `/var/lib/lifer` |
| `TURSO_API_TOKEN`, `TURSO_ORG` | optional: new accounts then get their own Turso database automatically. Make a token with `turso auth api-tokens mint lifer-mcp`; the organization's slug is in `turso org list` |

Start it:

```bash
sudo cp /opt/lifer/server/deploy/lifer-mcp.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now lifer-mcp
journalctl -u lifer-mcp -f      # "Lifer MCP server: https://.../mcp" means it runs
```

### 4. HTTPS (Caddy)

```bash
sudo apt install -y caddy
sudo cp /opt/lifer/server/deploy/Caddyfile /etc/caddy/Caddyfile
sudo nano /etc/caddy/Caddyfile        # put your host name on the first line
sudo systemctl reload caddy
```

Caddy gets a Let's Encrypt certificate on its own. Check `https://my-lifer.duckdns.org/health`: it should answer
`{"ok":true,...}`.

A container instead of systemd: see `server/deploy/Dockerfile`.

## Connect Claude

1. In claude.ai: **Customize → Connectors → Add custom connector** (some versions call it Settings → Connectors). Choose a
   remote (web) connector.
2. URL: `https://my-lifer.duckdns.org/mcp`. Leave the OAuth client ID and secret empty: Claude registers itself.
3. Claude opens your server's login page. Enter your password. You are sent back to Claude, connected.
4. In a chat, turn the Lifer connector on from the tools menu. In a **Project**, enable it for the project. You can also
   paste `server/lifer_mcp/instructions.md` into the project instructions, although the server already sends it to Claude.

The Free plan allows one custom connector. On Team and Enterprise plans an owner adds it for the organization.

## Your accounts on the server

Open `https://my-lifer.duckdns.org/accounts` and sign in with the same password.

- **Bring an existing account (phone or PC):** in the app, Settings → Cloud sync shows the database URL. Make a token with
  `turso db tokens create <database>`. On the server page, create an account of the same kind (personal or business),
  open it, paste the URL and token under **Cloud database**, and choose **The cloud's**. The server downloads it.
  The **main** account that exists from the start can be linked the same way.
- **A new account:** ask Claude ("create a business account called Shop") or use the form. With Turso credentials on the
  server it gets its own cloud database at once. Then open its page: **Connect your phone or PC** shows the URL and token
  to paste in the app (Settings → Cloud sync → Download).
- **Remove** takes an account off the server only. Its cloud database and your devices keep their data.

## What Claude can do

About 120 tools. Each one has a description Claude reads, so you just ask in your own words.

| Area | Examples |
|---|---|
| Accounts | list, create (personal or business), rename |
| Today | the overview (plan, time blocks, score so far, credits, streak, warnings), check in and out, timer, log work |
| Goals | create a goal with its whole tree in one call, add, edit, move, complete, delete; extend a deadline with a reason; suggest a realistic deadline |
| Analysis | projection (finish date and health of every goal, daily load), statistics and insights, reports by day, estimate accuracy, weekly review |
| Schedule | list, create, change (before it starts), delete (preview first); days off |
| Habits, inbox, notes | create, check, archive; capture; notes and links on tasks; search |
| Rewards | catalog, redeem (preview first), savings goal, badges |
| Business setup | first setup, details, currency, taxes, cash and bank accounts, chart of accounts, payroll rules |
| Sales and purchases | contacts, products and stock, drafts, issuing, quote → invoice, invoice → credit note, PDF links |
| Money | payments and advances, credit notes used or paid back, write-offs, expenses, transfers, owner's money, journal entries, reversals, opening balances, bank statement ticks |
| Reports | profit and loss, balance sheet, tax, aged balances, overdue invoices, months, journal, account moves, check of the books; closing periods |
| People | employees, leave, payroll (start, recalculate, issue, pay, reverse), payslip PDFs, employee tasks, points and rewards |

Some things to ask:

- "Plan my thesis: research 5 h, writing in three chapters of 8 h each, due March 1. Will it fit my schedule?"
- "Why was my score low this week? What should I change?"
- "Propose a schedule of 12 hours a week for the next 8 weeks." Claude proposes it first, because a schedule locks.
- "Invoice Ali for 2 chairs and delivery, and send me the PDF."
- "Who owes me money, and since when?"
- "Run November's payroll."

## The rules Claude follows

The server sends Claude a short rules sheet (`server/lifer_mcp/instructions.md`):

- Personal: score = 60% plan done + 25% attendance + 15% punctuality; a schedule locks from its first day; work logs lock
  at noon the next day; the plan is frozen once a day. Details in [FEATURES.md](FEATURES.md).
- Business: amounts are decimals in the account's currency; issued documents never change (a credit note corrects them);
  a wrong payment, expense or entry is reversed by an opposite record. Details in [BUSINESS.md](BUSINESS.md).
- **Preview, then confirm.** Tools that take `confirm` are called first without it. Claude shows you the preview and only
  confirms after you agree.
- Claude never asks for or repeats passwords or cloud tokens.

When Claude tries something a rule forbids (logging work on a locked day, editing an issued invoice), the tool answers
with the app's own message and Claude explains it.

## Maintenance

| Task | How |
|---|---|
| Update | `cd /opt/lifer && sudo git pull && sudo .venv/bin/pip install -r server/requirements.txt && sudo systemctl restart lifer-mcp` |
| Logs | `journalctl -u lifer-mcp -f` |
| Sign every client out | `cd /opt/lifer/server && sudo -u lifer LIFER_DATA=/var/lib/lifer /opt/lifer/.venv/bin/python -m lifer_mcp revoke-all`, then connect Claude again |
| Change the password | `hash-password`, put the new line in `/etc/lifer-mcp.env`, `sudo systemctl restart lifer-mcp` |
| Backups | each account keeps 14 daily backups in its folder under `/var/lib/lifer`, and your Turso database holds everything |

## Run it on your PC instead

No VM needed, but Claude can reach the server only while the PC is on. The app and the server must not open the same
data folder at the same time: give the server its own folder and let both sync through Turso (link the accounts on the
server's page as above).

```bash
cd server
LIFER_PUBLIC_URL=https://<your-tunnel-host> LIFER_TZ=Africa/Tunis LIFER_PASSWORD_HASH='scrypt:...' \
  LIFER_DATA=../data-server ../.venv/bin/python -m lifer_mcp serve
cloudflared tunnel --url http://localhost:8765      # in another terminal
```

A quick tunnel gets a new random host name each time it starts. Set `LIFER_PUBLIC_URL` to it and add the connector
again. A named Cloudflare tunnel keeps one host name. Render's free tier sleeps after 15 minutes and loses its disk, so
it doesn't suit this server.

## Troubleshooting

| Problem | What to do |
|---|---|
| Claude says it can't connect | Open `https://<host>/health`. If it fails: `systemctl status lifer-mcp caddy`, the ports in Oracle's security list and iptables, and the DuckDNS IP |
| "Too many wrong passwords" | Wait 15 minutes |
| The login page says the request expired | It lasts 10 minutes. Start again from Claude |
| Claude's changes don't reach the phone | On the account's page, check the cloud status. The app pulls every minute while open |
| Dates are a day off, or logs lock at the wrong time | `LIFER_TZ` is wrong. Fix it and restart |
| A preview and the real result differ | They can't: both run the same function. If another device changed the account in between, ask again |

## For developers

| Path | Role |
|---|---|
| `server/lifer_mcp/__main__.py` | `serve`, `hash-password`, `revoke-all` |
| `config.py` | settings from the environment, time zone, password hashing |
| `hub.py` | the accounts: one open `Database` and `CloudSync` each, lookup by id or name, the app's daily work |
| `auth.py`, `store.py` | OAuth provider for the MCP SDK; `server.db` (clients, codes, tokens, sessions, failed logins, download links) |
| `web.py` | login, account pages, PDF downloads, `/health` |
| `common.py` | the `register` decorator (domain errors become tool errors), shared arguments |
| `dryrun.py` | previews: the real function on an in-memory copy, with the rows it changed |
| `tools_accounts.py`, `tools_personal.py`, `tools_business.py` | the tools |
| `instructions.md` | the rules sheet sent to Claude |
| `deploy/` | Caddyfile, systemd unit, env example, Dockerfile |

- The server is not part of the app's builds: `flet build apk` packages `src/` and `flet pack` starts from
  `src/main.py`. Its dependency (`mcp`, the official MCP Python SDK) is in `server/requirements.txt`.
- Texts in `server/` are English only and don't use `_()`: Claude reads them and answers in the user's language.
  Domain messages come in English because the server calls `i18n.set_lang("en")`.
- A new tool: a plain function under `@register(server, ...)` with type hints (they become the schema) and a docstring
  (the description). Anything that writes to the books goes through `Biz.books(fn, confirm)`.
- Tests: `tests/test_mcp.py` runs the tools in-process, checks previews, locks, sync with `hrana_mock.py`, and the OAuth
  flow over HTTP. They are skipped when `mcp` is not installed.
- Run it locally: `LIFER_PUBLIC_URL=http://localhost:8765 LIFER_TZ=UTC LIFER_PASSWORD_HASH=... python -m lifer_mcp`
  from `server/`, then point the [MCP Inspector](https://github.com/modelcontextprotocol/inspector) at
  `http://localhost:8765/mcp`.
