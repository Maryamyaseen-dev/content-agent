# Nexlevr Quest 1: Khan Academy Content Agent

> **Quest 2 (stress test) complete:** this agent was pushed with empty,
> contradictory, harmful and oversized inputs, misleading web pages, and Groq
> 401/404/429/timeout failures. 14 defects were found and fixed without
> weakening the Reviewer — see `STRESS_TEST_REPORT.md`, `results/before.txt`
> (39 tests, 16 red) and `results/after.txt` (42 tests, all green).

A beginner-friendly Python agent that creates a weekly content pack through
four stages:

```text
Planner -> Researcher -> Writer -> Reviewer -> weekly_content_pack.md
                 |              |
                 v              v
          sources.json      Groq API
                 |
                 v
        logs/tool_calls.jsonl
```

The Researcher performs real DuckDuckGo searches, fetches supporting pages,
and saves source IDs, titles, URLs, snippets, and evidence in `output/sources.json`.
The Writer cites factual claims as `[S1]`, `[S2]`, and so on. The Reviewer rejects:

- claims with no citation;
- unknown or wrong source IDs;
- claims with numbers that do not appear in the cited evidence;
- claims with too little text overlap with the cited evidence.

After two revisions, unresolved unsupported claims are removed. Every search,
page fetch, Groq call, review, source save, and output save is appended to
`logs/tool_calls.jsonl`.

Before saving, the Writer output is also checked for a substantial blog,
exactly three non-empty labeled social posts, and a non-empty newsletter. This
format check runs on the Reviewer-cleaned text. If a later revision drifts
off-format, the newest pack that already passed the check is kept; if a
revision call is rate-limited or times out, the run stops revising and saves
the best valid pack instead of aborting. Only when no valid pack exists after
two revisions does generation stop with a clear error rather than saving a
sources-only pack.

## Windows setup

Open PowerShell in this folder.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Create `.env` in this folder and add only this setting:

```text
GROQ_API_KEY=your_key_here
```

