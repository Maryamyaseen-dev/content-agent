"""Shared helpers for the Streamlit frontend (app.py) and the lightweight
Vercel serverless frontend (server.py).

Keeping these here means the serverless build never has to import Streamlit,
while both frontends show identical, key-safe error messages."""

import json
import re
from pathlib import Path

import requests

from tool_agent import (
    LOG_FILE,
    GroqRateLimitError,
    GroqTimeoutError,
    GroqUnauthorizedError,
    TopicRejectedError,
)

# Only non-secret operational metadata is ever shown or logged.
LOG_DETAILS_TO_SHOW = {
    "topic",
    "query_count",
    "query",
    "url",
    "http_status",
    "error",
    "source_count",
    "engine",
    "result_count",
    "model",
    "issue_count",
    "path",
}

# Anything that looks like a credential must never reach the UI or a log.
SECRET_PATTERN = re.compile(r"(gsk_[A-Za-z0-9]+|Bearer\s+[A-Za-z0-9._\-]+)")


def scrub_secrets(text):
    """Replace credential-looking strings with a redaction marker."""
    return SECRET_PATTERN.sub("[REDACTED]", text)


def friendly_error(exc):
    """One short, human-readable message. Never contains an API key."""
    if isinstance(exc, TopicRejectedError):
        return str(exc)
    if isinstance(exc, GroqUnauthorizedError):
        return f"Stopped: {exc}"
    if isinstance(exc, (GroqRateLimitError, GroqTimeoutError)):
        return str(exc)
    if isinstance(exc, requests.Timeout):
        return "The request timed out. Wait a moment and try again."
    if isinstance(exc, requests.ConnectionError):
        return "Could not reach Groq. Check the internet connection and retry."
    if isinstance(exc, requests.HTTPError):
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status:
            return f"The service returned HTTP {status}. Try again later."
        return "A web request failed. Try again later."
    return scrub_secrets(str(exc))


def read_tool_calls(path=None):
    """Read logs while exposing only non-secret operational metadata.

    ``path`` defaults to tool_agent's LOG_FILE; the Streamlit frontend passes
    its own module-level LOG_FILE so tests can patch it.
    """
    log_file = LOG_FILE if path is None else Path(path)
    if not log_file.exists():
        return []

    records = []
    with log_file.open(encoding="utf-8") as handle:
        for line in handle:
            entry = json.loads(line)
            details = entry.get("details", {})
            safe_details = {
                key: value
                for key, value in details.items()
                if key in LOG_DETAILS_TO_SHOW
            }
            records.append({
                "timestamp": entry.get("timestamp", ""),
                "tool": entry.get("tool", ""),
                "status": entry.get("status", ""),
                "details": scrub_secrets(
                    json.dumps(safe_details, ensure_ascii=False)
                ),
            })
    return records[-100:]


PACK_SECTION_PATTERN = re.compile(
    r"(?ims)^\s*#{0,6}\s*BLOG DRAFT\s*:?\s*$"
    r"(.*?)"
    r"^\s*#{0,6}\s*THREE SOCIAL POSTS\s*:?\s*$"
    r"(.*?)"
    r"^\s*#{0,6}\s*NEWSLETTER\s*:?\s*$"
    r"(.*?)"
    r"(?:^\s*##\s*Sources\s*$|\Z)"
)

POST_LABEL_PATTERN = re.compile(
    r"(?im)^\s*(?:[-*]\s*)?(?:\*\*)?Post\s+([1-3])\s*:(?:\*\*)?\s*"
)


def parse_pack(text):
    """Split the final markdown into blog, three social posts, newsletter.

    Returns a dict, or None when the pack does not have the expected shape
    (the caller then falls back to showing the raw markdown).
    """
    match = PACK_SECTION_PATTERN.search(text or "")
    if not match:
        return None

    blog, social_block, newsletter = match.group(1), match.group(2), match.group(3)
    label_matches = list(POST_LABEL_PATTERN.finditer(social_block))
    posts = []
    for index, label_match in enumerate(label_matches):
        end = (
            label_matches[index + 1].start()
            if index + 1 < len(label_matches)
            else len(social_block)
        )
        posts.append({
            "label": f"Post {label_match.group(1)}",
            "text": social_block[label_match.end():end].strip(),
        })

    return {
        "blog": blog.strip(),
        "posts": posts,
        "newsletter": newsletter.strip(),
    }


def result_summary(text):
    """Extract the real test totals from a captured unittest run."""
    if not text:
        return None
    ran = re.search(r"Ran (\d+) tests?", text)
    if not ran:
        return None
    if re.search(r"(?m)^OK\s*$", text):
        verdict = "all passed"
    else:
        failed = re.search(r"FAILED \(([^)]*)\)", text)
        verdict = failed.group(1) if failed else "failed"
    return f"{ran.group(1)} tests — {verdict}"


def read_results(path):
    """Read a captured results file, or return None when it is missing."""
    try:
        if path.exists():
            return path.read_text(encoding="utf-8")
    except OSError:
        return None
    return None
