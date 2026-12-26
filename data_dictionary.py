"""AI Data Dictionary Excel (.xlsx) generator for Power BI Semantic Models and .pbix files."""

from __future__ import annotations

from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from openpyxl.styles import Alignment, Font, PatternFill
import pandas as pd
import requests

from gemini_analyst import (
    OPENAI_COMPAT_BASE_URLS,
    _build_model_candidates,
    mark_model_cooldown,
)
from pbi_service import (
    download_lakehouse_file,
    execute_dax_query,
    extract_m_rename_map,
    extract_source_table,
    list_lakehouse_files,
    resolve_lakehouse_location,
    resolve_original_column_name,
    upload_lakehouse_file,
)
from pbix_loader import LoadedModel, is_auto_date_table

# ==============================================================================
# CONFIGURATION & SCOPE SETTINGS (Edit directly in code)
# ==============================================================================
AI_BATCH_SIZE = 6
MAX_BATCH_INPUT_TOKENS = 2500
DEFAULT_COOLDOWN_SECONDS = 60
MAX_SINGLE_WAIT_SECONDS = 180
USE_NATIVE_MODEL_DESCRIPTIONS = False
DEFAULT_LAKEHOUSE_NAME = "Documentation_Lakehouse"
GEMINI_CHAT_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"

_ACTIVE_PROGRESS_CB: ContextVar[Optional[Callable[[str], None]]] = ContextVar(
    "_ACTIVE_PROGRESS_CB", default=None
)

# Empty list [] = include ALL remaining tables (excluding the selected Measure Table)
TARGET_COLUMN_TABLE: List[str] = []
EXCLUDE_HIDDEN_COLUMNS = True

# Empty string "" = auto-select the first alphabetical table containing measures (e.g. "00 Measures")
TARGET_MEASURE_TABLE = ""
# Empty list [] = all display folders inside the selected Measure Table
TARGET_DISPLAY_FOLDER: List[str] = []
INCLUDE_SUBFOLDERS = True
EXCLUDE_HIDDEN_MEASURES = True

TABLE_KEEP_COLS = [
    "Name",
    "Source Table",
    "StorageMode",
    "IsHidden",
    "Expression",
]

COLUMN_KEEP_COLS = [
    "Table",
    "Source Table",
    "Name",
    "Source Column",
    "Description",
    "DataType",
    "Type",
    "Expression",
    "FormatString",
    "SummarizeBy",
    "IsHidden",
    "IsKey",
    "IsUnique",
    "IsNullable",
    "SortByColumn",
    "DisplayFolder",
]

MEASURE_KEEP_COLS = [
    "Table",
    "DisplayFolder",
    "Name",
    "Description",
    "Expression",
    "DataType",
    "IsHidden",
]

RELATIONSHIP_KEEP_COLS = [
    "FromTable",
    "FromColumn",
    "FromCardinality",
    "ToTable",
    "ToColumn",
    "ToCardinality",
    "IsActive",
    "CrossFilteringBehavior",
]

IST_TIMEZONE = timezone(timedelta(hours=5, minutes=30))

MEASURE_PROMPT_TEMPLATE = (
    "You are a senior Power BI analyst documenting semantic model measures for developers and executives.\n"
    "For each measure, write one short paragraph based strictly on its DAX formula, in this order:\n"
    "1. First, how it is calculated, starting with 'Calculated by'. Cover the inputs, operations, filters, "
    "time intelligence and blank or zero handling.\n"
    "2. Then, what it represents and which business question it helps answer.\n\n"
    "STYLE RULES:\n"
    "- Use 2 sentences, or 3 if the logic is complex.\n"
    "- Do not use labels, headings or line breaks.\n"
    "- Use plain English. Do not mention DAX function names such as DIVIDE or CALCULATE.\n"
    "- Write measure and column names naturally, without square brackets or table prefixes.\n\n"
    'Example Input: {"table": "Sales", "name": "Net Revenue", "formula": "SUM(Sales[Amount]) - SUM(Sales[Discount])"}\n'
    'Example Output: {"Net Revenue": "Calculated by subtracting total Discount from total sales Amount. '
    'It represents the revenue actually earned after customer discounts."}\n\n'
    "Return ONLY a valid JSON object where each key is the exact measure name and each value is its description.\n\n"
    "Measures to document:\n"
)

COLUMN_PROMPT_TEMPLATE = (
    "You are a senior Power BI analyst documenting semantic model table columns for developers and business users.\n"
    "For each column below, write 1 to 2 clear plain-English sentences explaining what data it holds and how it is used for reporting, grouping, or filtering.\n"
    "If the column is a Calculated column with a DAX formula, briefly explain how it is derived first, followed by what it represents.\n\n"
    "STYLE RULES:\n"
    "- Write one short paragraph (1 to 2 sentences) with no labels, headings, or line breaks.\n"
    "- Use plain English without square brackets or raw DAX function names.\n\n"
    'Example Input: {"table": "Plant", "name": "Plant Code", "type": "Data", "data_type": "Text", "source_column": "PLANT_CD", "formula": "", "is_key": "True"}\n'
    'Example Output: {"Plant Code": "Stores the unique identifier for each manufacturing or distribution plant. It is used as the primary key to link plant details with sales and inventory records."}\n\n'
    "Return ONLY a valid JSON object where each key is the exact column name and each value is its description.\n\n"
    "Columns to document:\n"
)

MEASURE_PROMPT_HASH = hashlib.sha256(MEASURE_PROMPT_TEMPLATE.encode("utf-8")).hexdigest()[:12]
COLUMN_PROMPT_HASH = hashlib.sha256(COLUMN_PROMPT_TEMPLATE.encode("utf-8")).hexdigest()[:12]


class PayloadTooLargeError(Exception):
    """Raised when a batch exceeds the active model's token/payload limit."""


