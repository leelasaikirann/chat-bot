"""Multi-provider LLM analyst (Gemini, Groq, OpenRouter, Ollama) and safe local Pandas execution."""

from __future__ import annotations

import ast
import datetime
import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple

import numpy as np
import pandas as pd
import requests
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

DEFAULT_GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
]

DEFAULT_MODELS_BY_PROVIDER: Dict[str, List[str]] = {
    "gemini": DEFAULT_GEMINI_MODELS,
    "groq": [
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
        "openai/gpt-oss-20b",
        "llama-3.3-70b-versatile",
        "llama-3.1-8b-instant",
    ],
    "openrouter": [
        "openrouter/free",
        "meta-llama/llama-3.2-3b-instruct:free",
    ],
    "ollama": [
        "qwen3.5:9b",
        "qwen2.5-coder:7b",
        "gemma4:12b",
    ],
}

GEMINI_SKIP_SUBSTRINGS = (
    "-image",
    "nano-banana",
    "omni-",
    "-tts",
    "-audio",
    "embedding",
    "robotics",
    "computer-use",
    "deep-research",
)

GEMINI_ZERO_QUOTA_MODELS = {
    "gemini-4-neon",
}

GROQ_SKIP_SUBSTRINGS = (
    "whisper",
    "guard",
    "orpheus",
    "tts",
    "compound",
)

_MODEL_COOLDOWN: Dict[Tuple[str, str], float] = {}
_COOLDOWN_LOCK = threading.Lock()

OPENAI_COMPAT_BASE_URLS: Dict[str, str] = {
    "groq": "https://api.groq.com/openai/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "ollama": "http://localhost:11434/v1",
}

BLOCKED_CALL_NAMES = {
    "eval",
    "exec",
    "compile",
    "open",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "dir",
    "input",
    "breakpoint",
}

SAFE_BUILTINS = {
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "range": range,
    "round": round,
    "set": set,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "True": True,
    "False": False,
    "None": None,
}


class ChartSpec(BaseModel):
    """Optional chart specification generated alongside tabular results."""

    chart_type: Literal["none", "bar", "line", "area", "pie", "scatter"] = Field(
        default="none",
        description="Best visual for the result table, or 'none' if not chartable.",
    )
    x_col: str = Field(default="", description="Exact column name in `result` for the X axis or categories.")
    y_col: str = Field(default="", description="Exact numeric column name in `result` for the Y axis or values.")
    series_col: str = Field(
        default="",
        description="Optional column name in `result` used to split/color multiple series.",
    )
    title: str = Field(default="", description="Short descriptive chart title.")


class QueryPlan(BaseModel):
    """Structured response returned by the LLM for a user data question."""

    needs_code: bool = Field(
        description="True when Pandas computation is needed on the tables; False for pure metadata or schema questions."
    )
    python_code: str = Field(
        default="",
        description="Python/Pandas code using `tables` dict that assigns the final output to `result`.",
    )
    explanation: str = Field(
        description="Short explanation of the approach, or direct answer if needs_code is False."
    )
    chart: Optional[ChartSpec] = Field(
        default=None,
        description="Optional chart configuration when `result` is a multi-row table.",
    )
    follow_ups: List[str] = Field(
        default_factory=list,
        description="2 or 3 short clickable user prompts written from the user's point of view (for example, 'Show total inventory value by plant'). Never ask the user 'Would you like...' or 'Do you want...'.",
    )


@dataclass
class AnalysisResult:
    """Result of answering one user question."""

    answer_text: str
    python_code: str
    result_data: Any
    chart: Optional[ChartSpec] = None
    follow_ups: List[str] = field(default_factory=list)
    error: Optional[str] = None
    used_provider: str = ""
    used_model: str = ""
    fallback_note: str = ""


def validate_safe_code(code: str) -> None:
    """Validate LLM-generated Python code before executing locally."""
    tree = ast.parse(code, mode="exec")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            raise ValueError("Imports are not allowed in generated query code.")
        if isinstance(node, ast.Attribute) and node.attr.startswith("__"):
            raise ValueError(f"Access to dunder attribute '{node.attr}' is blocked.")
        if isinstance(node, ast.Name) and node.id.startswith("__"):
            raise ValueError(f"Access to dunder name '{node.id}' is blocked.")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in BLOCKED_CALL_NAMES:
                raise ValueError(f"Call to '{node.func.id}' is blocked.")


