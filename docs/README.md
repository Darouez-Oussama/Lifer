# Lifer documentation

Start here. Each document covers one subject. Pick the reading order that fits what you want to do.

| Document | What it covers |
|---|---|
| [FEATURES.md](FEATURES.md) | Every feature and the rules behind it: planning, the daily plan, scoring, credits, sync, notifications, troubleshooting |
| [BUSINESS.md](BUSINESS.md) | Business accounts in full: using every screen (documents, payments, stock, cash, accounting, payroll, employee rewards), the rules, the journal record by record, the data model and locks, sync and number series, known limits |
| [ARCHITECTURE.md](ARCHITECTURE.md) | How the code is organized and how its flows work, with flowcharts: startup, the life of a day, goal → daily plan, storage and locks, cloud sync, reminders, translations, tests, CI |
| [MCP.md](MCP.md) | Using Lifer from claude.ai: the MCP server, its free setup (Oracle Cloud, DuckDNS, Caddy), connecting Claude, the tools, security |
| [BUILDING.md](BUILDING.md) | Building the Linux, Windows and Android apps, Android signing, the CI pipeline, making a release, moving from Momentum |
| [../CONTRIBUTING.md](../CONTRIBUTING.md) | Setting up, running the tests, adding translations, opening a pull request |
| [../CHANGELOG.md](../CHANGELOG.md) | What changed in each version |

## Reading order

**I want to use Lifer**
1. [The main README](../README.md): download and first start
2. [FEATURES.md → The idea in one minute](FEATURES.md#the-idea-in-one-minute)
3. The rest of [FEATURES.md](FEATURES.md) when you want the details, for example how the score is computed or how to set up sync
4. Running a business? [BUSINESS.md](BUSINESS.md), first half
5. Want Claude to plan with you? [MCP.md](MCP.md)

**I want to change the code**
1. [ARCHITECTURE.md](ARCHITECTURE.md): the overview, the code map and the flowcharts
2. [FEATURES.md](FEATURES.md): the rules the code must keep (the scoring weights, the locks, the noon rule…)
3. [CONTRIBUTING.md](../CONTRIBUTING.md): tests, translations, pull requests
4. [BUILDING.md](BUILDING.md): when you need to build or release
5. Changing business accounts? [BUSINESS.md → Changing it](BUSINESS.md#code-map): the journal, the locks and how to add a table or a rule

## Screenshots

| | |
|---|---|
| ![Dashboard](img/dashboard.png) Dashboard | ![Today](img/today.png) Today |
| ![Grand tasks](img/grand-tasks.png) Grand tasks | ![Calendar](img/calendar.png) Calendar |
| ![Statistics](img/statistics.png) Statistics | ![Morning recap](img/morning-recap.png) Morning recap |

The screenshots use the demo data (`./run.sh --demo`).
