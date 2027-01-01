# Kairos

A personal assistant that actually does things. You type one sentence — "just got the badminton string done, 80.99 rm" — and it checks the matching todo, records the spend under the right category, and tells you what it did.

It is a tool-using agent wired to four things you already keep: your Obsidian notes, your daily todo files, your Google Calendar, and a finance ledger it owns end to end. On top of that sits a web app with a chat surface and a finance dashboard.

![Kairos home](readme-images/homepage-lightmode.png)

<sub>Shown in the telemetry skin, light mode. There is a second skin and a dark mode for each — see [Two skins, two modes](#two-skins-two-modes) at the end.</sub>

---

## What it does

**Answers from your own notes.** Your Obsidian vault is embedded into a local vector store; the agent looks up the vault's folder structure, searches the relevant scope, and answers with the note it drew from — not a guess.

![Answering from vault notes](readme-images/example-for-search-personal-notes.png)

**Tracks money in plain language.** "31 for food" becomes a real transaction with a stable code like `TXN-000339`. "its under lunch" edits that same one. The agent never does arithmetic — every figure it reports comes back preformatted from the finance module, so the chat and the dashboard can never disagree.

![Recording and correcting a transaction](readme-images/example-for-recording-transaction.png)

**Handles a message with more than one intent.** A sentence that reports doing something *and* names an amount is two actions, and it does both.

![Todos and spending in one turn](readme-images/example-agent-todolist.png)

**Shows its work.** Every reply carries a run trace: which tools were called, the arguments they got, what came back, and how long each step took. When the agent picks a wrong category and retries, you see the retry.

![Run trace with a failed call and a retry](readme-images/example-agent-finance-tracker.png)

**Manages your calendar and daily todos**, with confirmation rules that scale to the risk — creating one event is free, deleting anything asks first.

All 26 tools behind these behaviours are catalogued in **[TOOLS.md](TOOLS.md)**.

---

## The finance dashboard

`/finance` is the direct-manipulation half. Month totals with a comparison to last month, a daily spend bar chart, categories ranked with the gap to the biggest, budgets, a monthly goal, and the full transaction list.

![Finance dashboard](readme-images/finance-page-lightmode.png)

Transactions group by day with a per-day subtotal. Hover a row to edit or delete it. **Explain this month** hands the already-computed summary to a model that writes prose around it — it is given no tools and no database, so it can only narrate numbers that were already final.

![Transaction list](readme-images/finance-page-2.png)

Categories are editable, and renaming one updates every past transaction so history stays together.

![Category management](readme-images/finance-page-3.png)

Deleting is a two-step with a way back: confirm first, then a toast with **UNDO**. Deleted transactions are soft-deleted and restorable by code.

<p align="center">
  <img src="readme-images/example-delete-transaction.png" width="49%" alt="Delete confirmation" />
  <img src="readme-images/example-toastmessage-transation-deletion-on-success.png" width="42%" alt="Undo toast" />
</p>

### Auto debits

Payments that repeat by themselves (a subscription, a loan) are set up once, weekly, monthly or yearly, with an optional deadline; without one they run until removed. Each is written to the ledger on its date. Kairos only records them and never moves money.

There is no background scheduler: whatever has come due is recorded just before the ledger is read, by the dashboard, the agent or the daily report run. Dates missed while the server was off are caught up on their own dates, and a unique key per date makes a double entry impossible (`src/finance/auto_debit.py`).

### Token usage (owner only)

`/usage` shows every model call: input, cached, output and thinking tokens, time taken and estimated cost, split by user, by what the call was for, and by model. It updates live while calls run. Tracking lives in `src/usage/` and stores counts, never message text. Prices are in `src/usage/pricing.py`; add a line there when changing models.

### Report emails

Every user gets a **weekly report** (Monday, covering last Monday–Sunday) and a **monthly report** (the 1st, covering last month) by email, on by default and switched off from the **report emails** card on the Finance page. Each email is drawn in the reader's own skin and mode, with charts embedded as images and the full report attached as a PDF:

- an AI **summary** at the top, then the total compared with the previous week or month;
- spend by day, a running total against last month (monthly), a category pie chart and category bars;
- budgets and the monthly goal (monthly);
- a short AI **analysis** at the end.

The figures all come from the same SQLite aggregation as the dashboard. The model gets them, plus the period's transactions, and a small exact calculator (`calc_sum`, `calc_difference`, `calc_percent_change`, `calc_share`, `calc_average`, `calc_ratio`). It may not do arithmetic itself: every number in its text must appear in the facts or in a calculator result, and any sentence with a number from anywhere else is dropped before the email is built (`src/finance/commentary.py`).

Mail goes out over SMTP from the owner's Gmail account, which is free and needs no domain. Turn on 2-Step Verification, create an [app password](https://myaccount.google.com/apppasswords), and set in `.env`:

```
KAIROS_SMTP_HOST=smtp.gmail.com
KAIROS_SMTP_PORT=587
KAIROS_SMTP_USER=you@gmail.com
KAIROS_SMTP_PASSWORD=...
KAIROS_MAIL_FROM=Kairos <you@gmail.com>
```

Gmail keeps a copy of every report in the account's Sent folder, which the terms tell users. Any other SMTP server works by changing the same five lines.

A `kairos-reports` Task Scheduler task runs `scripts/send_reports.py` daily at 08:00 (and on wake if the PC was off). Each run skips anyone who has not accepted the current terms and sends only what is due, within a catch-up window of 3 days (weekly) or 5 (monthly), and the delivery log in each ledger makes a period go out at most once. Register it once from an elevated PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts/register_reports_task.ps1
```

Useful by hand: `--dry-run` (what would be sent), `--user EMAIL --kind weekly --force` (send now), and `--preview` (every skin as HTML and PDF in `data/report-previews/`, from a copy of the owner's ledger).

---

## How it's built

![Kairos architecture](readme-images/architecture.svg)

A few decisions worth knowing:

- **The frontend is fully separate.** FastAPI serves JSON and nothing else; the Vite build is deployed to Cloudflare Pages, and the API is reached over its own domain.
- **Replies stream over SSE.** Each agent step — tool requested, tool result, final answer — is its own event carrying `elapsed_ms` and `step_ms`, which is what the run trace renders.
- **Conversations are persisted** in SQLite as an event log (user messages, tool calls, tool results, assistant replies, run errors), so history rebuilds exactly. Thread titles are generated in a background thread and pushed down the same stream when ready.
- **The agent and the dashboard share one finance module.** Both call `src/finance`; no SQL or money arithmetic lives in the tool layer, so the two paths cannot drift.
- **Money is stored in minor units** with the FX rate locked onto the transaction at record time, so editing a rate policy never rewrites history. Rates come from the Frankfurter API, and there is no silent fallback — an unresolvable rate is an error, not a wrong number.
- **The agent addresses records by design code** (`TXN-000339`), never by list position.

Not everything is local. The notes, todos, ledger, and vector store live on the machine running the API; the language model (Gemini), calendar, and exchange rates are external services, and the frontend is hosted.

---

## The tools

The agent has **26 tools** across five groups. Every one of them is listed with what it
does and when the agent reaches for it in **[TOOLS.md](TOOLS.md)** — the map below is the
shape of it.

```mermaid
flowchart LR
    A(["Kairos agent<br/><i>Gemini · LangGraph</i>"])

    A --> G["<b>General</b> · 1"]
    A --> N["<b>Obsidian notes</b> · 2"]
    A --> T["<b>Daily todos</b> · 4"]
    A --> C["<b>Google Calendar</b> · 4"]
    A --> F["<b>Finance</b> · 20"]

    G --> G1["get_current_time"]
    N --> N1["list_vault_structure<br/>search_notes"]
    T --> T1["list · add<br/>update · delete<br/>daily_todos"]
    C --> C1["list · create<br/>update · delete<br/>google_calendar_events"]
    F --> F1["<b>transactions</b><br/>record · update · delete<br/>restore · list · list_deleted"]
    F --> F2["<b>reporting</b><br/>get_finance_summary<br/>get_finance_budgets"]
    F --> F3["<b>reference data</b><br/>list · add · update<br/>categories + subcategories"]
    F --> F4["<b>targets</b><br/>set_finance_budget<br/>set_finance_goal"]
    F --> F5["<b>auto debits</b><br/>add · list · update<br/>delete · restore"]

    G1 --> GS(["system clock"])
    N1 --> NS(["ChromaDB + vault manifest"])
    T1 --> TS(["markdown files in the vault"])
    C1 --> CS(["Google Calendar API"])
    F1 --> FS(["SQLite ledger<br/>src/finance"])
    F2 --> FS
    F3 --> FS
    F4 --> FS
    F5 --> FS
```

Two rules cut across all of them. **Read before write:** mutating tools must quote back
something from a fresh read — a todo's index and expected text, a calendar `event_id` and
title, a transaction's design code — and a stale reference is refused rather than applied
to the wrong row. **The model never computes money:** finance tools hand back
preformatted strings, so there is no raw number for it to add up.

---

## How a message becomes an answer

```mermaid
sequenceDiagram
    autonumber
    participant B as Browser
    participant API as FastAPI
    participant DB as SQLite<br/>event log
    participant AG as LangGraph agent
    participant TL as Tools

    B->>API: POST /chat/stream
    API->>DB: create or resolve conversation<br/>store user message
    API-->>B: status · conversation_ready
    Note over API: new thread? a background worker<br/>generates the title in parallel

    API->>AG: stream with rebuilt history + runtime context

    loop until the model stops calling tools
        AG-->>API: tool_call_requested
        API->>DB: store call + args
        API-->>B: SSE event
        AG->>TL: run the tool
        TL-->>AG: result
        AG-->>API: tool_result_received
        API->>DB: store result
        API-->>B: SSE event
    end

    AG-->>API: final reply
    API->>DB: store assistant message
    API-->>B: final
    API-->>B: status · conversation_title_updated
    Note over B: every event carries elapsed_ms and step_ms —<br/>that is what the run trace draws
```

A run does not depend on the connection that started it. If the phone locks or the signal
drops, the run finishes on the server, and the page picks up the saved reply once it is back.
Only the stop button (`POST /conversations/{id}/stop`) or deleting the thread ends a run early.

The mic button in the chat box uses the browser's own speech recognition (the Web Speech API),
so it needs no server code. What it hears goes into the box to be checked, never straight to
the agent. Browsers without the API don't show the button, and some send the audio to their
maker to recognise it.

If a run ends without a reply, the error is written to the log rather than swallowed, and
the thread shows what happened.

---

## Keeping the vault in sync

Notes are only useful to the agent once they are embedded, and re-embedding a whole vault
on every keystroke is wasteful. So a watcher sits on the vault, waits for you to stop
typing, and then syncs only what actually changed.

`scripts/watch_vault.ps1` runs a `FileSystemWatcher` over the vault, ignores everything
that is not a note or an image, and debounces on a **five-minute quiet period** — the
timer restarts on every change, so a long editing session triggers exactly one sync at the
end of it. That sync runs `scripts/ingest_vault.py`, which is incremental: each note is
hashed together with the bytes of every image it references, so swapping a screenshot
without touching a word still counts as a change, while an untouched note is skipped
entirely.

```mermaid
flowchart TD
    V["Obsidian vault"] -->|"created · changed · renamed · deleted"| W["FileSystemWatcher<br/>scripts/watch_vault.ps1"]
    W --> REL{"a note or an image?<br/>.md .png .jpg .jpeg .webp<br/>and not inside .obsidian/"}
    REL -->|no| IG["ignore"]
    REL -->|yes| P["mark pending<br/>stamp the change time"]
    P --> Q{"5 minutes with<br/>no further change?"}
    Q -->|"still editing"| P
    Q -->|"quiet"| S["scripts/sync_vault.cmd<br/><i>logs to data/logs/vault-sync.log</i>"]
    S --> I["scripts/ingest_vault.py"]

    I --> H{"combined hash of note text<br/>+ referenced image bytes<br/>matches sync_manifest.json?"}
    H -->|"unchanged"| SK["skip"]
    H -->|"changed"| D["drop this note's existing chunks"]
    D --> CH["chunk: split on markdown headers,<br/>then size-split long sections<br/>512-token budget · 50-token overlap"]
    CH --> OC["OCR referenced images with Tesseract<br/>quality-gated, kept in document order"]
    OC --> EM["embed with bge-base-en-v1.5"]
    EM --> UP["upsert into ChromaDB"]
    UP --> MF["record the new hash in the manifest"]

    I --> GONE{"notes in the manifest<br/>no longer in the vault,<br/>or newly marked '(no embed)'"}
    GONE --> RM["remove their chunks<br/>and drop them from the manifest"]
```

Details worth knowing: chunk size is measured with the embedder's own tokenizer against
the fully assembled string that gets embedded, not a word-count guess. Every chunk carries
a folder and title prefix for better fuzzy recall, plus `chunk_index` / `total_chunks` so
neighbouring context can be pulled without re-reading the whole note. OCR text becomes its
own chunk sitting in its true position in the document, not appended at the end. And a note
whose filename ends in `(no embed)` is excluded — adding that marker to an already-ingested
note removes its chunks on the next sync.

The watcher is a long-running script, so it is registered as a **Windows Task Scheduler**
task that starts it at logon and leaves it running in the background — nothing to remember
and nothing to keep a terminal open for. To run it by hand instead:

```bash
powershell -ExecutionPolicy Bypass -File scripts/watch_vault.ps1
```

Or skip the watcher entirely and sync whenever you like — `uv run python -m scripts.ingest_vault`
does the same work.

---

## Repo layout

```text
src/
  core/        settings, clock, file locations and SQLite; everything else may use it, it uses nothing
  auth/        accounts, invites, terms, the Cloudflare Access login check, the request gate
  userspace.py each user's data folder, and the one place that knows its layout
  capabilities.py  which features each user gets (finance, notes, todos, calendar)
  ai_model.py  sets up every model call, so its tokens are counted
  todos.py     the owner's daily to-do files in the vault
  google_calendar.py  each user's calendar connection and the calls to Google
  live.py      tells a user's other open tabs that something changed
  api/         FastAPI app — chat SSE, conversations, finance, calendar, account, Google connect
  conversations/  chat runs, the agent and its prompts, stored threads, images, titles
  tools/       LangChain tools: obsidian, todos, google_calendar, finance, general
  finance/     the ledger: transactions, categories, budgets, auto debits, summaries, exchange rates
  notify/      the emailed finance reports: rendering, sending, the daily run
  usage/       token tracking: the call recorder, the log, and model prices
  retrieval/   vault search, its Chroma store, and the folder manifest
web/src/       React + Vite frontend
  pages/       one folder or file per page: chat, finance, usage, terms
  components/  pieces shared between pages
  lib/         the API client, shared queries, live updates, formatting
scripts/       vault ingestion, the file watcher, Google OAuth, invites, and the data migration
tests/         pytest suite over the finance module, tools, and API
TOOLS.md       every agent tool, what it does, and when it is used
```

---

## Running it

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 20+, and Tesseract if you want OCR of images inside notes.

Set up the environment (`.env`):

```text
VAULT_PATH=                            # your Obsidian vault (owner-only features)
GOOGLE_API_KEY=                        # Gemini
GOOGLE_CALENDAR_ID=                    # optional, defaults to primary
CONVERSATION_TITLE_MODEL=              # optional, defaults to the agent model

KAIROS_OWNER_EMAIL=                    # the owner's sign-in email
KAIROS_DEV_USER_EMAIL=                 # local development only: who you are on localhost
CF_ACCESS_TEAM_DOMAIN=                 # e.g. myteam.cloudflareaccess.com
CF_ACCESS_AUD=                         # the Access application's AUD tag

GOOGLE_OAUTH_WEB_CLIENT_SECRETS_PATH=  # Web application OAuth client, for Connect Google Calendar
GOOGLE_OAUTH_CLIENT_SECRETS_PATH=      # optional: Desktop client, for the owner's fallback script
KAIROS_FRONTEND_URL=                   # optional: where Google sends people back to
```

Kairos has accounts. Each user's chats, ledger, images and Google token live in their own
folder under `data/users/<id>/`, and nobody can reach another user's. The owner also gets
the Obsidian notes and to-dos. Everyone else is invite-only:

```bash
uv run python -m scripts.invite_user someone@gmail.com
```

Connect Google Calendar from the calendar tile on the home page. The owner can also do it
from this PC with `uv run python -m scripts.google_calendar_oauth`.

Ingest the vault into the vector store — the first run embeds everything, later runs only
touch what changed:

```bash
uv run python -m scripts.ingest_vault
```

Optionally leave the watcher running so edits sync themselves — by hand as below, or
registered as a Task Scheduler task that starts at logon:

```bash
powershell -ExecutionPolicy Bypass -File scripts/watch_vault.ps1
```

Start the API. With `KAIROS_DEV_USER_EMAIL` set, requests from localhost sign in as that
email; everything arriving through the tunnel needs a Cloudflare token:

```bash
uv run uvicorn src.api.main:app --reload --host 127.0.0.1 --port 8000
```

To have the API start with Windows instead, register the `kairos-api` Task Scheduler task
once from an elevated PowerShell. It runs at boot, signed in or not, restarts the server if
it exits, and writes a new `data/logs/api-<date>_<time>.log` at every start:

```bash
powershell -ExecutionPolicy Bypass -File scripts/register_api_task.ps1
```

It holds port 8000, so stop it before running the `--reload` server by hand
(`Stop-ScheduledTask kairos-api`; `Start-ScheduledTask kairos-api` brings it back).

Start the frontend in another terminal, then open `http://localhost:5173`:

```bash
npm install --prefix web && npm run dev --prefix web
```

Vite proxies `/api`, `/chat`, `/conversations`, and `/health` to the API, so there is no CORS in development.

Run the tests, the two linters, and the frontend tests. GitHub Actions runs them all, plus the frontend build, on every push:

```bash
uv run pytest
uv run ruff check .
uv run lint-imports      # which part of src may use which
npm test --prefix web
```

Deployment — Cloudflare Workers settings, the tunnel, Access, CORS, inviting users, and
the one-time move to per-user folders — is documented in [DEPLOYMENT.md](DEPLOYMENT.md).

---

## Two skins, two modes

The UI ships two complete looks — **telemetry**, clean and instrument-panel, and
**edgerunner**, neon and cyberpunk — each with a light and a dark mode. They are two
independent axes on `<html>`, restored by a script that runs before first paint so there
is no flash of the wrong theme, and the layout holds still across all four combinations.

**Telemetry**, the default — light above, dark here:

<p align="center">
  <img src="readme-images/homepage-telemetry-theme.png" width="49%" alt="Home, telemetry dark" />
  <img src="readme-images/finance-page-1-telemetry-theme.png" width="49%" alt="Finance, telemetry dark" />
</p>

**Edgerunner**:

<p align="center">
  <img src="readme-images/homepage-edgerunner-theme.png" width="49%" alt="Home, edgerunner" />
  <img src="readme-images/finance-page-edgerunner-theme.png" width="49%" alt="Finance, edgerunner" />
</p>

The walkthrough screenshots earlier in this file are all dark mode — the chat surface and
the run trace are easier to read that way in a document.

### On a phone

The screenshots above are from a desktop, but Kairos is built for a phone too — it
rearranges itself rather than shrinking everything down:

- **Your threads slide in from the side.** On a wide screen the list sits permanently on
  the left; on a phone it tucks away behind the menu button and slides in when you want it.
- **Chat and Finance are always one tap apart**, right at the top of the screen, so you
  never have to open the menu just to switch between them.
- **The dashboard stacks instead of scrolling sideways.** The summary cards, charts, and
  forms rearrange into a single column that fits the screen you are holding.
- **Buttons stay where you can tap them.** Actions that only appear when you hover a mouse
  are simply always visible on a touchscreen.
