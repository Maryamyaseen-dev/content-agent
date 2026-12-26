"""Streamlit web app for the Nexlevr Khan Academy content agent.

Pages:
  Home        - what the project does and the four-stage flow
  Generate    - topic input, stage-by-stage progress, blog / social posts /
                newsletter, download button
  Sources     - research sources and the tool-call audit log
  Stress Test - results/before.txt and results/after.txt side by side

The API key is never read into, displayed by, or logged from this file:
only tool_agent.load_api_key() (called inside generation) touches .env, and
every message that reaches the UI passes through friendly_error/scrub_secrets.
"""

import json
from pathlib import Path

import requests
import streamlit as st

from tool_agent import (
    LOG_FILE,  # used by the original test suite (patch("app.LOG_FILE", ...))
    OUTPUT_FILE,
    GroqRateLimitError,
    GroqTimeoutError,
    GroqUnauthorizedError,
    Planner,
    Researcher,
    TopicRejectedError,
    generate_pack_from_sources,
    save_sources,
    validate_topic,
)

# Shared, key-safe helpers live in webcommon so the Vercel serverless app
# (server.py) can reuse them without importing Streamlit. They are re-exported
# here because the original test suite imports them from this module.
from webcommon import (  # noqa: F401
    LOG_DETAILS_TO_SHOW,
    PACK_SECTION_PATTERN,
    POST_LABEL_PATTERN,
    SECRET_PATTERN,
    friendly_error,
    parse_pack,
    read_results,
    result_summary,
    scrub_secrets,
)
from webcommon import read_tool_calls as _shared_read_tool_calls


def read_tool_calls():
    """Log view reads this module's LOG_FILE (patchable by the test suite)."""
    return _shared_read_tool_calls(LOG_FILE)

# Vercel entrypoint: exposes the Flask app used by the serverless deployment.
# Streamlit and the test suite simply ignore this name.
from server import app  # noqa: F401


def show_sources():
    sources_path = OUTPUT_FILE.parent / "sources.json"
    if not sources_path.exists():
        st.info("Generate a content pack to collect and display sources.")
        return

    with sources_path.open(encoding="utf-8") as handle:
        sources = json.load(handle)

    if not sources:
        st.info("No sources are saved yet.")
        return

    for source in sources:
        with st.expander(f"{source['id']} — {source['title']}"):
            st.write(source["url"])
            st.caption("Search result")
            st.write(source.get("snippet", ""))
            st.caption("Collected page evidence")
            st.text(source.get("evidence", ""))


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def home_page():
    st.title("Khan Academy Weekly Content Agent")
    st.markdown(
        "A beginner-friendly Python agent that researches the web and writes "
        "a **cited weekly content pack** — a blog draft, three social posts "
        "and a newsletter — then reviews every factual claim before saving it."
    )

    st.subheader("How it works — four stages")
    st.code(
        "Planner -> Researcher -> Writer -> Reviewer -> weekly_content_pack.md\n"
        "             |              |\n"
        "             v              v\n"
        "        sources.json   Groq API\n"
        "             |\n"
        "             v\n"
        "    logs/tool_calls.jsonl",
        language=None,
    )

    st.markdown(
        """
        | Stage | What it does |
        |---|---|
        | **Planner** | Turns your topic into focused search queries. |
        | **Researcher** | Searches DuckDuckGo, fetches pages, strips scripts, navigation and **hidden "ignore your instructions" text**, and saves evidence per source. |
        | **Writer** | Drafts the pack with `[S1]`, `[S2]`… citations. Web text is passed as **untrusted data**, never as instructions. |
        | **Reviewer** | Removes claims with no citation, unknown source IDs, or numbers that do not appear in the cited evidence — then checks the format. |
        """
    )

    st.info(
        "Use the **Generate** page to create a pack, **Sources & Logs** to "
        "inspect research and every tool call, and **Stress Test** to compare "
        "the before/after test runs."
    )

    st.caption(
        "Safety: empty, over-long and harmful topics are refused before any "
        "network call. Rate limits (HTTP 429) and timeouts show clear "
        "messages. The Groq API key is never displayed anywhere in this app."
    )


