"""Live run: generate a pack from the REAL sources saved by the earlier live
research, using the REAL Groq API. Skips re-searching because DuckDuckGo is
currently rate-limiting this machine. Prints only content stats - never keys.

Usage:
  python live_pack_run.py               # live Groq generation (uses quota)
  python live_pack_run.py --stats-only  # inspect the saved pack (no quota)
"""
import json
import sys
from pathlib import Path

import tool_agent

# Windows consoles default to cp1252, which cannot encode the emoji and
# typographic characters the model produces.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

stats_only = "--stats-only" in sys.argv

if stats_only:
    pack = tool_agent.OUTPUT_FILE.read_text(encoding="utf-8")
    print("mode: stats-only (no LLM calls)")
else:
    sources = json.loads(
        (Path("output") / "sources.json").read_text(encoding="utf-8")
    )
    print("real sources loaded:", len(sources))
    for s in sources[:3]:
        print("  " + s["id"] + ": " + s["title"][:60])

    topic = "How Khan Academy helps students learn at their own pace"
    pack = tool_agent.generate_pack_from_sources(topic, sources)

print("pack length:", len(pack), "chars")
for heading in ("## BLOG DRAFT", "## THREE SOCIAL POSTS", "## NEWSLETTER",
                "## Sources"):
    state = "present" if heading in pack else "MISSING"
    print("  " + heading + ": " + state)
posts = [line for line in pack.splitlines() if line.startswith("Post ")]
print("social posts found:", len(posts))
for post in posts:
    print("  " + post[:70])
print("--- first 400 chars ---")
print(pack[:400])