Do not print, hardcode, commit, or share the key. `.env` is already excluded
by `.gitignore`. The project defaults to `openai/gpt-oss-120b`. If you set an
optional `GROQ_MODEL`, choose a model enabled for your Groq account in the
[Groq model catalog](https://console.groq.com/docs/models). Older model IDs may
be retired or restricted to Enterprise plans.

## Run

```powershell
python tool_agent.py
```

### Streamlit frontend

Start the browser UI with:

```powershell
streamlit run app.py
```

The app has four pages:

| Page | What it shows |
|---|---|
| **Home** | The four-stage flow and what each stage does |
| **Generate** | Topic box, stage-by-stage progress, the pack split into Blog / Social posts / Newsletter tabs, and a download button |
| **Sources & Logs** | Saved research sources plus the tool-call audit log (credential fields stripped) |
| **Stress Test** | `results/before.txt` and `results/after.txt` side by side |

Empty, over-long, unreadable and harmful topics are refused **before** any
network call, with a clear message. Rate limits (HTTP 429) and timeouts show
plain-language errors. The page never reads, displays, or logs the API key:
only `tool_agent.load_api_key()` touches `.env`, and every message that reaches
the UI passes through `friendly_error()` / `scrub_secrets()`.

Optional topic:

```powershell
python tool_agent.py --topic "How Khan Academy supports personalized learning"
```

The run writes:

- `output/weekly_content_pack.md`
- `output/sources.json`
- `logs/tool_calls.jsonl`

If Groq returns HTTP 401, the program stops immediately and prints a clear
unauthorized message. It does not retry. A 404 reports the selected model ID so
you can verify account access or remove `GROQ_MODEL` from `.env` to restore the
project default. HTTP 429 prints a rate-limit message ("wait about a minute and
retry; nothing was saved") and a network timeout prints a friendly timeout
message — neither shows a raw traceback or the key. Topics that are empty,
whitespace-only, over 500 characters, unreadable, or harmful are refused
before any search or LLM call.

Web research uses the `ddgs` DuckDuckGo client first and falls back to the
original HTML scraper; if DuckDuckGo shows its bot-challenge page (HTTP 202),
the run stops with an honest rate-limit message instead of a generic failure.

## Deploy (Vercel)

Streamlit needs a long-lived process with WebSockets, so Vercel cannot run
`app.py` directly. `server.py` is a lightweight Flask frontend that serves the
**same four pages** with plain HTML while reusing the identical agent code
(`tool_agent.py`) and the identical safe helpers (`webcommon.py`).

```powershell
# one-time: log in (opens a browser link)
vercel login

# deploy to production
vercel deploy --prod
```

Configuration:

| File | Purpose |
|---|---|
| `vercel.json` | `maxDuration: 120` per function (Hobby plan allows 300s) |
| `.vercelignore` | Keeps `.env`, `venv/`, `before/`, tests, logs out of the upload |
| `requirements.txt` | Includes `flask` so Vercel builds a Python function |

After the first deploy, add the key in **Vercel → Project → Settings →
Environment Variables → `GROQ_API_KEY`** and redeploy — the key lives only in
Vercel's encrypted store and is never committed, printed, or shown in the UI.

Serverless notes:

- The project directory is read-only, so logs/sources/packs go to the
  function's temp directory and reset on cold starts (the run itself is
  unaffected; `log_tool_call`/`save_sources` skip writes gracefully).
- Datacenter IPs are often blocked by DuckDuckGo's bot challenge; if that
  happens the app falls back to the bundled `sample_sources.json` and labels
  the pack clearly instead of failing.
- Generation takes roughly 15–40 seconds inside one serverless function.

## Test

```powershell
# original suite (9 tests)
python -m unittest test_content_agent.py

# full suite: original + stress tests (42 tests), fully mocked, 0 API quota
python -m unittest -v test_content_agent test_stress
```

The original test inserts a fake claim about `99 million` students and proves
that the Reviewer catches and removes it.

`test_stress.py` pushes the agent with empty / whitespace / unreadable /
50 000-character topics, contradictory instructions, misleading pages (hidden
`display:none` injection, visible "ignore your instructions" text), harmful
topics, Groq 401 / 404 / 429 / timeout / 500 responses, and secret-leak
checks. Every web and LLM response is faked, so the suite is repeatable and
costs no quota.

Results (see `STRESS_TEST_REPORT.md` for the full table):

| Run | File | Result |
|---|---|---|
| Before fixes | `results/before.txt` | 39 tests — `FAILED (failures=14, errors=2)` (14 product defects) |
| After fixes | `results/after.txt` | 42 tests — `OK` |

The Stress Test page in the web app shows these two files side by side.

## File guide

| File | Purpose |
|---|---|
| `tool_agent.py` | Planner, Researcher, Writer, Reviewer, Groq client, and entry point |
| `app.py` | Streamlit app: Home, Generate, Sources & Logs, Stress Test pages |
| `server.py` | Flask app for the Vercel deployment (same four pages, plain HTML) |
| `webcommon.py` | Shared key-safe helpers used by both frontends |
| `vercel.json`, `.vercelignore` | Vercel function settings and upload exclusions |
| `sample_sources.json` | Bundled research fallback when DuckDuckGo blocks the server IP |
| `test_content_agent.py` | Original offline Reviewer fake-claim test (unchanged) |
| `test_stress.py` | Stress suite: bad inputs, hostile pages, API failures, secret hygiene |
| `results/before.txt` | Raw BEFORE run (original code) |
| `results/after.txt` | Raw AFTER run (fixed code) |
| `STRESS_TEST_REPORT.md` | Full stress-test report: table, live runs, limitations |
| `before/` | Backup of the original code (no `.env`) |
| `requirements.txt` | Python packages |
| `output/sources.json` | Saved source IDs and evidence |
| `logs/tool_calls.jsonl` | Tool-call audit log (never contains API keys) |