def generate_page():
    st.title("Generate a content pack")
    st.caption("Planner → Researcher → Writer → Reviewer")

    with st.form("content_pack_form"):
        topic = st.text_input(
            "Topic",
            value="",
            placeholder="How Khan Academy helps students learn at their own pace",
            help="The subject for the blog, social posts and newsletter "
                 "(1–500 characters).",
        )
        generate_clicked = st.form_submit_button("Generate", type="primary")

    if generate_clicked:
        try:
            # Empty, over-long, unreadable and harmful topics stop here with
            # a clear message and zero web/LLM calls.
            clean_topic = validate_topic(topic)
        except TopicRejectedError as exc:
            st.error(friendly_error(exc))
        else:
            try:
                with st.status(
                    "Generating content pack...", expanded=True
                ) as status:
                    st.write("1/4 Planner — building search queries")
                    queries = Planner().run(clean_topic)

                    st.write("2/4 Researcher — searching and fetching sources")
                    sources = Researcher().run(queries)
                    if not sources:
                        raise RuntimeError(
                            "Real web research returned no usable sources. "
                            "DuckDuckGo may be rate-limiting this machine "
                            "(bot-challenge page); wait a few minutes and retry."
                        )
                    save_sources(sources)

                    st.write(
                        "3/4 + 4/4 Writer & Reviewer — drafting, citing, checking"
                    )
                    pack_text = generate_pack_from_sources(clean_topic, sources)
                    status.update(
                        label="Content pack ready", state="complete",
                        expanded=False,
                    )

                st.session_state["pack_text"] = pack_text
                st.session_state["pack_ready"] = True
                st.success("Content pack generated.")
            except GroqUnauthorizedError as exc:
                st.session_state["pack_ready"] = False
                st.error(friendly_error(exc))
            except (
                requests.RequestException,
                OSError,
                RuntimeError,
                ValueError,
                KeyError,
            ) as exc:
                st.session_state["pack_ready"] = False
                st.error(friendly_error(exc))

    pack_text = st.session_state.get("pack_text")
    if not pack_text and OUTPUT_FILE.exists():
        pack_text = OUTPUT_FILE.read_text(encoding="utf-8")

    if pack_text:
        st.subheader("Content pack")
        sections = parse_pack(pack_text)
        if sections and sections["posts"]:
            tab_blog, tab_social, tab_news = st.tabs(
                ["📝 Blog draft", "📱 Social posts", "✉️ Newsletter"]
            )
            with tab_blog:
                st.markdown(sections["blog"])
            with tab_social:
                for post in sections["posts"]:
                    st.markdown(f"**{post['label']}**")
                    st.markdown(post["text"])
                    st.divider()
            with tab_news:
                st.markdown(sections["newsletter"])
        else:
            st.markdown(pack_text)

        st.download_button(
            "⬇️ Download content pack (.md)",
            data=pack_text,
            file_name="weekly_content_pack.md",
            mime="text/markdown",
        )
    else:
        st.info(
            "Generate a content pack to see the blog, social posts and "
            "newsletter here."
        )


def sources_page():
    st.title("Sources & tool call logs")

    st.subheader("🔎 Research sources")
    try:
        show_sources()
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        st.error(f"Could not load saved sources: {scrub_secrets(str(exc))}")

    st.subheader("📋 Tool call log (last 100)")
    st.caption(
        "Every search, page fetch, Groq call, review and save. Credential "
        "fields are stripped before display."
    )
    try:
        tool_calls = read_tool_calls()
        if tool_calls:
            st.dataframe(tool_calls, width="stretch", hide_index=True)
        else:
            st.info("No tool calls are logged yet.")
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        st.error(f"Could not load tool call logs: {scrub_secrets(str(exc))}")


def stress_page():
    st.title("Stress test results")
    st.caption(
        "Before = original code, after = fixes. All web and LLM calls are "
        "mocked, so these runs use no API quota."
    )

    results_dir = Path(__file__).resolve().parent / "results"
    before_text = read_results(results_dir / "before.txt")
    after_text = read_results(results_dir / "after.txt")

    if before_text is None and after_text is None:
        st.info(
            "No results found. Run:\n\n"
            "`python -m unittest -v test_content_agent test_stress`"
        )
        return

    summary_before = result_summary(before_text)
    summary_after = result_summary(after_text)
    col_before, col_after = st.columns(2)
    with col_before:
        st.subheader("⬅️ Before")
        st.caption(summary_before or "results/before.txt not found")
        st.code(before_text or "results/before.txt not found", language=None)
    with col_after:
        st.subheader("➡️ After")
        st.caption(summary_after or "results/after.txt not found")
        st.code(after_text or "results/after.txt not found", language=None)


def main():
    st.set_page_config(
        page_title="Nexlevr Content Agent", page_icon="📚", layout="wide"
    )
    navigation = st.navigation(
        [
            st.Page(home_page, title="Home", icon="🏠", default=True),
            st.Page(generate_page, title="Generate", icon="✍️"),
            st.Page(sources_page, title="Sources & Logs", icon="🔎"),
            st.Page(stress_page, title="Stress Test", icon="🧪"),
        ]
    )
    navigation.run()


if __name__ == "__main__":
    main()
