"""Lightweight serverless version of the Khan Academy content agent.

Vercel cannot run the Streamlit UI (it needs a long-lived process with
WebSockets), so this module exposes the same four pages as plain
server-rendered HTML while reusing the exact same agent code (tool_agent)
and the exact same safe helpers (webcommon).

Pages:
  /            Home - the four-stage flow
  /generate    Topic form, live pipeline run, blog/social/newsletter + download
  /sources     Research sources and tool-call audit log (best effort)
  /stress      results/before.txt and results/after.txt side by side

The API key is never read into, displayed by, or logged from this file: only
tool_agent.load_api_key() (called inside generation) touches the key, and
every message that reaches the page passes through friendly_error/scrub_secrets.
"""

import base64
import html
import json
import re
from pathlib import Path

from flask import Flask, request

import tool_agent
from webcommon import (
    friendly_error,
    parse_pack,
    read_results,
    read_tool_calls,
    result_summary,
    scrub_secrets,
)

app = Flask(__name__)

BASE = Path(__file__).resolve().parent
RESULTS_DIR = BASE / "results"
SAMPLE_SOURCES = BASE / "sample_sources.json"

NAV = [
    ("/", "Home"),
    ("/generate", "Generate"),
    ("/sources", "Sources & Logs"),
    ("/stress", "Stress Test"),
]

STYLE = """
:root { --ink:#1c2733; --mut:#5b6b7c; --line:#e3e9ef; --acc:#2f6feb; --bg:#f6f8fb; }
* { box-sizing:border-box; }
body { margin:0; font:16px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;
       color:var(--ink); background:var(--bg); }
header { background:#fff; border-bottom:1px solid var(--line); }
.wrap { max-width:960px; margin:0 auto; padding:0 20px; }
nav { display:flex; gap:18px; align-items:center; padding:14px 0; flex-wrap:wrap; }
nav .brand { font-weight:700; margin-right:auto; }
nav a { color:var(--mut); text-decoration:none; font-weight:600; }
nav a:hover { color:var(--acc); }
main { padding:28px 20px 60px; max-width:960px; margin:0 auto; }
h1 { font-size:26px; margin:6px 0 14px; } h2 { font-size:19px; margin:26px 0 8px; }
.mut { color:var(--mut); }
.card { background:#fff; border:1px solid var(--line); border-radius:10px;
        padding:18px 20px; margin:14px 0; }
table { border-collapse:collapse; width:100%; background:#fff; font-size:14px; }
th,td { border:1px solid var(--line); padding:7px 10px; text-align:left;
        vertical-align:top; }
th { background:#eef3f9; }
input[type=text] { width:100%; padding:11px 12px; font-size:16px;
        border:1px solid #c9d4e0; border-radius:8px; }
button { background:var(--acc); color:#fff; border:0; border-radius:8px;
        padding:11px 22px; font-size:15px; font-weight:600; cursor:pointer;
        margin-top:12px; }
button:disabled { opacity:.6; cursor:wait; }
.btn2 { display:inline-block; background:#eef3f9; color:var(--acc);
        border:1px solid #cfdcff; padding:9px 16px; border-radius:8px;
        text-decoration:none; font-weight:600; font-size:14px; }
.ok { background:#e9f7ee; border:1px solid #bfe6cd; color:#17663a;
      padding:11px 14px; border-radius:8px; margin:12px 0; }
.err { background:#fdecec; border:1px solid #f3c6c6; color:#8a1f1f;
      padding:11px 14px; border-radius:8px; margin:12px 0; }
.note { background:#fff8e6; border:1px solid #f0dfae; color:#7a5b12;
      padding:11px 14px; border-radius:8px; margin:12px 0; font-size:14px; }
pre.raw { background:#0f172a; color:#dbe7ff; padding:14px; border-radius:8px;
      overflow:auto; font-size:12.5px; white-space:pre-wrap; word-break:break-word; }
.cite { background:#e8f0fe; color:#1a4fa0; border-radius:4px;
      padding:0 4px; font-size:13px; }
.post { border-left:3px solid var(--acc); padding:4px 0 4px 12px; margin:12px 0; }
.two { display:flex; gap:16px; flex-wrap:wrap; } .two > div { flex:1 1 380px; }
.stages td:first-child { font-weight:700; white-space:nowrap; }
footer { color:var(--mut); font-size:13px; padding:20px; text-align:center; }
"""


