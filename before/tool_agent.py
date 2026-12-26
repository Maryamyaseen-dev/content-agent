"""
Nexlevr Quest 1: a researched, cited weekly content pack for Khan Academy.

The four stages are deliberately small and readable:
Planner -> Researcher -> Writer -> Reviewer.
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote_plus

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"
LOG_FILE = LOG_DIR / "tool_calls.jsonl"
OUTPUT_FILE = BASE_DIR / "output" / "weekly_content_pack.md"
MAX_REVISIONS = 2


class GroqUnauthorizedError(RuntimeError):
    pass


def log_tool_call(tool, status, details=None):
    """Append one JSON line. API keys and response bodies are never logged."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    safe_details = dict(details or {})
    for key in ("api_key", "authorization", "key", "headers"):
        safe_details.pop(key, None)
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "tool": tool,
        "status": status,
        "details": safe_details,
    }
    with open(LOG_FILE, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


class Planner:
    def run(self, topic):
        queries = [
            f"{topic} Khan Academy",
            "Khan Academy personalized learning mastery system",
            "Khan Academy official impact students",
        ]
        log_tool_call("planner.run", "ok", {"topic": topic, "query_count": len(queries)})
        return queries


class Researcher:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = (
            "NexlevrQuest1/1.0 (beginner educational content agent)"
        )

    def search(self, query):
        url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query)
        response = self.session.get(url, timeout=20)
        log_tool_call(
            "researcher.search",
            "ok" if response.ok else "error",
            {"query": query, "url": url, "http_status": response.status_code},
        )
        response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        results = []
        for block in soup.select(".result"):
            title_tag = block.select_one(".result__a")
            snippet_tag = block.select_one(".result__snippet")
            if not title_tag:
                continue
            href = title_tag.get("href", "")
            if href.startswith("//duckduckgo.com/l/?"):
                match = re.search(r"[?&]uddg=([^&]+)", href)
                if match:
                    from urllib.parse import unquote
                    href = unquote(match.group(1))
            if href.startswith("http"):
                results.append({
                    "title": title_tag.get_text(" ", strip=True),
                    "url": href,
                    "snippet": snippet_tag.get_text(" ", strip=True) if snippet_tag else "",
                })
            if len(results) >= 4:
                break
        return results

    def fetch_evidence(self, result):
        try:
            response = self.session.get(result["url"], timeout=20)
            log_tool_call(
                "researcher.fetch",
                "ok" if response.ok else "error",
                {"url": result["url"], "http_status": response.status_code},
            )
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            for tag in soup(["script", "style", "nav", "footer", "header"]):
                tag.decompose()
            text = re.sub(r"\s+", " ", soup.get_text(" ", strip=True))
            evidence = text[:1800] or result["snippet"]
        except requests.RequestException as exc:
            evidence = result["snippet"]
            log_tool_call(
                "researcher.fetch",
                "error",
                {"url": result["url"], "error": exc.__class__.__name__},
            )
        return evidence

    def run(self, queries):
        sources = []
        seen_urls = set()
        for query in queries:
            for result in self.search(query):
                if result["url"] in seen_urls:
                    continue
                seen_urls.add(result["url"])
                evidence = self.fetch_evidence(result)
                source_id = f"S{len(sources) + 1}"
                sources.append({
                    "id": source_id,
                    "title": result["title"],
                    "url": result["url"],
                    "snippet": result["snippet"],
                    "evidence": evidence,
                })
                if len(sources) >= 8:
                    break
            if len(sources) >= 8:
                break
        return sources


class GroqClient:
    def __init__(self, api_key):
        self.api_key = api_key
        self.url = "https://api.groq.com/openai/v1/chat/completions"
        # This production model is listed for Groq's developer plan.
        self.model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

    def chat(self, system_prompt, user_prompt):
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.3,
        }
        response = requests.post(
            self.url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=60,
        )
        if response.status_code == 401:
            log_tool_call(
                "groq.chat",
                "unauthorized",
                {"http_status": 401, "model": self.model},
            )
            raise GroqUnauthorizedError(
                "Groq API returned 401 Unauthorized. Stop and check GROQ_API_KEY."
            )
        if response.status_code == 404:
            log_tool_call(
                "groq.chat",
                "not_found",
                {"http_status": 404, "model": self.model},
            )
            raise RuntimeError(
                f"Groq returned HTTP 404 for model '{self.model}'. The chat endpoint "
                "is valid; check that GROQ_MODEL exactly matches a model enabled "
                "for your Groq account. Remove GROQ_MODEL from .env to use the "
                "project's default model."
            )
        log_tool_call(
            "groq.chat",
            "ok" if response.ok else "error",
            {"http_status": response.status_code, "model": self.model},
        )
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]


