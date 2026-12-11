"""Streamlit UI for chatting with a closed Power BI (.pbix) file using Gemini."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from gemini_analyst import (
    DEFAULT_GEMINI_MODELS,
    ask_question,
    verify_and_list_models,
)
from pbix_loader import LoadedModel, load_pbix

load_dotenv(override=True)

st.set_page_config(page_title="Power BI Local Chatbot", layout="wide")


def _init_state() -> None:
    defaults = {
        "model_data": None,
        "messages": [],
        "available_models": list(DEFAULT_GEMINI_MODELS),
        "glossary": "",
    }
    for key, val in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = val


def _render_result_data(result_data: Any, msg_idx: int) -> None:
    if result_data is None:
        return

    if isinstance(result_data, pd.Series):
        result_data = result_data.reset_index()

    if isinstance(result_data, pd.DataFrame):
        if result_data.empty:
            st.info("Query returned 0 rows.")
            return

        st.dataframe(result_data, use_container_width=True)

        # Auto-plot simple 2-column aggregations (1 category/date + 1 numeric column).
        if len(result_data.columns) == 2 and 2 <= len(result_data) <= 30:
            col_x, col_y = result_data.columns[0], result_data.columns[1]
            if pd.api.types.is_numeric_dtype(result_data[col_y]) and not pd.api.types.is_numeric_dtype(
                result_data[col_x]
            ):
                chart_df = result_data.set_index(col_x)
                st.bar_chart(chart_df)

        csv_bytes = result_data.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Download CSV",
            data=csv_bytes,
            file_name=f"query_result_{msg_idx}.csv",
            mime="text/csv",
            key=f"dl_{msg_idx}",
        )
        return

    if isinstance(result_data, bool):
        st.write(result_data)
        return

    if isinstance(result_data, (int, float)):
        formatted = f"{result_data:,.2f}" if isinstance(result_data, float) else f"{result_data:,}"
        st.metric(label="Result", value=formatted)
        return

    st.write(result_data)


def _load_from_uploaded(uploaded_file: Any, on_disk: bool) -> LoadedModel:
    suffix = Path(uploaded_file.name).suffix or ".pbix"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(uploaded_file.getbuffer())
        tmp_path = Path(tmp.name)
    try:
        loaded = load_pbix(tmp_path, on_disk=on_disk)
        loaded.file_name = uploaded_file.name
        return loaded
    finally:
        tmp_path.unlink(missing_ok=True)


def main() -> None:
    load_dotenv(override=True)
    _init_state()

    st.title("Power BI Chatbot (Closed PBIX + Gemini)")
    st.caption("Reads your .pbix file locally with pbixray and Pandas. No database or Power BI Desktop required.")

    with st.sidebar:
        st.header("1. Gemini Settings")
        api_key = st.text_input(
            "Gemini API Key",
            value=os.getenv("GEMINI_API_KEY", ""),
            type="password",
            help="Paste your key here and press Enter, or save it in a local .env file.",
        )

        selected_model = st.selectbox(
            "Gemini Model",
            options=st.session_state["available_models"],
            index=0,
        )

        if st.button("Check Key & Refresh Models", use_container_width=True):
            if not api_key.strip():
                st.warning("Paste your Gemini API key above first.")
            else:
                models, err = verify_and_list_models(api_key.strip())
                st.session_state["available_models"] = models
                if err:
                    st.error(f"Key check failed: {err}")
                else:
                    st.success(f"Key works. Loaded {len(models)} models.")

        privacy_mode = st.radio(
            "Data privacy mode",
            options=["Schema-only (numbers stay local)", "Full summary (send query result to Gemini)"],
            index=0,
            help="Schema-only sends only table/column/measure names to Gemini. Computed numbers stay on your PC.",
        )
        schema_only = privacy_mode.startswith("Schema-only")

        st.divider()
        st.header("2. Power BI File (.pbix)")
        source_mode = st.radio("Load file via", options=["Local file path", "Upload file"], horizontal=True)
        on_disk = st.checkbox("Low memory mode (on_disk=True)", value=False)

        if source_mode == "Local file path":
            pbix_path = st.text_input(
                "Path to .pbix file",
                placeholder=r"C:\path\to\your_report.pbix",
            )
            if st.button("Load .pbix", type="primary", use_container_width=True):
                cleaned_path = pbix_path.strip().strip('"')
                if not cleaned_path:
                    st.error("Enter a valid .pbix file path.")
                else:
                    with st.spinner("Reading .pbix file locally..."):
                        try:
                            st.session_state["model_data"] = load_pbix(cleaned_path, on_disk=on_disk)
                            st.session_state["messages"] = []
                            st.success("Loaded successfully.")
                        except Exception as exc:
                            st.error(f"Failed to load file: {exc}")
        else:
            uploaded = st.file_uploader("Choose a .pbix file", type=["pbix"])
            if uploaded is not None and st.button("Load uploaded .pbix", type="primary", use_container_width=True):
                with st.spinner("Reading uploaded .pbix file..."):
                    try:
                        st.session_state["model_data"] = _load_from_uploaded(uploaded, on_disk=on_disk)
                        st.session_state["messages"] = []
                        st.success("Loaded successfully.")
                    except Exception as exc:
                        st.error(f"Failed to load file: {exc}")

        st.divider()
        st.header("3. Business Notes (Optional)")
        st.session_state["glossary"] = st.text_area(
            "Definitions or rules for Gemini",
            value=st.session_state["glossary"],
            placeholder="Example: Revenue means Sum of NetAmount. Exclude Status == 'Cancelled'.",
            height=90,
        )

        loaded: LoadedModel | None = st.session_state["model_data"]
        if loaded is not None:
            st.divider()
            with st.expander(f"Loaded Model: {loaded.file_name}", expanded=False):
                st.write(f"**Tables ({len(loaded.tables)}):**")
                for t_name, df in loaded.tables.items():
                    st.write(f"- `{t_name}`: {len(df):,} rows, {len(df.columns)} cols")
                if not loaded.measures_df.empty:
                    st.write(f"**DAX Measures ({len(loaded.measures_df)}):**")
                    for _, row in loaded.measures_df.iterrows():
                        st.write(f"- `[{row.get('Name', '')}]`")

        if st.session_state["messages"]:
            if st.button("Clear chat history", use_container_width=True):
                st.session_state["messages"] = []
                st.rerun()

    loaded_model: LoadedModel | None = st.session_state["model_data"]
    if loaded_model is None:
        st.info("Load a `.pbix` file from the left sidebar and enter your Gemini API key to start asking questions.")
        return

    for idx, msg in enumerate(st.session_state["messages"]):
        with st.chat_message(msg["role"]):
            st.write(msg["content"])
            if msg["role"] == "assistant":
                _render_result_data(msg.get("result_data"), idx)
                if msg.get("code"):
                    with st.expander("Generated Python / Pandas code"):
                        st.code(msg["code"], language="python")

    question = st.chat_input(f"Ask a question about {loaded_model.file_name}...")
    if not question:
        return

    if not api_key.strip():
        st.error("Please enter your Gemini API key in the sidebar.")
        return

    st.session_state["messages"].append({"role": "user", "content": question})
    with st.chat_message("user"):
        st.write(question)

    with st.chat_message("assistant"):
        with st.spinner("Analyzing..."):
            try:
                response = ask_question(
                    api_key=api_key.strip(),
                    model_name=selected_model,
                    question=question,
                    schema_prompt=loaded_model.schema_prompt,
                    tables=loaded_model.tables,
                    history=st.session_state["messages"][:-1],
                    glossary=st.session_state["glossary"],
                    schema_only_privacy=schema_only,
                )
            except Exception as exc:
                err_msg = f"Gemini API error: {exc}"
                st.error(err_msg)
                st.session_state["messages"].append({"role": "assistant", "content": err_msg})
                return

        st.write(response.answer_text)
        msg_index = len(st.session_state["messages"])
        _render_result_data(response.result_data, msg_index)
        if response.python_code:
            with st.expander("Generated Python / Pandas code"):
                st.code(response.python_code, language="python")

        st.session_state["messages"].append(
            {
                "role": "assistant",
                "content": response.answer_text,
                "code": response.python_code,
                "result_data": response.result_data,
            }
        )


if __name__ == "__main__":
    main()
