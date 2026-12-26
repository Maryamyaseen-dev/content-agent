"""Streamlit interface for the Nexlevr Khan Academy content agent."""

import json

import requests
import streamlit as st

from tool_agent import (
    GroqUnauthorizedError,
    LOG_FILE,
    OUTPUT_FILE,
    run as generate_content_pack,
)


LOG_DETAILS_TO_SHOW = {
    "topic",
    "query_count",
    "query",
    "url",
    "http_status",
    "error",
    "source_count",
    "model",
    "issue_count",
    "path",
}


def read_tool_calls():
    """Read logs while exposing only non-secret operational metadata."""
    if not LOG_FILE.exists():
        return []

    records = []
    with LOG_FILE.open(encoding="utf-8") as handle:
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
                "details": json.dumps(safe_details, ensure_ascii=False),
            })
    return records[-100:]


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


def main():
    st.set_page_config(page_title="Nexlevr Content Agent", page_icon="📚", layout="wide")
    st.title("Khan Academy Weekly Content Agent")
    st.caption("Research, write, and review a cited content pack.")

    with st.form("content_pack_form"):
        topic = st.text_input(
            "Topic",
            value="How Khan Academy helps students learn at their own pace",
            help="Choose the subject for the blog, social posts, and newsletter.",
        )
        generate_clicked = st.form_submit_button("Generate")

    if generate_clicked:
        if not topic.strip():
            st.error("Enter a topic before generating the content pack.")
        else:
            try:
                with st.spinner("Researching sources and generating the content pack..."):
                    generate_content_pack(topic.strip())
                st.session_state["pack_ready"] = True
                st.success("Content pack generated.")
            except GroqUnauthorizedError as exc:
                st.session_state["pack_ready"] = False
                st.error(f"Stopped: {exc}")
            except (
                requests.RequestException,
                OSError,
                RuntimeError,
                ValueError,
                KeyError,
            ) as exc:
                st.session_state["pack_ready"] = False
                st.error(f"Could not generate the content pack: {exc}")

    pack_ready = st.session_state.get("pack_ready", OUTPUT_FILE.exists())
    if pack_ready and OUTPUT_FILE.exists():
        st.subheader("Content pack")
        st.markdown(OUTPUT_FILE.read_text(encoding="utf-8"))
    elif not pack_ready:
        st.info("Generate a content pack to display the final draft here.")

    st.subheader("Sources")
    try:
        show_sources()
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        st.error(f"Could not load saved sources: {exc}")

    st.subheader("Tool call logs")
    try:
        tool_calls = read_tool_calls()
        if tool_calls:
            st.dataframe(tool_calls, width="stretch", hide_index=True)
        else:
            st.info("No tool calls are logged yet.")
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        st.error(f"Could not load tool call logs: {exc}")


if __name__ == "__main__":
    main()
