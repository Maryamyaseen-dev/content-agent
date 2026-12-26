# Nexlevr Quest 1: Khan Academy Content Agent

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
format check runs on the Reviewer-cleaned text; if required content is still
missing after two revisions, generation stops with a clear error instead of
saving a sources-only pack.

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

Enter a topic and select **Generate**. The page displays the content pack,
saved research sources, and the most recent tool-call logs. It has no API-key
input and never reads or displays `.env` values in the interface.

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
project default.

## Test

```powershell
python -m unittest test_content_agent.py
```

The test inserts a fake claim about `99 million` students and proves that the
Reviewer catches and removes it.

## File guide

| File | Purpose |
|---|---|
| `tool_agent.py` | Planner, Researcher, Writer, Reviewer, Groq client, and entry point |
| `test_content_agent.py` | Offline Reviewer fake-claim test |
| `requirements.txt` | Python packages |
| `output/sources.json` | Saved source IDs and evidence |
| `logs/tool_calls.jsonl` | Tool-call audit log |