def execute_pandas_code(code: str, tables: Dict[str, pd.DataFrame]) -> Any:
    """Execute validated Pandas code against loaded tables and return `result`."""
    validate_safe_code(code)

    local_tables = {name: df.copy(deep=False) for name, df in tables.items()}
    env: Dict[str, Any] = {
        "__builtins__": SAFE_BUILTINS,
        "pd": pd,
        "np": np,
        "math": math,
        "datetime": datetime,
        "tables": local_tables,
    }
    exec(compile(ast.parse(code, mode="exec"), "<query>", "exec"), env, env)
    if "result" not in env:
        raise ValueError("Generated code did not assign a `result` variable.")
    return env["result"]


def format_result_preview(result: Any, max_rows: int = 30) -> str:
    """Format a query result compactly for optional LLM summarization."""
    if isinstance(result, pd.DataFrame):
        total = len(result)
        preview = result.head(max_rows).to_string(index=False)
        if total > max_rows:
            return f"DataFrame ({total} total rows, showing top {max_rows}):\n{preview}"
        return f"DataFrame ({total} rows):\n{preview}"
    if isinstance(result, pd.Series):
        return format_result_preview(result.reset_index(), max_rows=max_rows)
    return str(result)


def parse_query_plan(raw_text: str) -> QueryPlan:
    """Parse a QueryPlan from raw JSON or fenced markdown JSON text."""
    text = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence_match:
        text = fence_match.group(1)
    else:
        brace_start = text.find("{")
        brace_end = text.rfind("}")
        if brace_start != -1 and brace_end > brace_start:
            text = text[brace_start : brace_end + 1]
    data = json.loads(text)
    return QueryPlan.model_validate(data)


def list_available_models(api_key: str, provider: str = "gemini") -> List[str]:
    """Fetch available models for a provider, falling back to defaults."""
    models, _ = verify_and_list_models(api_key, provider=provider)
    return models


def is_model_in_cooldown(provider: str, model_name: str) -> bool:
    key = (provider.strip().lower(), model_name.strip())
    with _COOLDOWN_LOCK:
        until = _MODEL_COOLDOWN.get(key, 0.0)
        if until <= time.time():
            _MODEL_COOLDOWN.pop(key, None)
            return False
        return True


def mark_model_cooldown(provider: str, model_name: str, seconds: int) -> None:
    if seconds <= 0:
        return
    key = (provider.strip().lower(), model_name.strip())
    with _COOLDOWN_LOCK:
        _MODEL_COOLDOWN[key] = time.time() + seconds


def filter_active_models(provider: str, models: List[str]) -> List[str]:
    p = provider.strip().lower()
    cleaned: List[str] = []
    seen: set[str] = set()
    for m in models:
        name = str(m).strip()
        if not name or name in seen:
            continue
        lower = name.lower()
        if p == "gemini":
            if name in GEMINI_ZERO_QUOTA_MODELS or any(s in lower for s in GEMINI_SKIP_SUBSTRINGS):
                continue
        elif p == "groq":
            if any(s in lower for s in GROQ_SKIP_SUBSTRINGS):
                continue
        seen.add(name)
        cleaned.append(name)
    return cleaned