class Writer:
    def __init__(self, groq):
        self.groq = groq

    def make_pack(self, topic, sources, revision_notes=None):
        source_text = "\n".join(
            f"[{s['id']}] {s['title']} - {s['url']}\nEvidence: {s['evidence'][:1200]}"
            for s in sources
        )
        notes = revision_notes or "No revision notes."
        system_prompt = (
            "You are a careful Khan Academy content writer. "
            "Use only the supplied sources. Put a source citation such as [S1] "
            "after every factual claim. Do not invent facts or dates."
        )
        user_prompt = (
            f"Topic: {topic}\n\nSources:\n{source_text}\n\n"
            "Create a weekly content pack with exactly these four sections:\n"
            "## BLOG DRAFT\n## THREE SOCIAL POSTS\n## NEWSLETTER\n\n"
            "Write a substantial blog draft, then exactly three concise social "
            "posts on separate lines labeled exactly `Post 1:`, `Post 2:`, and "
            "`Post 3:`, and finish with a useful newsletter. Include actual "
            "written content in every section. Every factual claim needs [S#]. "
            "Keep opinions and recommendations clearly separated from facts.\n\n"
            f"Reviewer notes: {notes}"
        )
        draft = self.groq.chat(system_prompt, user_prompt)
        log_tool_call(
            "writer.generate",
            "ok" if draft and draft.strip() else "empty",
            {"character_count": len(draft or "")},
        )
        return draft

    @staticmethod
    def validate_pack(text):
        """Check required content sections without deciding whether claims are true."""
        if not text or not text.strip():
            problems = ["Writer returned an empty response."]
            log_tool_call(
                "writer.validate",
                "invalid",
                {
                    "character_count": len(text or ""),
                    "issue_count": len(problems),
                    "issues": problems,
                },
            )
            return problems

        heading_pattern = re.compile(
            r"(?im)^\s{0,3}#{0,6}\s*(?:\d+[.)]\s*)?"
            r"(BLOG DRAFT|THREE SOCIAL POSTS|SOCIAL POSTS|NEWSLETTER)\s*:?\s*$"
        )
        headings = list(heading_pattern.finditer(text))
        heading_map = {}
        for match in headings:
            name = match.group(1).upper()
            if name == "SOCIAL POSTS":
                name = "THREE SOCIAL POSTS"
            heading_map.setdefault(name, match)

        missing = [
            name for name in ("BLOG DRAFT", "THREE SOCIAL POSTS", "NEWSLETTER")
            if name not in heading_map
        ]
        problems = [f"Missing required section: {name}." for name in missing]
        if missing:
            log_tool_call(
                "writer.validate",
                "invalid",
                {
                    "character_count": len(text),
                    "issue_count": len(problems),
                    "issues": problems,
                },
            )
            return problems

        ordered = [heading_map[name].start() for name in (
            "BLOG DRAFT", "THREE SOCIAL POSTS", "NEWSLETTER"
        )]
        if ordered != sorted(ordered):
            problems.append("Put the blog, social posts, and newsletter in that order.")

        blog_start = heading_map["BLOG DRAFT"].end()
        social_start = heading_map["THREE SOCIAL POSTS"].start()
        blog_text = text[blog_start:social_start].strip()
        if len(re.sub(r"\[[^]]+\]", "", blog_text).strip()) < 80:
            problems.append("The blog draft section has no substantial body text.")

        social_start = heading_map["THREE SOCIAL POSTS"].end()
        newsletter_start = heading_map["NEWSLETTER"].start()
        social_text = text[social_start:newsletter_start]
        post_matches = list(re.finditer(
            r"(?im)^\s*(?:[-*]\s*)?(?:\*\*)?Post\s+([1-3])\s*:"
            r"(?:\*\*)?\s*",
            social_text,
        ))
        post_numbers = [match.group(1) for match in post_matches]
        if post_numbers != ["1", "2", "3"]:
            problems.append("Include exactly Post 1, Post 2, and Post 3.")
        else:
            for index, match in enumerate(post_matches):
                end = post_matches[index + 1].start() if index < 2 else len(social_text)
                post_body = social_text[match.end():end]
                if len(re.sub(r"\[[^]]+\]", "", post_body).strip()) < 20:
                    problems.append(f"Post {index + 1} has no meaningful body text.")

        newsletter_start = heading_map["NEWSLETTER"].end()
        newsletter_text = text[newsletter_start:].split("## Sources", 1)[0].strip()
        if len(re.sub(r"\[[^]]+\]", "", newsletter_text).strip()) < 40:
            problems.append("The newsletter section has no meaningful body text.")

        log_tool_call(
            "writer.validate",
            "invalid" if problems else "ok",
            {
                "character_count": len(text),
                "issue_count": len(problems),
                "issues": problems,
            },
        )
        return problems


def words(text):
    return set(re.findall(r"[a-z0-9]+", text.lower())) - {
        "the", "and", "for", "with", "that", "from", "this", "are", "was",
        "has", "have", "of", "to", "in", "a", "an", "is", "on",
    }


def split_sentences(text):
    pieces = re.split(r"(?<=[.!?])\s+|\n+", text)
    return [piece.strip() for piece in pieces if piece.strip()]