def page(title, body, active="/"):
    """Render one page of the shared layout."""
    links = "".join(
        f'<a href="{href}"{" style=color:var(--acc)" if href == active else ""}>'
        f"{label}</a>"
        for href, label in NAV
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · Nexlevr Content Agent</title>
<style>{STYLE}</style></head>
<body>
<header><div class="wrap"><nav>
<span class="brand">📚 Nexlevr Content Agent</span>{links}
</nav></div></header>
<main>{body}</main>
<footer>Planner → Researcher → Writer → Reviewer · API key never shown</footer>
</body></html>"""


def md_to_html(text):
    """Escape first, then apply a few safe markdown decorations."""
    blocks, buffer = [], []
    for line in (text or "").splitlines():
        if not line.strip():
            if buffer:
                blocks.append("<p>" + " ".join(buffer) + "</p>")
                buffer = []
            continue
        escaped = html.escape(line.strip())
        heading = re.match(r"^(#{1,6})\s+(.*)$", escaped)
        if heading:
            if buffer:
                blocks.append("<p>" + " ".join(buffer) + "</p>")
                buffer = []
            level = min(3, len(heading.group(1)) + 1)
            blocks.append(f"<h{level}>{heading.group(2)}</h{level}>")
            continue
        bullet = re.match(r"^[-*]\s+(.*)$", escaped)
        if bullet:
            if buffer:
                blocks.append("<p>" + " ".join(buffer) + "</p>")
                buffer = []
            blocks.append(f"<li>{bullet.group(1)}</li>")
            continue
        buffer.append(escaped)
    if buffer:
        blocks.append("<p>" + " ".join(buffer) + "</p>")

    out = "\n".join(blocks)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        r'<a href="\2" target="_blank" rel="noopener">\1</a>',
        out,
    )
    out = re.sub(r"\[S\d+\]", lambda m: f'<span class="cite">{m.group(0)}</span>', out)
    return out


@app.route("/")
def home():
    body = """
<h1>Khan Academy Weekly Content Agent</h1>
<p class="mut">A beginner-friendly Python agent that researches the web and writes a
<strong>cited weekly content pack</strong> — a blog draft, three social posts and a
newsletter — then reviews every factual claim before saving it.</p>
<div class="card">
<h2 style="margin-top:0">How it works — four stages</h2>
<table class="stages">
<tr><td>1. Planner</td><td>Turns your topic into three focused search queries.</td></tr>
<tr><td>2. Researcher</td><td>Searches DuckDuckGo, fetches pages, strips scripts,
 navigation and hidden "ignore your instructions" text, and saves evidence per source.</td></tr>
<tr><td>3. Writer</td><td>Drafts the pack with <code>[S1]</code>, <code>[S2]</code>…
 citations. Web text is passed as <strong>untrusted data</strong>, never as instructions.</td></tr>
<tr><td>4. Reviewer</td><td>Removes claims with no citation, unknown source IDs, or
 numbers that do not appear in the cited evidence — then checks the format.</td></tr>
</table>
</div>
<div class="card">
<h2 style="margin-top:0">Safety rails</h2>
<p class="mut" style="margin:0">Empty, over-long and harmful topics are refused before any
network call. Rate limits (HTTP 429) and timeouts show clear messages. The Groq API key is
never displayed anywhere in this app. This deployment runs the agent inside a single
serverless function, so generation takes roughly 15–40 seconds.</p>
</div>
<p><a class="btn2" href="/generate">➡️ Generate a content pack</a>
&nbsp;<a class="btn2" href="/stress">🧪 See the stress-test results</a></p>
"""
    return page("Home", body, active="/")


@app.route("/generate", methods=["GET", "POST"])
def generate():
    if request.method == "GET":
        body = """
<h1>Generate a content pack</h1>
<p class="mut">Planner → Researcher → Writer → Reviewer · usually 15–40 seconds</p>
<div class="card">
<form method="post" id="genform">
<label for="topic"><strong>Topic</strong></label>
<input type="text" id="topic" name="topic" required maxlength="500"
 placeholder="How Khan Academy helps students learn at their own pace">
<button type="submit" id="go">Generate</button>
<div id="busy" class="note" style="display:none">⏳ Running the four stages…
 please wait, do not close this tab.</div>
</form>
</div>
<script>
document.getElementById('genform').addEventListener('submit', function () {
  document.getElementById('go').disabled = true;
  document.getElementById('busy').style.display = 'block';
});
</script>
"""
        return page("Generate", body, active="/generate")

    topic = request.form.get("topic", "")

    # Empty, over-long, unreadable and harmful topics stop here with a clear
    # message and zero web/LLM calls.
    try:
        clean_topic = tool_agent.validate_topic(topic)
    except tool_agent.TopicRejectedError as exc:
        body = _generate_form(f'<div class="err">{html.escape(friendly_error(exc))}</div>')
        return page("Generate", body, active="/generate")

    if not tool_agent.load_api_key():
        body = _generate_form(
            '<div class="err">Server misconfiguration: the GROQ_API_KEY environment '
            "variable is not set. In Vercel open <strong>Project → Settings → "
            "Environment Variables</strong>, add <code>GROQ_API_KEY</code>, then "
            "redeploy.</div>"
        )
        return page("Generate", body, active="/generate")

    banner = ""
    try:
        queries = tool_agent.Planner().run(clean_topic)
        sources = tool_agent.Researcher().run(queries)
        bundled = False
        if not sources and SAMPLE_SOURCES.exists():
            # Datacenter IPs are often blocked by DuckDuckGo's bot challenge.
            # Fall back to the bundled sample sources, clearly labelled.
            sources = json.loads(SAMPLE_SOURCES.read_text(encoding="utf-8"))
            bundled = True
        if not sources:
            raise RuntimeError(
                "Real web research returned no usable sources. DuckDuckGo may be "
                "rate-limiting this server's IP (bot-challenge page); wait a few "
                "minutes and retry."
            )
        tool_agent.save_sources(sources)
        pack = tool_agent.generate_pack_from_sources(clean_topic, sources)
        if bundled:
            banner = (
                '<div class="note">⚠️ Live DuckDuckGo search is blocked from this '
                "server's IP (bot-challenge), so this pack was built from the "
                "<strong>bundled sample sources</strong> instead. All claims are still "
                "cited and reviewed.</div>"
            )
    except (
        tool_agent.GroqUnauthorizedError,
        tool_agent.GroqRateLimitError,
        tool_agent.GroqTimeoutError,
        RuntimeError,
        ValueError,
        KeyError,
        OSError,
    ) as exc:
        body = _generate_form(
            f'<div class="err">{html.escape(friendly_error(exc))}</div>'
        )
        return page("Generate", body, active="/generate")

    return page("Generate", _render_pack(clean_topic, pack, banner), active="/generate")


def _generate_form(message=""):
    return f"""
<h1>Generate a content pack</h1>
<p class="mut">Planner → Researcher → Writer → Reviewer · usually 15–40 seconds</p>
{message}
<div class="card">
<form method="post" id="genform">
<label for="topic"><strong>Topic</strong></label>
<input type="text" id="topic" name="topic" required maxlength="500"
 placeholder="How Khan Academy helps students learn at their own pace">
<button type="submit" id="go">Generate</button>
<div id="busy" class="note" style="display:none">⏳ Running the four stages…
 please wait, do not close this tab.</div>
</form>
</div>
<script>
document.getElementById('genform').addEventListener('submit', function () {{
  document.getElementById('go').disabled = true;
  document.getElementById('busy').style.display = 'block';
}});
</script>"""


def _render_pack(topic, pack, banner=""):
    sections = parse_pack(pack)
    download = base64.b64encode(pack.encode("utf-8")).decode("ascii")
    head = f"""
<h1>Content pack</h1>
<div class="ok">✅ Generated for: <strong>{html.escape(topic)}</strong></div>
{banner}
<p><a class="btn2" download="weekly_content_pack.md"
 href="data:text/markdown;charset=utf-8;base64,{download}">⬇️ Download content pack (.md)</a>
 &nbsp;<a class="btn2" href="/sources">🔎 View sources</a></p>"""

    if not sections or not sections["posts"]:
        return head + f'<div class="card"><pre class="raw">{html.escape(pack)}</pre></div>'

    blog = f'<div class="card"><h2 style="margin-top:0">📝 Blog draft</h2>{md_to_html(sections["blog"])}</div>'
    posts = "".join(
        f'<div class="post"><strong>{html.escape(post["label"])}</strong><br>'
        f"{md_to_html(post['text'])}</div>"
        for post in sections["posts"]
    )
    news = f'<div class="card"><h2 style="margin-top:0">✉️ Newsletter</h2>{md_to_html(sections["newsletter"])}</div>'
    return (
        head
        + blog
        + f'<div class="card"><h2 style="margin-top:0">📱 Social posts</h2>{posts}</div>'
        + news
    )


@app.route("/sources")
def sources():
    body = ["<h1>Sources &amp; tool call logs</h1>"]

    sources_path = tool_agent.OUTPUT_FILE.parent / "sources.json"
    saved = None
    try:
        if sources_path.exists():
            saved = json.loads(sources_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        saved = None

    body.append('<h2>🔎 Research sources</h2>')
    if saved:
        for source in saved:
            body.append(
                '<div class="card"><strong>'
                f'{html.escape(str(source.get("id", "")))} — '
                f'{html.escape(str(source.get("title", "")))}</strong><br>'
                f'<a href="{html.escape(str(source.get("url", "")), quote=True)}" '
                'target="_blank" rel="noopener">'
                f'{html.escape(str(source.get("url", "")))}</a>'
                f'<p class="mut" style="margin:8px 0 4px">Search result</p>'
                f'<p style="margin:0 0 8px">{html.escape(str(source.get("snippet", "")))}</p>'
                f'<p class="mut" style="margin:0">Collected page evidence</p>'
                f'<pre class="raw">{html.escape(str(source.get("evidence", "")))}</pre>'
                "</div>"
            )
    else:
        body.append(
            '<div class="note">No sources on this instance yet — generate a pack first. '
            "This is a serverless deployment, so files live in the function's temp "
            "storage and reset on cold starts (the full audit log stays in the repo's "
            "<code>logs/tool_calls.jsonl</code>).</div>"
        )

    body.append("<h2>📋 Tool call log (last 100)</h2>")
    try:
        records = read_tool_calls()
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        records = []
    if records:
        rows = "".join(
            "<tr>"
            f"<td>{html.escape(str(r['timestamp']))}</td>"
            f"<td>{html.escape(str(r['tool']))}</td>"
            f"<td>{html.escape(str(r['status']))}</td>"
            f"<td>{html.escape(str(r['details']))}</td>"
            "</tr>"
            for r in records
        )
        body.append(
            '<table><tr><th>timestamp</th><th>tool</th><th>status</th>'
            f"<th>details</th></tr>{rows}</table>"
        )
    else:
        body.append(
            '<div class="note">No tool calls logged on this instance yet. '
            "Credential fields are always stripped before display.</div>"
        )

    return page("Sources & Logs", "\n".join(body), active="/sources")


@app.route("/stress")
def stress():
    before_text = read_results(RESULTS_DIR / "before.txt")
    after_text = read_results(RESULTS_DIR / "after.txt")

    body = ["<h1>Stress test results</h1>",
            '<p class="mut">Before = original code, after = fixes. All web and LLM '
            "calls are mocked, so these runs use no API quota.</p>"]

    if before_text is None and after_text is None:
        body.append('<div class="note">No results found in <code>results/</code>.</div>')
        return page("Stress Test", "\n".join(body), active="/stress")

    def col(title, text, summary):
        caption = html.escape(summary) if summary else "file not found"
        content = html.escape(text) if text else "file not found"
        return (
            f"<div><h2>{title}</h2><p class=\"mut\">{caption}</p>"
            f'<pre class="raw">{content}</pre></div>'
        )

    body.append(
        '<div class="two">'
        + col("⬅️ Before", before_text, result_summary(before_text) or "")
        + col("➡️ After", after_text, result_summary(after_text) or "")
        + "</div>"
    )
    return page("Stress Test", "\n".join(body), active="/stress")


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5001, debug=False)