def verify_and_list_models(
    api_key: str,
    provider: str = "gemini",
) -> Tuple[List[str], Optional[str]]:
    """Verify credentials for the given provider and return active chat models and optional error."""
    defaults = filter_active_models(provider, list(DEFAULT_MODELS_BY_PROVIDER.get(provider, DEFAULT_GEMINI_MODELS)))

    if provider == "gemini":
        try:
            client = genai.Client(api_key=api_key)
            names: List[str] = []
            for model in client.models.list():
                name = getattr(model, "name", "") or ""
                methods = getattr(model, "supported_actions", None) or getattr(
                    model, "supported_generation_methods", None
                ) or []
                short_name = name.removeprefix("models/")
                if "gemini" in short_name.lower() and (
                    not methods or any("generateContent" in m for m in methods)
                ):
                    names.append(short_name)
            filtered = filter_active_models("gemini", sorted(set(names)))
            if not filtered:
                return defaults, None
            prioritized = [m for m in defaults if m in filtered]
            remaining = [m for m in filtered if m not in prioritized]
            return prioritized + remaining, None
        except Exception as exc:
            return defaults, str(exc)

    base_url = OPENAI_COMPAT_BASE_URLS.get(provider)
    if not base_url:
        return defaults, f"Unsupported provider: {provider}"

    headers: Dict[str, str] = {}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"

    try:
        resp = requests.get(f"{base_url}/models", headers=headers, timeout=15)
        if not resp.ok:
            msg = _extract_http_error(resp)
            return defaults, msg
        payload = resp.json()
        raw_items = [item for item in payload.get("data", []) if item.get("id")]
        raw_ids = [item["id"] for item in raw_items if item.get("active", True) is not False]

        if provider == "openrouter":
            free_ids = sorted(
                {m for m in raw_ids if m == "openrouter/free" or m.endswith(":free")}
            )
            if "openrouter/free" in free_ids:
                free_ids.remove("openrouter/free")
                free_ids.insert(0, "openrouter/free")
            elif raw_ids:
                free_ids.insert(0, "openrouter/free")
            return (free_ids or defaults), None

        if provider == "groq":
            chat_ids = filter_active_models("groq", sorted(set(raw_ids)))
            prioritized = [m for m in defaults if m in chat_ids]
            remaining = [m for m in chat_ids if m not in prioritized]
            return (prioritized + remaining) or defaults, None

        return (sorted(set(raw_ids)) or defaults), None
    except Exception as exc:
        return defaults, str(exc)


def _extract_http_error(resp: requests.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict) and "error" in data:
            err = data["error"]
            if isinstance(err, dict):
                return f"HTTP {resp.status_code}: {err.get('message', resp.text)}"
            return f"HTTP {resp.status_code}: {err}"
    except Exception:
        pass
    return f"HTTP {resp.status_code}: {resp.text[:300]}"


DEFAULT_OUTPUT_INSTRUCTIONS = (
    "Write in plain, natural human language.\n"
    "Avoid buzzwords, corporate jargon, filler phrases, and em dashes. "
    "Use simple commas, periods, or parentheses instead.\n"
    "Start with the direct answer in the first sentence.\n"
    "Format currency with $ and comma separators, rounded to 2 decimal places (example: $1,234.56).\n"
    "Format counts and quantities as whole numbers with comma separators (example: 1,250 units).\n"
    "Format percentages with 2 decimal places (example: 14.25%).\n"
    "Format dates as Mon DD, YYYY (example: Dec 24, 2026).\n"
    "When listing items, put a blank line before the list and put every item on its own new line.\n"
    "Never show raw words like NaN, None, null, or Empty DataFrame. Use N/A or plain text instead.\n"
    "Use only the numbers in the computed result. Do not guess causes that are not in the data.\n"
    "Keep the written answer brief when a table or chart already shows the details."
)


def _compose_output_instructions(glossary: str = "") -> str:
    """Combine built-in style rules, optional env defaults, and per-user notes."""
    parts: List[str] = [DEFAULT_OUTPUT_INSTRUCTIONS]
    env_rules = os.getenv("CUSTOM_INSTRUCTIONS", "").strip()
    if env_rules:
        parts.append(env_rules)
    user_notes = glossary.strip()
    if user_notes:
        parts.append(user_notes)
    return "\n".join(parts)