class Reviewer:
    """Rules catch missing IDs and weak source support before final output."""

    def __init__(self, sources):
        self.sources = {source["id"]: source for source in sources}

    def review(self, text):
        issues = []
        kept = []
        for sentence in split_sentences(text):
            if len(sentence) < 20 or sentence.startswith("#"):
                kept.append(sentence)
                continue

            claim_text = re.sub(
                r"^\s*(?:[-*]\s*)?Post\s+\d+\s*:\s*",
                "",
                sentence,
                flags=re.IGNORECASE,
            )
            ids = re.findall(r"\[S(\d+)\]", claim_text)
            numbers = re.findall(r"\b\d+(?:\.\d+)?%?\b", claim_text)
            if not ids:
                if re.search(r"\b(million|billion|percent|students|years|teachers|schools|studies)\b",
                             claim_text, re.I) or numbers:
                    issues.append({"sentence": sentence, "reason": "missing source citation"})
                    continue
                kept.append(sentence)
                continue

            unsupported = False
            reasons = []
            claim_words = words(claim_text)
            for source_number in ids:
                source_id = f"S{source_number}"
                source = self.sources.get(source_id)
                if not source:
                    unsupported = True
                    reasons.append(f"wrong or unknown source: {source_id}")
                    continue

                evidence_words = words(source["evidence"][:1800])
                overlap = len(claim_words & evidence_words)
                evidence_numbers = set(re.findall(r"\b\d+(?:\.\d+)?%?\b", source["evidence"]))
                claim_numbers = set(numbers)
                if claim_numbers and claim_numbers.isdisjoint(evidence_numbers):
                    unsupported = True
                    reasons.append(f"{source_id} has no matching numeric evidence")
                elif overlap < 2:
                    unsupported = True
                    reasons.append(f"{source_id} does not support this claim")

            if unsupported:
                issues.append({"sentence": sentence, "reason": "; ".join(reasons)})
                continue
            kept.append(sentence)

        log_tool_call(
            "reviewer.review",
            "issues_found" if issues else "ok",
            {
                "issue_count": len(issues),
                "removed_claim_count": len(issues),
                "reason_counts": {
                    reason: sum(issue["reason"] == reason for issue in issues)
                    for reason in {issue["reason"] for issue in issues}
                },
            },
        )
        return "\n\n".join(kept), issues


def load_api_key():
    load_dotenv(BASE_DIR / ".env")
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return None
    return key.strip()


def save_sources(sources):
    folder = BASE_DIR / "output"
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "sources.json", "w", encoding="utf-8") as handle:
        json.dump(sources, handle, indent=2, ensure_ascii=False)
    log_tool_call("researcher.save_sources", "ok", {"source_count": len(sources)})


def append_source_list(text, sources):
    lines = ["", "## Sources"]
    for source in sources:
        lines.append(f"- {source['id']}: [{source['title']}]({source['url']})")
    return text + "\n".join(lines) + "\n"


def generate_pack_from_sources(topic, sources):
    if not sources:
        raise RuntimeError("Cannot write a content pack without researched sources.")
    log_tool_call(
        "content_pack.generate",
        "started",
        {"topic": topic, "source_count": len(sources)},
    )

    api_key = load_api_key()
    if not api_key:
        raise RuntimeError(
            "GROQ_API_KEY is missing. Add it to .env; the key was not printed or logged."
        )

    groq = GroqClient(api_key)
    writer = Writer(groq)
    reviewer = Reviewer(sources)

    draft = writer.make_pack(topic, sources)
    revision_notes = "No revision notes."
    final_text = ""
    for revision in range(MAX_REVISIONS + 1):
        final_text, claim_issues = reviewer.review(draft)
        format_issues = writer.validate_pack(final_text)
        if not claim_issues and not format_issues:
            break
        if revision >= MAX_REVISIONS:
            break
        notes = [
            issue["reason"] for issue in claim_issues[:10]
        ] + format_issues
        revision_notes = "; ".join(notes)
        draft = writer.make_pack(topic, sources, revision_notes)

    remaining_format_issues = writer.validate_pack(final_text)
    if remaining_format_issues:
        raise RuntimeError(
            "Writer did not produce a complete content pack after "
            f"{MAX_REVISIONS} revisions: {' '.join(remaining_format_issues)}"
        )

    final_text = append_source_list(final_text, sources)
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(final_text, encoding="utf-8")
    log_tool_call("output.save", "ok", {"path": str(OUTPUT_FILE)})
    print(f"Weekly content pack written to {OUTPUT_FILE}")
    print(f"Sources saved to {OUTPUT_FILE.parent / 'sources.json'}")
    return final_text


def run(topic):
    planner = Planner()
    queries = planner.run(topic)
    sources = Researcher().run(queries)
    if not sources:
        raise RuntimeError("Real web research returned no usable sources.")
    save_sources(sources)
    return generate_pack_from_sources(topic, sources)


def main():
    parser = argparse.ArgumentParser(description="Create a researched Khan Academy content pack")
    parser.add_argument(
        "--topic",
        default="How Khan Academy helps students learn at their own pace",
    )
    args = parser.parse_args()
    try:
        run(args.topic)
    except GroqUnauthorizedError as exc:
        print(f"STOP: {exc}", file=sys.stderr)
        return 2
    except (requests.RequestException, RuntimeError, ValueError, KeyError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