class _LLMHTTPError(Exception):
    """Internal error carrying HTTP status code and headers for cooldown/disable rules."""

    def __init__(self, status_code: int, message: str, headers: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(f"HTTP {status_code}: {message}")
        self.status_code = status_code
        self.message = message
        self.headers = headers or {}


def parse_retry_after_seconds(resp_headers: Optional[Dict[str, Any]]) -> float:
    lower_headers = {str(k).lower(): v for k, v in (resp_headers or {}).items()}
    retry_header = lower_headers.get("retry-after")
    try:
        return max(float(retry_header), 5.0)
    except (TypeError, ValueError):
        return float(DEFAULT_COOLDOWN_SECONDS)


def _extract_http_status(exc: Exception) -> Tuple[Optional[int], Dict[str, Any]]:
    if isinstance(exc, _LLMHTTPError):
        return exc.status_code, exc.headers
    resp = getattr(exc, "response", None)
    if resp is not None:
        sc = getattr(resp, "status_code", None)
        if isinstance(sc, int):
            hdrs = dict(getattr(resp, "headers", {}) or {})
            return sc, hdrs
    sc = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if isinstance(sc, int):
        return sc, dict(getattr(exc, "headers", {}) or {})
    m = re.search(r"\bHTTP\s+(\d{3})\b", str(exc), flags=re.IGNORECASE)
    if m:
        return int(m.group(1)), {}
    msg = str(exc).lower()
    if "413" in msg or "request too large" in msg or "tokens per minute" in msg:
        return 413, {}
    if "429" in msg or "resource_exhausted" in msg or "rate limit" in msg:
        return 429, {}
    if "503" in msg or "service unavailable" in msg:
        return 503, {}
    if "401" in msg or "api_key_invalid" in msg or "invalid api key" in msg or "unauthorized" in msg:
        return 401, {}
    if "403" in msg or "permission_denied" in msg or "forbidden" in msg:
        return 403, {}
    if "404" in msg or "model_not_found" in msg or "not found" in msg:
        return 404, {}
    if "400" in msg:
        return 400, {}
    return None, {}


def is_system_table(table_name: Any) -> bool:
    name = str(table_name).strip()
    return name.startswith("DateTableTemplate_") or name.startswith("LocalDateTable_") or is_auto_date_table(name)


def filter_system_objects(
    tables_df: pd.DataFrame,
    columns_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Remove system date tables, private/variation-only tables, and RowNumber columns."""
    system_tables: set[str] = set()

    if not tables_df.empty:
        for _, row in tables_df.iterrows():
            t_name = str(row.get("Name", "")).strip()
            is_private = str(row.get("IsPrivate", "")).strip().lower() == "true"
            is_variation = str(row.get("ShowAsVariationOnly", "")).strip().lower() == "true"
            if is_private or is_variation or is_system_table(t_name):
                system_tables.add(t_name)
        tables_df = tables_df[
            ~tables_df["Name"].astype(str).str.strip().isin(system_tables)
        ].copy()

    if not columns_df.empty and "Table" in columns_df.columns:
        is_row_number = pd.Series(False, index=columns_df.index)
        if "Type" in columns_df.columns:
            is_row_number = is_row_number | (
                columns_df["Type"].astype(str).str.strip().str.lower() == "rownumber"
            )
        if "Name" in columns_df.columns:
            is_row_number = is_row_number | columns_df["Name"].astype(str).str.startswith("RowNumber-")

        columns_df = columns_df[
            ~columns_df["Table"].astype(str).str.strip().isin(system_tables)
            & ~columns_df["Table"].astype(str).apply(is_system_table)
            & ~is_row_number
        ].copy()

    if not relationships_df.empty:
        from_col = "FromTable" if "FromTable" in relationships_df.columns else None
        to_col = "ToTable" if "ToTable" in relationships_df.columns else None
        if from_col and to_col:
            relationships_df = relationships_df[
                ~relationships_df[from_col].astype(str).str.strip().isin(system_tables)
                & ~relationships_df[to_col].astype(str).str.strip().isin(system_tables)
                & ~relationships_df[from_col].astype(str).apply(is_system_table)
                & ~relationships_df[to_col].astype(str).apply(is_system_table)
            ].copy()

    return tables_df, columns_df, relationships_df


def _is_blank(val: Any) -> bool:
    if pd.isna(val):
        return True
    s = str(val).strip().lower()
    return s in {"", "nan", "none", "<na>", "nat"}


def _normalize_scope_list(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, (list, tuple, set)):
        return [str(x).strip() for x in val if x is not None and not _is_blank(x)]
    s = str(val).strip()
    return [s] if s else []


def _format_scope_label(items: List[str]) -> str:
    return ", ".join(items) if items else "ALL"


def _sanitize_filename_part(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9]+", "_", str(name).strip())
    return cleaned.strip("_") or "Model"


def _normalize_formula(formula: Any) -> str:
    if pd.isna(formula):
        return ""
    return re.sub(r"\s+", " ", str(formula)).strip()


def _select_existing_columns(df: pd.DataFrame, desired_cols: List[str]) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=desired_cols)
    cols = [c for c in desired_cols if c in df.columns]
    return df[cols].copy()


def _matches_measure_scope(
    row: pd.Series,
    measure_tables_list: List[str],
    display_folders_list: List[str],
) -> bool:
    table_val = "" if pd.isna(row.get("Table")) else str(row.get("Table")).strip()
    folder_val = "" if pd.isna(row.get("DisplayFolder")) else str(row.get("DisplayFolder")).strip()

    if measure_tables_list and table_val.casefold() not in {t.casefold() for t in measure_tables_list}:
        return False

    if not display_folders_list:
        return True

    folder_cf = folder_val.casefold()
    for target_folder in display_folders_list:
        tf_cf = target_folder.casefold()
        if folder_cf == tf_cf:
            return True
        if INCLUDE_SUBFOLDERS and folder_cf.startswith(f"{tf_cf}\\"):
            return True
    return False


def parse_llm_json(raw_reply: str) -> Dict[str, Any]:
    cleaned = re.sub(r"<think>[\s\S]*?</think>", "", raw_reply, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    match = re.search(r"\{[\s\S]*\}", cleaned)
    if match:
        cleaned = match.group(0)
    data = json.loads(cleaned, strict=False)
    return data if isinstance(data, dict) else {}


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 3)


def chunk_by_budget(
    items: List[Dict[str, Any]],
    prompt_template: str,
    max_items: int = AI_BATCH_SIZE,
    max_input_tokens: int = MAX_BATCH_INPUT_TOKENS,
) -> List[List[Dict[str, Any]]]:
    batches: List[List[Dict[str, Any]]] = []
    current_batch: List[Dict[str, Any]] = []
    base_tokens = _estimate_tokens(prompt_template)

    for item in items:
        candidate = current_batch + [item]
        est_tokens = base_tokens + _estimate_tokens(json.dumps(candidate))
        if current_batch and (len(candidate) > max_items or est_tokens > max_input_tokens):
            batches.append(current_batch)
            current_batch = [item]
        else:
            current_batch = candidate

    if current_batch:
        batches.append(current_batch)
    return batches


def _chat_url_for_provider(provider: str) -> str:
    p = provider.strip().lower()
    if p == "gemini":
        return GEMINI_CHAT_URL
    base = OPENAI_COMPAT_BASE_URLS.get(p, "")
    if not base:
        raise _LLMHTTPError(400, f"Unsupported provider: {provider}")
    return f"{base.rstrip('/')}/chat/completions"


def _call_single_llm_json(provider: str, api_key: str, model_name: str, prompt: str) -> Dict[str, Any]:
    chat_url = _chat_url_for_provider(provider)
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    if provider == "openrouter":
        headers["HTTP-Referer"] = "http://127.0.0.1:8000"
        headers["X-Title"] = "Power BI Local Chatbot"

    payload_dict: Dict[str, Any] = {
        "model": model_name,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.3,
    }
    resp = requests.post(chat_url, headers=headers, json=payload_dict, timeout=60)
    if resp.status_code != 200:
        raise _LLMHTTPError(resp.status_code, (resp.text or "")[:250], dict(resp.headers or {}))

    result = json.loads(resp.text)
    raw_reply = result["choices"][0]["message"]["content"].strip()
    return parse_llm_json(raw_reply)


def invoke_llm_with_fallback(
    prompt: str,
    candidates: List[Tuple[str, str, str]],
    max_cooldown_rounds: int = 15,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """Call LLM candidates matching ai_data_dictionary_generator.py error, disable, and cooldown rules."""
    log_fn = progress_cb or _ACTIVE_PROGRESS_CB.get()

    def _emit(msg: str) -> None:
        if log_fn:
            log_fn(msg)

    disabled_models: set[Tuple[str, str]] = set()
    cooldown_until: Dict[Tuple[str, str], float] = {}
    last_error: Optional[str] = None

    for _ in range(max_cooldown_rounds):
        enabled = [(p, k, m) for (p, k, m) in candidates if (p, m) not in disabled_models]
        if not enabled:
            raise RuntimeError(
                f"All configured models across active providers are unavailable/disabled. Last error: {last_error}"
            )

        now = time.time()
        tried_any_ready = False

        for prov, key, model in candidates:
            model_key = (prov, model)
            if model_key in disabled_models:
                continue
            if cooldown_until.get(model_key, 0.0) > now:
                continue

            tried_any_ready = True
            try:
                return _call_single_llm_json(prov, key, model, prompt)
            except PayloadTooLargeError:
                raise
            except Exception as exc:
                status_code, resp_headers = _extract_http_status(exc)
                err_preview = str(exc)[:250]
                last_error = f"{prov}/{model} -> {err_preview}"

                if status_code in (401, 403):
                    _emit(f"Auth error on {prov} (HTTP {status_code}). Disabling {prov} models for this run.")
                    for p_n, _, m_id in candidates:
                        if p_n == prov:
                            disabled_models.add((p_n, m_id))
                    continue

                if status_code == 413:
                    raise PayloadTooLargeError(err_preview) from exc

                if status_code in (400, 404):
                    _emit(f"Model {prov}/{model} unavailable (HTTP {status_code}). Disabling model.")
                    disabled_models.add(model_key)
                    continue

                if status_code in (429, 503):
                    wait_sec = parse_retry_after_seconds(resp_headers)
                    cooldown_until[model_key] = time.time() + wait_sec
                    mark_model_cooldown(prov, model, wait_sec)
                    _emit(f"Rate limit on {prov}/{model} (HTTP {status_code}). Cooling down {wait_sec:.0f}s.")
                    continue

                # Unexpected error: try next candidate briefly.
                _emit(f"Error on {prov}/{model}; trying next model.")
                time.sleep(2)
                continue

        enabled = [(p, k, m) for (p, k, m) in candidates if (p, m) not in disabled_models]
        if not enabled:
            raise RuntimeError(
                f"All configured models across active providers are unavailable/disabled. Last error: {last_error}"
            )

        soonest_ready = min(cooldown_until.get((p, m), time.time()) for (p, _, m) in enabled)
        sleep_sec = max(1.0, soonest_ready - time.time()) + 1.0

        if sleep_sec > MAX_SINGLE_WAIT_SECONDS:
            raise RuntimeError(
                f"Required cooldown ({sleep_sec:.0f}s) exceeds MAX_SINGLE_WAIT_SECONDS ({MAX_SINGLE_WAIT_SECONDS}s). "
                "Daily quota (TPD/RPD) may be exhausted across all active models."
            )

        status_msg = "All active models on cooldown" if not tried_any_ready else "Waiting for next ready model"
        _emit(f"{status_msg}. Sleeping {sleep_sec:.1f}s before resuming...")
        time.sleep(sleep_sec)

    raise RuntimeError(f"LLM requests exhausted after {max_cooldown_rounds} cooldown rounds. Last error: {last_error}")


def call_llm_with_auto_split(
    items: List[Dict[str, Any]],
    prompt_template: str,
    candidates: List[Tuple[str, str, str]],
) -> Dict[str, Any]:
    prompt = f"{prompt_template}{json.dumps(items)}"
    try:
        return invoke_llm_with_fallback(prompt, candidates)
    except PayloadTooLargeError:
        if len(items) > 1:
            mid = len(items) // 2
            merged: Dict[str, Any] = {}
            merged.update(call_llm_with_auto_split(items[:mid], prompt_template, candidates))
            merged.update(call_llm_with_auto_split(items[mid:], prompt_template, candidates))
            return merged

        trimmed_item = dict(items[0])
        if "formula" in trimmed_item and len(str(trimmed_item["formula"])) > 6000:
            trimmed_item["formula"] = str(trimmed_item["formula"])[:6000] + " ... [truncated]"
            return invoke_llm_with_fallback(f"{prompt_template}{json.dumps([trimmed_item])}", candidates)
        raise


def _fetch_info_view_frames(
    model: LoadedModel,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Query INFO.VIEW.* and INFO.* partition source metadata for live PBI Service models, falling back to loaded frames."""
    if model.source_type == "pbi_service" and model.pbi_config and model.workspace_id and model.dataset_id:
        try:
            if progress_cb:
                progress_cb("Querying INFO.VIEW metadata from semantic model...")
            tables_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.VIEW.TABLES()")
            columns_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.VIEW.COLUMNS()")
            measures_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.VIEW.MEASURES()")
            relationships_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.VIEW.RELATIONSHIPS()")

            # Resolve Source Table and chained-rename Source Column via INFO.TABLES/PARTITIONS/COLUMNS.
            source_table_map: Dict[str, str] = {}
            source_col_map: Dict[Tuple[str, str], str] = {}
            try:
                raw_tables_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.TABLES()")
                raw_cols_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.COLUMNS()")
                parts_df = execute_dax_query(model.pbi_config, model.workspace_id, model.dataset_id, "EVALUATE INFO.PARTITIONS()")
                if not raw_tables_df.empty and "ID" in raw_tables_df.columns and "Name" in raw_tables_df.columns:
                    table_id_to_name = dict(zip(raw_tables_df["ID"], raw_tables_df["Name"]))
                    table_rename_maps: Dict[str, Dict[str, str]] = {}
                    if not parts_df.empty and "QueryDefinition" in parts_df.columns and "TableID" in parts_df.columns:
                        for table_id, group in parts_df.groupby("TableID"):
                            model_tbl = str(table_id_to_name.get(table_id, "")).strip()
                            if not model_tbl:
                                continue
                            q_series = group["QueryDefinition"].dropna().astype(str)
                            q_text = q_series.iloc[0] if not q_series.empty else ""
                            source_table_map[model_tbl] = extract_source_table(q_text, model_tbl)
                            table_rename_maps[model_tbl.casefold()] = extract_m_rename_map(q_text)
                    if not raw_cols_df.empty and "TableID" in raw_cols_df.columns:
                        for _, row in raw_cols_df.iterrows():
                            tbl_name = str(table_id_to_name.get(row.get("TableID"), "")).strip()
                            exp_name = "" if _is_blank(row.get("ExplicitName")) else str(row.get("ExplicitName")).strip()
                            inf_name = "" if _is_blank(row.get("InferredName")) else str(row.get("InferredName")).strip()
                            col_name = exp_name or inf_name
                            raw_src = "" if _is_blank(row.get("SourceColumn")) else str(row.get("SourceColumn")).strip()
                            if not tbl_name or not col_name:
                                continue
                            t_cf = tbl_name.casefold()
                            c_cf = col_name.casefold()
                            renames = table_rename_maps.get(t_cf, {})
                            if raw_src and raw_src.casefold() in renames:
                                final_src = resolve_original_column_name(raw_src, renames)
                            elif c_cf in renames:
                                final_src = resolve_original_column_name(col_name, renames)
                            else:
                                final_src = raw_src
                            if final_src:
                                source_col_map[(t_cf, c_cf)] = final_src
            except Exception as exc:
                if progress_cb:
                    progress_cb(f"Partition source metadata warning ({exc}).")

            tables_df, columns_df, relationships_df = filter_system_objects(tables_df, columns_df, relationships_df)
            if not tables_df.empty and "Name" in tables_df.columns:
                tables_df["Source Table"] = tables_df["Name"].astype(str).str.strip().map(
                    lambda t: source_table_map.get(t, t)
                )
            if not columns_df.empty and "Table" in columns_df.columns:
                columns_df["Source Table"] = columns_df["Table"].astype(str).str.strip().map(
                    lambda t: source_table_map.get(t, t)
                )
                def _lookup_src(row: pd.Series) -> str:
                    t_key = str(row.get("Table", "")).strip().casefold()
                    c_key = str(row.get("Name", "")).strip().casefold()
                    mapped = source_col_map.get((t_key, c_key), "")
                    if mapped:
                        return mapped
                    if "SourceColumn" in row.index and not _is_blank(row.get("SourceColumn")):
                        return str(row.get("SourceColumn")).strip()
                    return ""
                columns_df["Source Column"] = columns_df.apply(_lookup_src, axis=1)

            return tables_df, columns_df, measures_df, relationships_df
        except Exception as exc:
            if progress_cb:
                progress_cb(f"INFO.VIEW query unavailable ({exc}); using loaded model schema.")

    tables_df, columns_df, measures_df, relationships_df = _prepare_model_frames(model)
    tables_df, columns_df, relationships_df = filter_system_objects(tables_df, columns_df, relationships_df)
    return tables_df, columns_df, measures_df, relationships_df


def _prepare_model_frames(
    model: LoadedModel,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Normalize LoadedModel frames into the column structure used by the Data Dictionary export."""
    # Tables
    if model.tables_meta_df is not None and not model.tables_meta_df.empty:
        tables_df = model.tables_meta_df.copy()
    else:
        t_names = model.table_names or list(model.tables.keys())
        tables_df = pd.DataFrame(
            [
                {
                    "Name": t,
                    "Source Table": t,
                    "StorageMode": "Import" if model.source_type == "pbix" else "",
                    "IsHidden": False,
                    "Expression": "",
                }
                for t in t_names
                if not is_auto_date_table(t)
            ]
        )

    # Columns
    s_df = model.schema_df.copy() if model.schema_df is not None else pd.DataFrame()
    if s_df.empty:
        col_rows = []
        for t_name, df in model.tables.items():
            if is_auto_date_table(t_name):
                continue
            for col in df.columns:
                col_rows.append(
                    {
                        "Table": t_name,
                        "Source Table": t_name,
                        "Name": str(col),
                        "Source Column": "",
                        "Description": "",
                        "DataType": str(df[col].dtype),
                        "Type": "data",
                        "Expression": "",
                        "FormatString": "",
                        "SummarizeBy": "",
                        "IsHidden": False,
                        "IsKey": False,
                        "IsUnique": False,
                        "IsNullable": True,
                        "SortByColumn": "",
                        "DisplayFolder": "",
                    }
                )
        columns_df = pd.DataFrame(col_rows)
    else:
        columns_df = pd.DataFrame()
        columns_df["Table"] = s_df["TableName"].astype(str) if "TableName" in s_df.columns else ""
        columns_df["Source Table"] = (
            s_df["Source Table"] if "Source Table" in s_df.columns else columns_df["Table"]
        )
        columns_df["Name"] = s_df["ColumnName"].astype(str) if "ColumnName" in s_df.columns else ""
        columns_df["Source Column"] = s_df["Source Column"] if "Source Column" in s_df.columns else ""
        columns_df["Description"] = s_df["Description"] if "Description" in s_df.columns else ""
        columns_df["DataType"] = s_df["PandasDataType"] if "PandasDataType" in s_df.columns else ""
        columns_df["Type"] = s_df["Type"] if "Type" in s_df.columns else "data"
        columns_df["Expression"] = s_df["Expression"] if "Expression" in s_df.columns else ""
        columns_df["FormatString"] = s_df["FormatString"] if "FormatString" in s_df.columns else ""
        columns_df["SummarizeBy"] = s_df["SummarizeBy"] if "SummarizeBy" in s_df.columns else ""
        columns_df["IsHidden"] = s_df["IsHidden"] if "IsHidden" in s_df.columns else False
        columns_df["IsKey"] = s_df["IsKey"] if "IsKey" in s_df.columns else False
        columns_df["IsUnique"] = s_df["IsUnique"] if "IsUnique" in s_df.columns else False
        columns_df["IsNullable"] = s_df["IsNullable"] if "IsNullable" in s_df.columns else True
        columns_df["SortByColumn"] = s_df["SortByColumn"] if "SortByColumn" in s_df.columns else ""
        columns_df["DisplayFolder"] = s_df["DisplayFolder"] if "DisplayFolder" in s_df.columns else ""
        columns_df = columns_df[~columns_df["Table"].apply(is_auto_date_table)].copy()

    # Measures
    m_raw = model.measures_df.copy() if model.measures_df is not None else pd.DataFrame()
    if m_raw.empty:
        measures_df = pd.DataFrame(columns=MEASURE_KEEP_COLS)
    else:
        measures_df = pd.DataFrame()
        measures_df["Table"] = m_raw["TableName"].astype(str) if "TableName" in m_raw.columns else ""
        measures_df["DisplayFolder"] = m_raw["DisplayFolder"] if "DisplayFolder" in m_raw.columns else ""
        measures_df["Name"] = m_raw["Name"].astype(str) if "Name" in m_raw.columns else ""
        measures_df["Description"] = m_raw["Description"] if "Description" in m_raw.columns else ""
        measures_df["Expression"] = m_raw["Expression"] if "Expression" in m_raw.columns else ""
        measures_df["DataType"] = m_raw["DataType"] if "DataType" in m_raw.columns else ""
        measures_df["IsHidden"] = m_raw["IsHidden"] if "IsHidden" in m_raw.columns else False

    # Relationships
    r_raw = model.relationships_df.copy() if model.relationships_df is not None else pd.DataFrame()
    if r_raw.empty:
        relationships_df = pd.DataFrame(columns=RELATIONSHIP_KEEP_COLS)
    else:
        relationships_df = pd.DataFrame()
        relationships_df["FromTable"] = r_raw["FromTableName"] if "FromTableName" in r_raw.columns else ""
        relationships_df["FromColumn"] = r_raw["FromColumnName"] if "FromColumnName" in r_raw.columns else ""
        relationships_df["FromCardinality"] = (
            r_raw["FromCardinality"]
            if "FromCardinality" in r_raw.columns
            else (r_raw["Cardinality"] if "Cardinality" in r_raw.columns else "")
        )
        relationships_df["ToTable"] = r_raw["ToTableName"] if "ToTableName" in r_raw.columns else ""
        relationships_df["ToColumn"] = r_raw["ToColumnName"] if "ToColumnName" in r_raw.columns else ""
        relationships_df["ToCardinality"] = r_raw["ToCardinality"] if "ToCardinality" in r_raw.columns else ""
        relationships_df["IsActive"] = r_raw["IsActive"] if "IsActive" in r_raw.columns else True
        relationships_df["CrossFilteringBehavior"] = (
            r_raw["CrossFilteringBehavior"] if "CrossFilteringBehavior" in r_raw.columns else ""
        )

    return tables_df, columns_df, measures_df, relationships_df


def _load_session_cache(
    cache_store: Optional[Dict[str, Any]],
    model_key: str,
) -> Tuple[Dict[Tuple[str, str], str], Dict[Tuple[str, str, str, str], str]]:
    if not cache_store:
        return {}, {}
    entry = cache_store.get(model_key)
    if not entry:
        return {}, {}
    if entry.get("native_flag") != USE_NATIVE_MODEL_DESCRIPTIONS:
        return {}, {}
    m_cache = entry.get("measures", {}) if entry.get("measure_hash") == MEASURE_PROMPT_HASH else {}
    c_cache = entry.get("columns", {}) if entry.get("column_hash") == COLUMN_PROMPT_HASH else {}
    return dict(m_cache), dict(c_cache)


def _save_session_cache(
    cache_store: Optional[Dict[str, Any]],
    model_key: str,
    measure_cache: Dict[Tuple[str, str], str],
    column_cache: Dict[Tuple[str, str, str, str], str],
) -> None:
    if cache_store is None:
        return
    cache_store[model_key] = {
        "native_flag": USE_NATIVE_MODEL_DESCRIPTIONS,
        "measure_hash": MEASURE_PROMPT_HASH,
        "column_hash": COLUMN_PROMPT_HASH,
        "measures": measure_cache,
        "columns": column_cache,
    }


def _render_xlsx_bytes(
    summary_df: pd.DataFrame,
    tables_export_df: pd.DataFrame,
    columns_export_df: pd.DataFrame,
    measures_export_df: pd.DataFrame,
    relationships_export_df: pd.DataFrame,
) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        summary_df.to_excel(writer, sheet_name="Model Summary", index=False)
        tables_export_df.to_excel(writer, sheet_name="Tables", index=False)
        columns_export_df.to_excel(writer, sheet_name="Columns", index=False)
        measures_export_df.to_excel(writer, sheet_name="Measures", index=False)
        relationships_export_df.to_excel(writer, sheet_name="Relationships", index=False)

        header_fill = PatternFill(start_color="1F2A44", end_color="1F2A44", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True)

        for _, ws in writer.sheets.items():
            ws.freeze_panes = "A2"
            if ws.max_row >= 1 and ws.max_column >= 1:
                ws.auto_filter.ref = ws.dimensions

            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="left", vertical="center")

            for col in ws.columns:
                max_len = 0
                col_letter = col[0].column_letter
                for cell in col:
                    val = "" if cell.value is None else str(cell.value)
                    longest_line = max((len(line) for line in val.splitlines()), default=0)
                    max_len = max(max_len, min(longest_line, 60))
                    if cell.row > 1:
                        cell.alignment = Alignment(wrap_text=True, vertical="top")
                ws.column_dimensions[col_letter].width = max(max_len + 4, 12)

    return buf.getvalue()


def list_versioned_output_files(
    clean_ws_name: str,
    clean_model_name: str,
    existing_filenames: List[str],
    generated_date: Optional[str] = None,
) -> Tuple[List[str], str, str]:
    """Return matching previous Excel files (newest first) plus next versioned filename."""
    gen_date = generated_date or datetime.now(IST_TIMEZONE).strftime("%Y-%m-%d")
    prefix = f"Data_Dictionary_{clean_ws_name}_{clean_model_name}"

    pattern_dated_ver = re.compile(rf"^{re.escape(prefix)}_(\d{{4}}-\d{{2}}-\d{{2}})_v(\d+)\.xlsx$", re.IGNORECASE)
    pattern_dated_only = re.compile(rf"^{re.escape(prefix)}_(\d{{4}}-\d{{2}}-\d{{2}})\.xlsx$", re.IGNORECASE)
    pattern_legacy_ws = re.compile(rf"^{re.escape(prefix)}_v(\d+)\.xlsx$", re.IGNORECASE)
    pattern_legacy_model = re.compile(rf"^Data_Dictionary_{re.escape(clean_model_name)}_v(\d+)\.xlsx$", re.IGNORECASE)

    dated_files: List[Tuple[str, int, str]] = []
    legacy_files: List[Tuple[int, str]] = []
    today_max_ver = 0

    for fname in existing_filenames:
        m_dv = pattern_dated_ver.match(fname)
        if m_dv:
            f_date, f_ver = m_dv.group(1), int(m_dv.group(2))
            dated_files.append((f_date, f_ver, fname))
            if f_date == gen_date and f_ver > today_max_ver:
                today_max_ver = f_ver
            continue

        m_d = pattern_dated_only.match(fname)
        if m_d:
            dated_files.append((m_d.group(1), 0, fname))
            continue

        m_leg = pattern_legacy_ws.match(fname) or pattern_legacy_model.match(fname)
        if m_leg:
            legacy_files.append((int(m_leg.group(1)), fname))

    prev_files_newest_first: List[str] = []
    if dated_files:
        dated_files.sort(key=lambda x: (x[0], x[1]), reverse=True)
        prev_files_newest_first.extend(f[2] for f in dated_files)
    if legacy_files:
        legacy_files.sort(key=lambda x: x[0], reverse=True)
        prev_files_newest_first.extend(f[1] for f in legacy_files)

    next_ver = today_max_ver + 1
    version_tag = f"v{next_ver}"
    output_filename = f"{prefix}_{gen_date}_{version_tag}.xlsx"
    return prev_files_newest_first, output_filename, version_tag


def get_versioned_output_info(
    clean_ws_name: str,
    clean_model_name: str,
    existing_filenames: List[str],
    generated_date: Optional[str] = None,
) -> Tuple[Optional[str], str, str]:
    """Resolve latest previous Excel file and next versioned filename matching notebook rules."""
    prev_files, output_filename, version_tag = list_versioned_output_files(
        clean_ws_name, clean_model_name, existing_filenames, generated_date=generated_date
    )
    return (prev_files[0] if prev_files else None), output_filename, version_tag


def load_previous_caches_from_xlsx_bytes(
    xlsx_bytes: bytes,
) -> Tuple[Dict[Tuple[str, str], str], Dict[Tuple[str, str, str, str], str]]:
    """Load cached Measure & Column descriptions from an earlier Data Dictionary workbook."""
    measure_cache: Dict[Tuple[str, str], str] = {}
    column_cache: Dict[Tuple[str, str, str, str], str] = {}
    if not xlsx_bytes:
        return measure_cache, column_cache

    excel_buf = io.BytesIO(xlsx_bytes)
    prev_summary: Dict[str, str] = {}
    try:
        prev_summary_df = pd.read_excel(excel_buf, sheet_name="Model Summary")
        if not prev_summary_df.empty and "Metric" in prev_summary_df.columns and "Value" in prev_summary_df.columns:
            prev_summary = {
                str(r["Metric"]).strip(): "" if pd.isna(r["Value"]) else str(r["Value"]).strip()
                for _, r in prev_summary_df.iterrows()
            }
    except Exception:
        pass

    native_changed = prev_summary.get("Use Native Model Descriptions", "") != str(USE_NATIVE_MODEL_DESCRIPTIONS)

    if not native_changed and prev_summary.get("Measure Prompt Hash", "") == MEASURE_PROMPT_HASH:
        try:
            excel_buf.seek(0)
            prev_measures_df = pd.read_excel(excel_buf, sheet_name="Measures")
            desc_col = (
                "Final Description"
                if "Final Description" in prev_measures_df.columns
                else ("Description" if "Description" in prev_measures_df.columns else None)
            )
            if not prev_measures_df.empty and "Name" in prev_measures_df.columns and desc_col is not None:
                for _, row in prev_measures_df.iterrows():
                    m_name = str(row.get("Name", "")).strip()
                    m_expr = _normalize_formula(row.get("Expression", ""))
                    m_desc = row.get(desc_col, "")
                    if not _is_blank(m_desc):
                        m_desc_str = str(m_desc).strip()
                        if m_desc_str != "Description not available":
                            measure_cache[(m_name, m_expr)] = m_desc_str
        except Exception:
            pass

    if not native_changed and prev_summary.get("Column Prompt Hash", "") == COLUMN_PROMPT_HASH:
        try:
            excel_buf.seek(0)
            prev_columns_df = pd.read_excel(excel_buf, sheet_name="Columns")
            if (
                not prev_columns_df.empty
                and "Table" in prev_columns_df.columns
                and "Name" in prev_columns_df.columns
                and "Description" in prev_columns_df.columns
            ):
                src_col_name = (
                    "Source Column"
                    if "Source Column" in prev_columns_df.columns
                    else ("SourceColumn" if "SourceColumn" in prev_columns_df.columns else None)
                )
                for _, row in prev_columns_df.iterrows():
                    c_table = str(row.get("Table", "")).strip()
                    c_name = str(row.get("Name", "")).strip()
                    c_source = (
                        ""
                        if (src_col_name is None or _is_blank(row.get(src_col_name)))
                        else str(row.get(src_col_name)).strip()
                    )
                    c_expr = _normalize_formula(row.get("Expression", ""))
                    c_desc = row.get("Description", "")
                    if not _is_blank(c_desc):
                        c_desc_str = str(c_desc).strip()
                        if c_desc_str != "Description not available":
                            column_cache[(c_table, c_name, c_source, c_expr)] = c_desc_str
        except Exception:
            pass

    return measure_cache, column_cache


def generate_data_dictionary(
    *,
    model: LoadedModel,
    primary_provider: str,
    primary_key: str,
    primary_model: str,
    fallback_providers: Optional[Dict[str, Tuple[str, List[str]]]] = None,
    cache_store: Optional[Dict[str, Any]] = None,
    measure_table_override: Optional[str] = None,
    display_folders_override: Optional[List[str]] = None,
    column_tables_override: Optional[List[str]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[str, bytes, Dict[str, Any]]:
    """Generate a formatted 5-sheet AI Data Dictionary (.xlsx) for the active semantic model."""
    started_at = time.monotonic()

    def _log(msg: str) -> None:
        if progress_cb:
            progress_cb(msg)

    cb_token = _ACTIVE_PROGRESS_CB.set(_log)
    try:
        candidates = _build_model_candidates(primary_provider, primary_key, primary_model, fallback_providers)
        if not candidates:
            raise ValueError("Configure at least one AI provider API key before generating a data dictionary.")
        return _generate_data_dictionary_inner(
            model=model,
            candidates=candidates,
            cache_store=cache_store,
            measure_table_override=measure_table_override,
            display_folders_override=display_folders_override,
            column_tables_override=column_tables_override,
            started_at=started_at,
            _log=_log,
        )
    finally:
        _ACTIVE_PROGRESS_CB.reset(cb_token)


def _generate_data_dictionary_inner(
    *,
    model: LoadedModel,
    candidates: List[Tuple[str, str, str]],
    cache_store: Optional[Dict[str, Any]],
    measure_table_override: Optional[str],
    display_folders_override: Optional[List[str]],
    column_tables_override: Optional[List[str]],
    started_at: float,
    _log: Callable[[str], None],
) -> Tuple[str, bytes, Dict[str, Any]]:

    tables_df, columns_df, measures_df, relationships_df = _fetch_info_view_frames(model, progress_cb=_log)

    # Pick Measure Table: explicit override > TARGET_MEASURE_TABLE > table containing requested folder > first alphabetical table with measures.
    display_folders_list = (
        _normalize_scope_list(display_folders_override)
        if display_folders_override is not None
        else _normalize_scope_list(TARGET_DISPLAY_FOLDER)
    )
    selected_measure_table = TARGET_MEASURE_TABLE if measure_table_override is None else measure_table_override
    if selected_measure_table == "__ALL__":
        measure_tables_list: List[str] = []
    elif selected_measure_table:
        measure_tables_list = _normalize_scope_list(selected_measure_table)
    elif not measures_df.empty and "Table" in measures_df.columns:
        sorted_m_tables = sorted(
            {str(t).strip() for t in measures_df["Table"].dropna() if not _is_blank(t)},
            key=lambda x: x.casefold(),
        )
        chosen_table = sorted_m_tables[0] if sorted_m_tables else ""
        if display_folders_list and "DisplayFolder" in measures_df.columns:
            for cand_tbl in sorted_m_tables:
                tbl_rows = measures_df[measures_df["Table"].astype(str).str.strip() == cand_tbl]
                if tbl_rows.apply(lambda r: _matches_measure_scope(r, [cand_tbl], display_folders_list), axis=1).any():
                    chosen_table = cand_tbl
                    break
        measure_tables_list = [chosen_table] if chosen_table else []
    else:
        measure_tables_list = []

    col_tables_list = (
        _normalize_scope_list(column_tables_override)
        if column_tables_override is not None
        else _normalize_scope_list(TARGET_COLUMN_TABLE)
    )

    col_scope_label = _format_scope_label(col_tables_list)
    measure_table_label = _format_scope_label(measure_tables_list)
    display_folder_label = _format_scope_label(display_folders_list)

    ws_name = model.workspace_name or ("Local PBIX" if model.source_type == "pbix" else "Power BI Service")
    model_name = model.file_name or "SemanticModel"
    clean_ws = _sanitize_filename_part(ws_name)
    clean_model = _sanitize_filename_part(model_name)
    generated_date = datetime.now(IST_TIMEZONE).strftime("%Y-%m-%d")
    model_cache_key = f"{model.workspace_id}:{model.dataset_id}:{model_name}"

    cached_measure_descriptions, cached_column_descriptions = _load_session_cache(cache_store, model_cache_key)

    lakehouse_name = os.getenv("FABRIC_LAKEHOUSE_NAME", DEFAULT_LAKEHOUSE_NAME).strip() or DEFAULT_LAKEHOUSE_NAME
    doc_ws_hint = os.getenv("FABRIC_DOC_WORKSPACE", "").strip()
    doc_ws_id: Optional[str] = None
    doc_ws_name: str = ""
    lakehouse_id: Optional[str] = None
    output_filename = f"Data_Dictionary_{clean_ws}_{clean_model}_{generated_date}_v1.xlsx"
    version_tag = "v1"
    lakehouse_path = ""

    if model.source_type == "pbi_service" and model.pbi_config and model.workspace_id:
        try:
            loc = resolve_lakehouse_location(
                model.pbi_config,
                model.workspace_id,
                lakehouse_name=lakehouse_name,
                doc_workspace_hint=doc_ws_hint,
            )
            if loc:
                doc_ws_id, resolved_ws_name, lakehouse_id = loc
                doc_ws_name = resolved_ws_name or ws_name
                existing_files = list_lakehouse_files(model.pbi_config, doc_ws_id, lakehouse_id)
                prev_files, output_filename, version_tag = list_versioned_output_files(
                    clean_ws, clean_model, existing_files, generated_date=generated_date
                )
                merged_files = 0
                loaded_m = 0
                loaded_c = 0
                for prev_file in prev_files[:10]:
                    _log(f"Loading cache from Fabric {doc_ws_name}/{lakehouse_name}/Files/{prev_file}...")
                    prev_bytes = download_lakehouse_file(
                        model.pbi_config, doc_ws_id, lakehouse_id, prev_file
                    )
                    lh_m_cache, lh_c_cache = load_previous_caches_from_xlsx_bytes(prev_bytes)
                    # Newest file wins; older partial files fill in items missing from the latest run.
                    for k, v in lh_m_cache.items():
                        if k not in cached_measure_descriptions:
                            cached_measure_descriptions[k] = v
                            loaded_m += 1
                    for k, v in lh_c_cache.items():
                        if k not in cached_column_descriptions:
                            cached_column_descriptions[k] = v
                            loaded_c += 1
                    merged_files += 1
                if merged_files:
                    _log(
                        f"Loaded Fabric cache ({loaded_m} measures, {loaded_c} columns) across {merged_files} previous file(s)."
                    )
            else:
                _log(
                    f"Lakehouse '{lakehouse_name}' not found in accessible workspaces (add Service Principal to the Lakehouse workspace); using session cache + download."
                )
        except Exception as exc:
            doc_ws_id = None
            lakehouse_id = None
            _log(f"OneLake cache skipped ({exc}); using session cache + download.")

    excluded_measure_tables_cf = {t.casefold() for t in measure_tables_list}

    if not tables_df.empty and excluded_measure_tables_cf:
        tables_df = tables_df[
            ~tables_df["Name"].astype(str).str.strip().str.casefold().isin(excluded_measure_tables_cf)
        ].copy()

    if not columns_df.empty and excluded_measure_tables_cf:
        columns_df = columns_df[
            ~columns_df["Table"].astype(str).str.strip().str.casefold().isin(excluded_measure_tables_cf)
        ].copy()

    if not columns_df.empty and col_tables_list:
        allowed_col_tables = {t.casefold() for t in col_tables_list}
        columns_df = columns_df[
            columns_df["Table"].astype(str).str.strip().str.casefold().isin(allowed_col_tables)
        ].copy()

    if not tables_df.empty and col_tables_list:
        allowed_col_tables = {t.casefold() for t in col_tables_list}
        tables_df = tables_df[
            tables_df["Name"].astype(str).str.strip().str.casefold().isin(allowed_col_tables)
        ].copy()

    if not relationships_df.empty and col_tables_list:
        allowed_col_tables = {t.casefold() for t in col_tables_list}
        from_col = "FromTable" if "FromTable" in relationships_df.columns else ""
        to_col = "ToTable" if "ToTable" in relationships_df.columns else ""
        if from_col or to_col:
            mask = pd.Series(False, index=relationships_df.index)
            if from_col:
                mask = mask | relationships_df[from_col].astype(str).str.strip().str.casefold().isin(allowed_col_tables)
            if to_col:
                mask = mask | relationships_df[to_col].astype(str).str.strip().str.casefold().isin(allowed_col_tables)
            relationships_df = relationships_df[mask].copy()

    if not columns_df.empty and EXCLUDE_HIDDEN_COLUMNS and "IsHidden" in columns_df.columns:
        columns_df = columns_df[
            columns_df["IsHidden"].astype(str).str.strip().str.lower() != "true"
        ].copy()

    has_table_filter = bool(col_tables_list)
    has_measure_filter = (
        display_folders_override is not None
        or measure_table_override is not None
    )

    table_only_scope = has_table_filter and not has_measure_filter
    measure_only_scope = has_measure_filter and not has_table_filter

    if measure_only_scope:
        tables_df = tables_df.iloc[0:0].copy()
        columns_df = columns_df.iloc[0:0].copy()
        relationships_df = relationships_df.iloc[0:0].copy()
        col_scope_label = "None (measures-only scope)"

    if table_only_scope:
        measures_df = measures_df.iloc[0:0].copy()
        display_folder_label = "None (table-only scope)"
        measure_table_label = "None (table-only scope)"
    elif not measures_df.empty:
        measures_df = measures_df[
            measures_df.apply(lambda r: _matches_measure_scope(r, measure_tables_list, display_folders_list), axis=1)
        ].copy()

    if not measures_df.empty and EXCLUDE_HIDDEN_MEASURES and "IsHidden" in measures_df.columns:
        measures_df = measures_df[
            measures_df["IsHidden"].astype(str).str.strip().str.lower() != "true"
        ].copy()

    _log(
        f"Scope ready: {len(tables_df)} tables, {len(columns_df)} columns, "
        f"{len(measures_df)} measures (Measure table: {measure_table_label})."
    )

    # --- Column AI Descriptions ---
    col_generated_map: Dict[Tuple[str, str], str] = {}
    col_reused_count = 0
    col_newly_generated_count = 0

    if not columns_df.empty:
        missing_columns: List[Dict[str, Any]] = []
        for _, row in columns_df.iterrows():
            c_table = str(row.get("Table", "")).strip()
            c_name = str(row["Name"]).strip()
            c_source = "" if _is_blank(row.get("Source Column")) else str(row.get("Source Column")).strip()
            c_expr_norm = _normalize_formula(row.get("Expression", ""))

            if USE_NATIVE_MODEL_DESCRIPTIONS and not _is_blank(row.get("Description")):
                continue
            if (c_table, c_name, c_source, c_expr_norm) in cached_column_descriptions:
                col_reused_count += 1
                continue

            col_payload: Dict[str, Any] = {
                "table": c_table,
                "name": c_name,
                "type": "" if _is_blank(row.get("Type")) else str(row.get("Type")).strip(),
                "data_type": "" if _is_blank(row.get("DataType")) else str(row.get("DataType")).strip(),
            }
            if c_source:
                col_payload["source_column"] = c_source
            if c_expr_norm:
                col_payload["formula"] = c_expr_norm
            if str(row.get("IsKey", "")).strip().lower() == "true":
                col_payload["is_key"] = "True"
            missing_columns.append(col_payload)

        if missing_columns:
            grouped: Dict[str, List[Dict[str, Any]]] = {}
            for item in missing_columns:
                grouped.setdefault(item["table"], []).append(item)

            total_batches = sum(len(chunk_by_budget(cols, COLUMN_PROMPT_TEMPLATE)) for cols in grouped.values())
            done_batches = 0
            for table_name, table_cols in grouped.items():
                for batch in chunk_by_budget(table_cols, COLUMN_PROMPT_TEMPLATE):
                    done_batches += 1
                    _log(f"Column AI batch {done_batches}/{total_batches} for '{table_name}' ({len(batch)} cols)...")
                    batch_res = call_llm_with_auto_split(batch, COLUMN_PROMPT_TEMPLATE, candidates)
                    for k, v in batch_res.items():
                        col_generated_map[(table_name, str(k).strip())] = str(v).strip()
            col_newly_generated_count = len(missing_columns)

        def resolve_col_desc(row: pd.Series) -> str:
            c_table = str(row.get("Table", "")).strip()
            c_name = str(row["Name"]).strip()
            c_source = "" if _is_blank(row.get("Source Column")) else str(row.get("Source Column")).strip()
            c_expr_norm = _normalize_formula(row.get("Expression", ""))

            if USE_NATIVE_MODEL_DESCRIPTIONS and not _is_blank(row.get("Description")):
                return str(row.get("Description")).strip()
            if (c_table, c_name, c_source, c_expr_norm) in cached_column_descriptions:
                return cached_column_descriptions[(c_table, c_name, c_source, c_expr_norm)]
            desc = col_generated_map.get((c_table, c_name), "Description not available")
            if desc and desc != "Description not available":
                cached_column_descriptions[(c_table, c_name, c_source, c_expr_norm)] = desc
            return desc

        columns_df["Final Description"] = columns_df.apply(resolve_col_desc, axis=1)

    col_documented_count = 0
    if not columns_df.empty and "Final Description" in columns_df.columns:
        col_documented_count = int(
            (
                ~columns_df["Final Description"].apply(_is_blank)
                & (columns_df["Final Description"] != "Description not available")
            ).sum()
        )

    # --- Measure AI Descriptions ---
    generated_map: Dict[str, str] = {}
    reused_count = 0
    newly_generated_count = 0

    if not measures_df.empty:
        missing_measures: List[Dict[str, Any]] = []
        for _, row in measures_df.iterrows():
            m_name = str(row["Name"]).strip()
            m_expr_norm = _normalize_formula(row.get("Expression", ""))

            if USE_NATIVE_MODEL_DESCRIPTIONS and not _is_blank(row.get("Description")):
                continue
            if (m_name, m_expr_norm) in cached_measure_descriptions:
                reused_count += 1
                continue

            missing_measures.append(
                {
                    "table": str(row.get("Table", "")),
                    "name": m_name,
                    "formula": m_expr_norm,
                }
            )

        if missing_measures:
            m_batches = chunk_by_budget(missing_measures, MEASURE_PROMPT_TEMPLATE)
            for idx, batch in enumerate(m_batches, start=1):
                _log(f"Measure AI batch {idx}/{len(m_batches)} ({len(batch)} measures)...")
                batch_res = call_llm_with_auto_split(batch, MEASURE_PROMPT_TEMPLATE, candidates)
                for k, v in batch_res.items():
                    generated_map[str(k).strip()] = str(v).strip()
            newly_generated_count = len(missing_measures)

        def resolve_meas_desc(row: pd.Series) -> str:
            m_name = str(row["Name"]).strip()
            m_expr_norm = _normalize_formula(row.get("Expression", ""))

            if USE_NATIVE_MODEL_DESCRIPTIONS and not _is_blank(row.get("Description")):
                return str(row.get("Description")).strip()
            if (m_name, m_expr_norm) in cached_measure_descriptions:
                return cached_measure_descriptions[(m_name, m_expr_norm)]
            desc = generated_map.get(m_name, "Description not available")
            if desc and desc != "Description not available":
                cached_measure_descriptions[(m_name, m_expr_norm)] = desc
            return desc

        measures_df["Final Description"] = measures_df.apply(resolve_meas_desc, axis=1)

    documented_count = 0
    if not measures_df.empty and "Final Description" in measures_df.columns:
        documented_count = int(
            (
                ~measures_df["Final Description"].apply(_is_blank)
                & (measures_df["Final Description"] != "Description not available")
            ).sum()
        )

    _save_session_cache(cache_store, model_cache_key, cached_measure_descriptions, cached_column_descriptions)

    columns_for_export = columns_df.drop(columns=["Description"], errors="ignore").rename(
        columns={"Final Description": "Description"}
    )
    measures_for_export = measures_df.drop(columns=["Description"], errors="ignore").rename(
        columns={"Final Description": "Description"}
    )

    tables_export_df = _select_existing_columns(tables_df, TABLE_KEEP_COLS)
    columns_export_df = _select_existing_columns(columns_for_export, COLUMN_KEEP_COLS)
    measures_export_df = _select_existing_columns(measures_for_export, MEASURE_KEEP_COLS)
    relationships_export_df = _select_existing_columns(relationships_df, RELATIONSHIP_KEEP_COLS)

    active_prov_names = ", ".join(dict.fromkeys(p.title() for p, _, _ in candidates))
    elapsed_s = round(time.monotonic() - started_at, 1)
    if elapsed_s >= 60:
        mins = int(elapsed_s // 60)
        rem_s = int(round(elapsed_s % 60))
        duration_label = f"{mins}m {rem_s}s"
    else:
        duration_label = f"{elapsed_s:.1f}s"

    summary_df = pd.DataFrame(
        [
            {"Metric": "Target Workspace", "Value": ws_name},
            {"Metric": "Semantic Model Name", "Value": model_name},
            {"Metric": "Output Filename", "Value": output_filename},
            {"Metric": "Dictionary Version", "Value": version_tag},
            {"Metric": "Generated On (IST)", "Value": datetime.now(IST_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")},
            {"Metric": "Generation Time", "Value": duration_label},
            {"Metric": "Active AI Providers", "Value": active_prov_names},
            {"Metric": "Use Native Model Descriptions", "Value": str(USE_NATIVE_MODEL_DESCRIPTIONS)},
            {"Metric": "Column Table Scope", "Value": col_scope_label},
            {"Metric": "Excluded Measure Table", "Value": measure_table_label},
            {"Metric": "Exclude Hidden Columns", "Value": str(EXCLUDE_HIDDEN_COLUMNS)},
            {"Metric": "Measure Table Scope", "Value": measure_table_label},
            {"Metric": "Display Folder Scope", "Value": display_folder_label},
            {"Metric": "Exclude Hidden Measures", "Value": str(EXCLUDE_HIDDEN_MEASURES)},
            {"Metric": "Measure Prompt Hash", "Value": MEASURE_PROMPT_HASH},
            {"Metric": "Column Prompt Hash", "Value": COLUMN_PROMPT_HASH},
            {"Metric": "Total Tables", "Value": len(tables_export_df)},
            {"Metric": "Columns In Scope", "Value": len(columns_export_df)},
            {"Metric": "Columns Reused From Previous Version", "Value": col_reused_count},
            {"Metric": "Columns Newly Generated by AI", "Value": col_newly_generated_count},
            {"Metric": "Total Columns With Descriptions", "Value": col_documented_count},
            {"Metric": "Measures In Scope", "Value": len(measures_export_df)},
            {"Metric": "Measures Reused From Previous Version", "Value": reused_count},
            {"Metric": "Measures Newly Generated by AI", "Value": newly_generated_count},
            {"Metric": "Total Measures With Descriptions", "Value": documented_count},
            {"Metric": "Total Relationships", "Value": len(relationships_export_df)},
        ]
    )

    _log("Formatting 5-sheet Excel workbook...")
    xlsx_bytes = _render_xlsx_bytes(
        summary_df=summary_df,
        tables_export_df=tables_export_df,
        columns_export_df=columns_export_df,
        measures_export_df=measures_export_df,
        relationships_export_df=relationships_export_df,
    )

    if lakehouse_id and doc_ws_id and model.pbi_config:
        try:
            _log(f"Saving to Fabric {doc_ws_name}/{lakehouse_name}/Files/{output_filename}...")
            upload_lakehouse_file(
                model.pbi_config,
                doc_ws_id,
                lakehouse_id,
                output_filename,
                xlsx_bytes,
            )
            lakehouse_path = f"{doc_ws_name}/{lakehouse_name}/Files/{output_filename}"
        except Exception as exc:
            _log(f"OneLake upload skipped ({exc}); Excel is still ready for browser download.")

    stats = {
        "output_filename": output_filename,
        "version": version_tag,
        "lakehouse_path": lakehouse_path,
        "measure_table": measure_table_label,
        "duration_seconds": elapsed_s,
        "duration_label": duration_label,
        "tables": int(len(tables_export_df)),
        "columns": int(len(columns_export_df)),
        "columns_ai": int(col_newly_generated_count),
        "columns_reused": int(col_reused_count),
        "measures": int(len(measures_export_df)),
        "measures_ai": int(newly_generated_count),
        "measures_reused": int(reused_count),
        "relationships": int(len(relationships_export_df)),
    }
    return output_filename, xlsx_bytes, stats