def _build_planner_system_prompt(
    schema_prompt: str,
    glossary: str,
    include_json_schema: bool,
    planner_mode: str = "pandas",
) -> str:
    instructions_text = _compose_output_instructions(glossary)
    glossary_block = f"\n### OUTPUT STYLE & BUSINESS NOTES\n{instructions_text}\n"
    code_field_desc = (
        "string of executable DAX query starting with EVALUATE (empty string if needs_code is false)"
        if planner_mode == "dax"
        else "string of Python/Pandas code (empty string if needs_code is false)"
    )
    json_block = ""
    if include_json_schema:
        json_block = f"""
### OUTPUT FORMAT
Respond ONLY with a valid JSON object matching these keys:
{{
  "needs_code": true or false,
  "python_code": "{code_field_desc}",
  "explanation": "short explanation of the approach, or the direct answer if needs_code is false",
  "chart": {{
    "chart_type": "none | bar | line | area | pie | scatter",
    "x_col": "exact column name in result for X axis/labels",
    "y_col": "exact numeric column name in result for Y axis/values",
    "series_col": "optional grouping column name or empty string",
    "title": "short chart title"
  }},
  "follow_ups": ["2 or 3 short clickable prompts written AS the user asking the chatbot (never 'Would you like...' or 'Do you want...')"]
}}
"""
    if planner_mode == "dax":
        return f"""You are a Power BI analyst assistant answering questions by writing valid DAX queries to run against a live Power BI Semantic Model via the Power BI executeQueries REST API.

{schema_prompt}
{glossary_block}
### RULES FOR WRITING DAX QUERIES (put the query inside `python_code`)
1. Every executable query MUST return a table and start with `EVALUATE` (optionally preceded by `DEFINE` variables/measures if needed).
2. Always qualify columns as `'TableName'[ColumnName]` and reference existing measures as `[MeasureName]`.
3. For a single scalar KPI or measure answer, wrap it in `EVALUATE ROW("Result", [MeasureName])` or `EVALUATE ROW("Total", SUM('Table'[Column]))`.
4. For grouped breakdowns, prefer `SUMMARIZECOLUMNS('Table'[GroupCol], "MetricName", [Measure])` and add `ORDER BY` or `TOPN(...)` when asked for top/bottom or trends.
5. NEVER use `INFO.*`, `INFO.VIEW.*`, `$SYSTEM`, or DMV functions because the executeQueries REST API blocks them.
6. If the question is purely about model metadata (for example, listing tables, columns, display folders, or DAX measures), set `needs_code=false`, leave `python_code=""`, and answer directly from the schema above in `explanation`.
7. Whenever the DAX query will return 2 or more rows with at least one numeric column, populate `chart` with the best matching `chart_type`, `x_col`, `y_col`, and `title` using the clean output column names (for example `"Region"`, `"Total Revenue"` without table prefixes).
8. Always suggest 2 or 3 short, specific clickable prompts in `follow_ups` using only real tables/columns/measures from the schema above (never include raw data values). Write every item FROM the user TO the chatbot as an action or question (example: "Show total inventory value by plant", "Compare quantity on hand with inventory value by category"). Never write bot-to-user questions like "Would you like...", "Do you want...", "Do you need...", or "Which ... would you like...".
{json_block}"""

    return f"""You are a data analyst assistant answering questions about a Power BI model loaded into Python as a dictionary of Pandas DataFrames named `tables`.

{schema_prompt}
{glossary_block}
### RULES FOR WRITING PYTHON CODE
1. Do NOT use any `import` statements. `pd` (pandas), `np` (numpy), `math`, `datetime`, and `tables` are already available.
2. Access tables via `tables["ExactTableName"]`.
3. Do NOT modify the original DataFrames in place (avoid `inplace=True`).
4. Assign your final answer (a DataFrame, Series, scalar number, or short string) to a variable named `result`.
5. Keep column names clean and readable in `result` (use `.reset_index()` after groupby when returning a table).
6. Handle date columns safely with `pd.to_datetime(..., errors="coerce")` if needed, and handle division by zero safely.
7. If the user asks about DAX measures listed above, replicate that measure's calculation logic accurately in Pandas using the model relationships.
8. If the question is purely about the model structure (for example, listing tables or measures), set `needs_code=false` and answer directly in `explanation`.
9. Whenever `result` will be a table with 2 or more rows and at least one numeric column, populate `chart` with the best matching `chart_type`, `x_col`, `y_col`, and `title` (use `line` or `area` for time trends, `pie` for shares of 8 or fewer items, `scatter` for two numeric metrics, `bar` for category comparisons).
10. Always suggest 2 or 3 short, specific clickable prompts in `follow_ups` using only real tables/columns/measures from the schema above (never include raw data values). Write every item FROM the user TO the chatbot as an action or question (example: "Show total sales by region", "List top 10 products by profit"). Never write bot-to-user questions like "Would you like...", "Do you want...", "Do you need...", or "Which ... would you like...".
{json_block}"""


def _build_history_context(history: List[Dict[str, str]], max_turns: int = 4) -> str:
    recent = history[-max_turns * 2 :]
    if not recent:
        return ""
    lines = ["Recent conversation (questions and logic only, no raw data):"]
    for msg in recent:
        role = msg.get("role", "user")
        content = msg.get("content", "")
        code = msg.get("code", "")
        lines.append(f"{role.upper()}: {content}")
        if code:
            lines.append(f"CODE USED:\n{code}")
    return "\n".join(lines) + "\n\n"


def _call_openai_compat(
    provider: str,
    api_key: str,
    model_name: str,
    system_prompt: str,
    user_prompt: str,
    expect_json: bool,
    temperature: float,
) -> str:
    base_url = OPENAI_COMPAT_BASE_URLS[provider]
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    if provider == "openrouter":
        headers["HTTP-Referer"] = "http://127.0.0.1:8000"
        headers["X-Title"] = "Power BI Local Chatbot"

    body: Dict[str, Any] = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
    }
    if expect_json:
        body["response_format"] = {"type": "json_object"}

    resp = requests.post(f"{base_url}/chat/completions", headers=headers, json=body, timeout=90)
    if not resp.ok and expect_json and resp.status_code == 400:
        # Some OpenRouter :free or Ollama models reject response_format; retry without it.
        body.pop("response_format", None)
        resp = requests.post(f"{base_url}/chat/completions", headers=headers, json=body, timeout=90)

    if not resp.ok:
        raise RuntimeError(_extract_http_error(resp))

    data = resp.json()
    return data["choices"][0]["message"]["content"]


def _generate_plan(
    provider: str,
    api_key: str,
    model_name: str,
    schema_prompt: str,
    glossary: str,
    user_prompt: str,
    planner_mode: str = "pandas",
) -> QueryPlan:
    if provider == "gemini":
        client = genai.Client(api_key=api_key)
        system_prompt = _build_planner_system_prompt(
            schema_prompt,
            glossary,
            include_json_schema=False,
            planner_mode=planner_mode,
        )
        resp = client.models.generate_content(
            model=model_name,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=QueryPlan,
                temperature=0.1,
            ),
        )
        return QueryPlan.model_validate_json(resp.text)

    system_prompt = _build_planner_system_prompt(
        schema_prompt,
        glossary,
        include_json_schema=True,
        planner_mode=planner_mode,
    )
    raw = _call_openai_compat(
        provider=provider,
        api_key=api_key,
        model_name=model_name,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        expect_json=True,
        temperature=0.1,
    )
    return parse_query_plan(raw)


def _generate_summary(
    provider: str,
    api_key: str,
    model_name: str,
    question: str,
    result_data: Any,
    glossary: str = "",
) -> str:
    preview = format_result_preview(result_data)
    instructions_text = _compose_output_instructions(glossary)
    summary_prompt = (
        f"User question: {question}\n\n"
        f"Computed result from Power BI data:\n{preview}\n\n"
        f"Follow these output instructions:\n{instructions_text}\n\n"
        "Write a clear, concise answer directly addressing the question using only the numbers above."
    )
    if provider == "gemini":
        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=model_name,
            contents=summary_prompt,
            config=types.GenerateContentConfig(temperature=0.2),
        )
        return resp.text.strip()

    raw = _call_openai_compat(
        provider=provider,
        api_key=api_key,
        model_name=model_name,
        system_prompt=f"You summarize tabular query results clearly and concisely.\n{instructions_text}",
        user_prompt=summary_prompt,
        expect_json=False,
        temperature=0.2,
    )
    return raw.strip()


_BOT_TO_USER_RE = re.compile(
    r"^\s*(would you like|do you want|do you need|what .* would you|which .* would you|should i|can i help|let me know if|please specify)",
    flags=re.IGNORECASE,
)


def _clean_follow_ups(items: Optional[List[str]]) -> List[str]:
    """Keep up to 3 short user-clickable prompts and drop bot-to-user questions."""
    cleaned: List[str] = []
    for raw in items or []:
        text = str(raw).strip()
        if not text:
            continue
        if _BOT_TO_USER_RE.search(text):
            continue
        cleaned.append(text)
        if len(cleaned) >= 3:
            break
    return cleaned


def _fit_schema_prompt(
    schema_prompt: str,
    question: str,
    glossary: str = "",
    max_chars: int = 14000,
) -> str:
    """Keep oversized schema prompts under tight free-tier TPM limits by prioritizing relevant tables."""
    if len(schema_prompt) <= max_chars:
        return schema_prompt

    # Split into header + table sections (`\nTable ` or `\n### `)
    rel_idx = schema_prompt.find("\n### RELATIONSHIPS")
    rel_block = schema_prompt[rel_idx:] if rel_idx != -1 else ""
    body = schema_prompt[:rel_idx] if rel_idx != -1 else schema_prompt

    chunks = re.split(r"\n(?=Table [`'])", body)
    header = chunks[0] if chunks else ""
    table_blocks = chunks[1:] if len(chunks) > 1 else []
    if not table_blocks:
        return schema_prompt[:max_chars] + "\n... [schema truncated for token limit]"

    query_tokens = {
        tok for tok in re.findall(r"[a-z0-9_]{2,}", f"{question} {glossary}".lower())
    }

    scored: List[Tuple[int, int, str, str]] = []
    for idx, block in enumerate(table_blocks):
        first_line = block.splitlines()[0] if block else ""
        lower_block = block.lower()
        score = sum(3 if tok in first_line.lower() else 1 for tok in query_tokens if tok in lower_block)
        # Slightly prefer blocks that define measures.
        if "Measures:" in block:
            score += 1
        scored.append((score, -idx, first_line, block))

    scored.sort(reverse=True)

    budget = max_chars - len(header) - min(len(rel_block), 2500) - 400
    selected_indices: List[int] = []
    omitted_names: List[str] = []
    used = 0
    for _, neg_idx, first_line, block in scored:
        idx = -neg_idx
        cost = len(block) + 2
        if used + cost <= budget or not selected_indices:
            selected_indices.append(idx)
            used += cost
        else:
            omitted_names.append(first_line.rstrip(":"))

    selected_set = set(selected_indices)
    ordered_blocks = [
        table_blocks[i][:budget] if len(table_blocks[i]) > budget else table_blocks[i]
        for i in range(len(table_blocks))
        if i in selected_set
    ]
    parts = [header] + ordered_blocks
    if omitted_names:
        parts.append(f"\nOther tables omitted for token budget ({len(omitted_names)}): {', '.join(omitted_names[:40])}")
    if rel_block:
        parts.append(rel_block[:2500])
    result = "\n\n".join(p for p in parts if p).strip()
    return result[:max_chars] if len(result) > max_chars else result


def _classify_llm_error(exc: Exception) -> Tuple[bool, bool, int]:
    """Return (provider_key_broken, retryable, cooldown_seconds)."""
    msg = str(exc).lower()
    if any(
        tok in msg
        for tok in ("api_key_invalid", "api key not valid", "invalid api key", "http 401", "unauthorized")
    ):
        return True, True, 0
    if any(
        tok in msg
        for tok in (
            "limit: 0",
            "model_not_found",
            "decommissioned",
            "http 404",
            "does not exist",
            "not found",
            "not supported for generatecontent",
        )
    ):
        return False, True, 3600
    if any(
        tok in msg
        for tok in (
            "429",
            "resource_exhausted",
            "rate limit",
            "rate_limit",
            "quota",
            "413",
            "request too large",
            "tokens per minute",
            "context_length",
        )
    ):
        return False, True, 60
    if any(tok in msg for tok in ("500", "502", "503", "504", "timeout", "timed out", "overloaded", "connection")):
        return False, True, 15
    return False, True, 10


def _build_model_candidates(
    primary_provider: str,
    primary_key: str,
    primary_model: str,
    fallback_providers: Optional[Dict[str, Tuple[str, List[str]]]] = None,
) -> List[Tuple[str, str, str]]:
    """Build ordered (provider, api_key, model) candidates starting with the selected model."""
    p_map: Dict[str, Tuple[str, List[str]]] = dict(fallback_providers or {})
    if primary_provider not in p_map:
        p_map[primary_provider] = (primary_key, list(DEFAULT_MODELS_BY_PROVIDER.get(primary_provider, [])))

    candidates: List[Tuple[str, str, str]] = []
    seen: set[Tuple[str, str]] = set()

    def _add(prov: str, key: str, model: str, allow_cooldown: bool = False) -> None:
        m = str(model).strip()
        if not m or (prov, m) in seen:
            return
        if not allow_cooldown and is_model_in_cooldown(prov, m):
            return
        seen.add((prov, m))
        candidates.append((prov, key, m))

    # Always try the user's explicit primary selection first.
    if primary_model:
        _add(primary_provider, primary_key, primary_model, allow_cooldown=True)

    provider_order = [primary_provider] + [
        p for p in ("gemini", "groq", "openrouter", "ollama") if p != primary_provider and p in p_map
    ]
    for prov in provider_order:
        key, model_list = p_map.get(prov, ("", []))
        if prov != "ollama" and not str(key or "").strip():
            continue
        combined = filter_active_models(
            prov,
            list(model_list) + list(DEFAULT_MODELS_BY_PROVIDER.get(prov, [])),
        )
        for m in combined:
            _add(prov, key, m, allow_cooldown=False)

    return candidates


def _invoke_with_fallback(
    *,
    candidates: List[Tuple[str, str, str]],
    schema_prompt: str,
    question: str,
    glossary: str,
    runner: Any,
    max_attempts: int = 8,
) -> Tuple[Any, str, str]:
    """Run an LLM call across fallback candidates until one succeeds."""
    fitted_cache: Dict[str, str] = {}
    broken_providers: set[str] = set()
    errors: List[str] = []
    attempts = 0

    for prov, key, model in candidates:
        if prov in broken_providers:
            continue
        if attempts >= max_attempts:
            break
        attempts += 1

        if prov not in fitted_cache:
            max_chars = 14000 if prov == "groq" else 48000
            fitted_cache[prov] = _fit_schema_prompt(schema_prompt, question, glossary=glossary, max_chars=max_chars)

        try:
            res = runner(prov, key, model, fitted_cache[prov])
            return res, prov, model
        except Exception as exc:
            provider_broken, retryable, cooldown_s = _classify_llm_error(exc)
            if provider_broken:
                broken_providers.add(prov)
            elif cooldown_s > 0:
                mark_model_cooldown(prov, model, cooldown_s)
            errors.append(f"{prov}/{model}: {exc}")
            if not retryable:
                break

    summary = errors[-1] if len(errors) == 1 else " | ".join(errors[:4])
    raise RuntimeError(summary or "No available models succeeded.")


def _run_planned_query(
    *,
    api_key: str,
    model_name: str,
    question: str,
    schema_prompt: str,
    executor: Any,
    history: List[Dict[str, str]],
    glossary: str,
    schema_only_privacy: bool,
    provider: str,
    planner_mode: str,
    retry_hint: str,
    error_prefix: str,
    fallback_providers: Optional[Dict[str, Tuple[str, List[str]]]] = None,
) -> AnalysisResult:
    history_context = _build_history_context(history)
    user_prompt = f"{history_context}Current question: {question}"

    candidates = _build_model_candidates(provider, api_key, model_name, fallback_providers)
    plan, used_provider, used_model = _invoke_with_fallback(
        candidates=candidates,
        schema_prompt=schema_prompt,
        question=question,
        glossary=glossary,
        runner=lambda prov, key, mod, sch: _generate_plan(
            provider=prov,
            api_key=key,
            model_name=mod,
            schema_prompt=sch,
            glossary=glossary,
            user_prompt=user_prompt,
            planner_mode=planner_mode,
        ),
    )
    clean_follow_ups = _clean_follow_ups(plan.follow_ups)

    def _fallback_note(final_prov: str, final_mod: str) -> str:
        if (final_prov, final_mod) == (provider, model_name):
            return ""
        return f"Auto-switched from {provider}/{model_name} to {final_prov}/{final_mod}"

    if not plan.needs_code or not plan.python_code.strip():
        return AnalysisResult(
            answer_text=plan.explanation,
            python_code="",
            result_data=None,
            follow_ups=clean_follow_ups,
            used_provider=used_provider,
            used_model=used_model,
            fallback_note=_fallback_note(used_provider, used_model),
        )

    code = plan.python_code.strip()
    result_data: Any = None

    for attempt in range(2):
        try:
            result_data = executor(code)
            break
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt == 1:
                return AnalysisResult(
                    answer_text=f"{error_prefix}: {last_error}",
                    python_code=code,
                    result_data=None,
                    error=last_error,
                    used_provider=used_provider,
                    used_model=used_model,
                    fallback_note=_fallback_note(used_provider, used_model),
                )
            retry_prompt = (
                f"{user_prompt}\n\n"
                f"Your previous query/code failed with this error:\n{last_error}\n\n"
                f"Previous code:\n{code}\n\n"
                f"{retry_hint}"
            )
            retry_candidates = _build_model_candidates(used_provider, api_key if used_provider == provider else (fallback_providers or {}).get(used_provider, (api_key, []))[0], used_model, fallback_providers)
            plan, used_provider, used_model = _invoke_with_fallback(
                candidates=retry_candidates,
                schema_prompt=schema_prompt,
                question=question,
                glossary=glossary,
                runner=lambda prov, key, mod, sch: _generate_plan(
                    provider=prov,
                    api_key=key,
                    model_name=mod,
                    schema_prompt=sch,
                    glossary=glossary,
                    user_prompt=retry_prompt,
                    planner_mode=planner_mode,
                ),
            )
            code = plan.python_code.strip()

    clean_follow_ups = _clean_follow_ups(plan.follow_ups)

    if schema_only_privacy:
        return AnalysisResult(
            answer_text=plan.explanation,
            python_code=code,
            result_data=result_data,
            chart=plan.chart,
            follow_ups=clean_follow_ups,
            used_provider=used_provider,
            used_model=used_model,
            fallback_note=_fallback_note(used_provider, used_model),
        )

    summary_candidates = _build_model_candidates(
        used_provider,
        api_key if used_provider == provider else (fallback_providers or {}).get(used_provider, (api_key, []))[0],
        used_model,
        fallback_providers,
    )
    summary, used_provider, used_model = _invoke_with_fallback(
        candidates=summary_candidates,
        schema_prompt=schema_prompt,
        question=question,
        glossary=glossary,
        runner=lambda prov, key, mod, _sch: _generate_summary(
            provider=prov,
            api_key=key,
            model_name=mod,
            question=question,
            result_data=result_data,
            glossary=glossary,
        ),
    )
    return AnalysisResult(
        answer_text=summary,
        python_code=code,
        result_data=result_data,
        chart=plan.chart,
        follow_ups=clean_follow_ups,
        used_provider=used_provider,
        used_model=used_model,
        fallback_note=_fallback_note(used_provider, used_model),
    )


def ask_question(
    api_key: str,
    model_name: str,
    question: str,
    schema_prompt: str,
    tables: Dict[str, pd.DataFrame],
    history: List[Dict[str, str]],
    glossary: str = "",
    schema_only_privacy: bool = True,
    provider: str = "gemini",
    fallback_providers: Optional[Dict[str, Tuple[str, List[str]]]] = None,
) -> AnalysisResult:
    """Plan, execute locally, and optionally summarize a question against the PBIX model."""
    return _run_planned_query(
        api_key=api_key,
        model_name=model_name,
        question=question,
        schema_prompt=schema_prompt,
        executor=lambda code: execute_pandas_code(code, tables),
        history=history,
        glossary=glossary,
        schema_only_privacy=schema_only_privacy,
        provider=provider,
        planner_mode="pandas",
        retry_hint="Fix the code using only the available `tables`, `pd`, `np`, `math`, and `datetime`.",
        error_prefix="Could not execute the generated query",
        fallback_providers=fallback_providers,
    )


def ask_dax_question(
    api_key: str,
    model_name: str,
    question: str,
    schema_prompt: str,
    dax_executor: Any,
    history: List[Dict[str, str]],
    glossary: str = "",
    schema_only_privacy: bool = True,
    provider: str = "gemini",
    fallback_providers: Optional[Dict[str, Tuple[str, List[str]]]] = None,
) -> AnalysisResult:
    """Plan, execute via Power BI REST executeQueries, and optionally summarize a DAX question."""
    return _run_planned_query(
        api_key=api_key,
        model_name=model_name,
        question=question,
        schema_prompt=schema_prompt,
        executor=dax_executor,
        history=history,
        glossary=glossary,
        schema_only_privacy=schema_only_privacy,
        provider=provider,
        planner_mode="dax",
        retry_hint="Fix the DAX query using only the tables, columns, and measures from the schema.",
        error_prefix="Could not execute the generated DAX query",
        fallback_providers=fallback_providers,
    )
