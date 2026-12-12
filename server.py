"""FastAPI backend for the local Power BI (.pbix) chatbot."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import hmac
import math
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from chat_store import ChatStore
from gemini_analyst import (
    DEFAULT_MODELS_BY_PROVIDER,
    ChartSpec,
    ask_question,
    verify_and_list_models,
)
from pbix_loader import LoadedModel, load_pbix
from settings_store import (
    DEFAULT_MODEL_BY_PROVIDER,
    PROVIDER_ENV_VARS,
    AppPreferences,
    load_all_api_keys,
    load_preferences,
    mask_api_key,
    save_api_key_to_env,
    save_preferences,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
WATCHED_FILES = (
    BASE_DIR / "server.py",
    BASE_DIR / "gemini_analyst.py",
    BASE_DIR / "pbix_loader.py",
    BASE_DIR / "settings_store.py",
    BASE_DIR / "chat_store.py",
)


def _snapshot_mtimes() -> Dict[Path, float]:
    return {p: p.stat().st_mtime for p in WATCHED_FILES if p.exists()}


STARTUP_MTIMES = _snapshot_mtimes()


def _is_code_stale() -> bool:
    for path, old_mtime in STARTUP_MTIMES.items():
        if path.exists() and path.stat().st_mtime != old_mtime:
            return True
    return False


AUTH_COOKIE_NAME = "pbix_auth"
_PROCESS_SECRET = secrets.token_hex(32)


def is_cloud_mode() -> bool:
    return any(
        os.getenv(var, "").strip().lower() in {"1", "true", "yes"}
        for var in ("CLOUD_MODE", "RENDER")
    )


def get_app_password() -> str:
    return os.getenv("APP_PASSWORD", "").strip()


def _make_auth_token(password: str) -> str:
    secret = (os.getenv("SESSION_SECRET", "").strip() or _PROCESS_SECRET).encode("utf-8")
    return hmac.new(secret, password.encode("utf-8"), hashlib.sha256).hexdigest()


def _is_authenticated(request: Request) -> bool:
    password = get_app_password()
    if not password:
        return True
    cookie_val = request.cookies.get(AUTH_COOKIE_NAME, "")
    if not cookie_val:
        return False
    expected = _make_auth_token(password)
    return hmac.compare_digest(cookie_val, expected)


PUBLIC_API_PATHS = {
    "/api/health",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/logout",
}

app = FastAPI(title="Power BI Local Chatbot")


@app.middleware("http")
async def request_guard_and_cache(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API_PATHS:
        if not _is_authenticated(request):
            return JSONResponse(status_code=401, content={"detail": "Authentication required."})

    response = await call_next(request)
    if path == "/" or path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    return response


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class ServerState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.api_keys: Dict[str, str] = load_all_api_keys()
        self.prefs: AppPreferences = load_preferences()
        self.models_by_provider: Dict[str, List[str]] = {
            k: list(v) for k, v in DEFAULT_MODELS_BY_PROVIDER.items()
        }
        self.loaded_model: Optional[LoadedModel] = None
        self.chat_store: ChatStore = ChatStore()

    @property
    def api_key(self) -> str:
        return self.api_keys.get(self.prefs.provider, "")

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.api_keys[self.prefs.provider] = value


state = ServerState()


class ApiKeyRequest(BaseModel):
    provider: str = "gemini"
    api_key: str = ""
    save_to_env: bool = True


class PreferencesRequest(BaseModel):
    provider: Optional[str] = None
    model_name: Optional[str] = None
    privacy_mode: Optional[str] = None
    glossary: Optional[str] = None
    on_disk: Optional[bool] = None


class LoadPathRequest(BaseModel):
    file_path: str
    on_disk: bool = False


class LoginRequest(BaseModel):
    password: str


class ChatRequest(BaseModel):
    question: str
    provider: Optional[str] = None
    model_name: Optional[str] = None
    privacy_mode: Optional[str] = None
    glossary: Optional[str] = None
    edit_index: Optional[int] = None


def _to_json_scalar(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, Decimal):
        f_val = float(value)
        return None if (math.isnan(f_val) or math.isinf(f_val)) else f_val
    if isinstance(value, (float, np.floating)):
        f_val = float(value)
        if math.isnan(f_val) or math.isinf(f_val):
            return None
        return f_val
    if isinstance(value, pd.Timestamp):
        return None if pd.isna(value) else value.isoformat()
    if pd.isna(value) if not isinstance(value, (list, dict, tuple, set)) else False:
        return None
    return str(value) if not isinstance(value, str) else value


def _match_col(df: pd.DataFrame, col_name: str) -> Optional[str]:
    if not col_name:
        return None
    str_cols = [str(c) for c in df.columns]
    if col_name in str_cols:
        return col_name
    lower_map = {c.lower(): c for c in str_cols}
    return lower_map.get(col_name.strip().lower())


def _is_chart_numeric_series(series: pd.Series) -> bool:
    if pd.api.types.is_bool_dtype(series):
        return False
    if pd.api.types.is_numeric_dtype(series):
        return True
    non_null = series.dropna()
    if non_null.empty:
        return False
    if all(isinstance(v, (int, float, Decimal, np.number)) and not isinstance(v, bool) for v in non_null):
        return True
    cleaned = non_null.astype(str).str.replace(",", "", regex=False).str.strip()
    converted = pd.to_numeric(cleaned, errors="coerce")
    return bool(converted.notna().mean() >= 0.8)


def _resolve_chart_config(
    df: pd.DataFrame,
    chart_spec: Optional[ChartSpec] = None,
) -> Optional[Dict[str, Any]]:
    """Build a valid chart configuration for multi-row tables, with auto-inference fallback."""
    if len(df) < 2 or len(df.columns) < 2:
        return None

    str_cols = [str(c) for c in df.columns]
    numeric_cols = [str(c) for c in df.columns if _is_chart_numeric_series(df[c])]
    if not numeric_cols:
        return None

    non_numeric_cols = [c for c in str_cols if c not in numeric_cols]
    chart_type = "bar"
    x_col = ""
    y_col = ""
    series_col = ""
    title = ""

    if chart_spec is not None:
        title = chart_spec.title or ""
        if chart_spec.chart_type and chart_spec.chart_type != "none":
            chart_type = chart_spec.chart_type
        matched_x = _match_col(df, chart_spec.x_col)
        matched_y = _match_col(df, chart_spec.y_col)
        matched_series = _match_col(df, chart_spec.series_col)
        if matched_x and matched_y and matched_y in numeric_cols and matched_x != matched_y:
            x_col = matched_x
            y_col = matched_y
        if matched_series and matched_series not in {x_col, y_col}:
            series_col = matched_series

    if not x_col or not y_col:
        if non_numeric_cols:
            x_col = non_numeric_cols[0]
            y_col = numeric_cols[0]
        elif len(numeric_cols) >= 2:
            x_col = numeric_cols[0]
            y_col = numeric_cols[1]
            if chart_spec is None or chart_spec.chart_type == "none":
                chart_type = "scatter"
        else:
            return None

        if chart_spec is None or chart_spec.chart_type == "none":
            col_series = df[x_col]
            is_time = pd.api.types.is_datetime64_any_dtype(col_series) or any(
                tok in x_col.lower() for tok in ("date", "month", "year", "week", "quarter", "day")
            )
            if is_time:
                chart_type = "line"

    if not title:
        title = f"{y_col} by {x_col}"

    return {
        "chart_type": chart_type,
        "x_col": x_col,
        "y_col": y_col,
        "series_col": series_col,
        "title": title,
    }


def serialize_result(
    result_data: Any,
    chart_spec: Optional[ChartSpec] = None,
    max_rows: int = 500,
) -> Optional[Dict[str, Any]]:
    """Convert a Pandas/Python result into a JSON-safe response payload."""
    if result_data is None:
        return None

    if isinstance(result_data, pd.Series):
        result_data = result_data.reset_index()

    if isinstance(result_data, pd.DataFrame):
        total_rows = len(result_data)
        capped = result_data.head(max_rows)
        columns = [str(c) for c in capped.columns]
        rows = [
            [_to_json_scalar(cell) for cell in row]
            for row in capped.itertuples(index=False, name=None)
        ]
        chart_config = _resolve_chart_config(capped, chart_spec)
        return {
            "kind": "table",
            "columns": columns,
            "rows": rows,
            "total_rows": total_rows,
            "truncated": total_rows > max_rows,
            "chart": chart_config,
        }

    if isinstance(result_data, (bool, np.bool_)):
        return {"kind": "text", "value": str(bool(result_data))}

    if isinstance(result_data, (int, float, np.integer, np.floating)):
        num = _to_json_scalar(result_data)
        if num is None:
            return {"kind": "text", "value": "N/A"}
        return {"kind": "number", "value": num, "is_float": isinstance(num, float)}

    return {"kind": "text", "value": str(result_data)}


def _model_summary(model: Optional[LoadedModel]) -> Optional[Dict[str, Any]]:
    if model is None:
        return None
    tables = [
        {"name": name, "rows": int(len(df)), "cols": int(len(df.columns))}
        for name, df in model.tables.items()
    ]
    measures: List[str] = []
    if not model.measures_df.empty and "Name" in model.measures_df.columns:
        measures = [str(m) for m in model.measures_df["Name"].tolist()]
    return {
        "file_name": model.file_name,
        "tables": tables,
        "measures": measures,
        "relationships_count": int(len(model.relationships_df)),
    }


def _provider_status_map() -> Dict[str, Dict[str, Any]]:
    cloud = is_cloud_mode()
    result: Dict[str, Dict[str, Any]] = {}
    for p, env_var in PROVIDER_ENV_VARS.items():
        if cloud and p == "ollama":
            continue
        key = state.api_keys.get(p, "")
        result[p] = {
            "requires_key": bool(env_var),
            "has_key": bool(key) if env_var else True,
            "masked_key": mask_api_key(key) if env_var else "Local",
            "models": state.models_by_provider.get(p, []),
            "default_model": DEFAULT_MODEL_BY_PROVIDER[p],
        }
    return result


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health_check() -> Dict[str, Any]:
    return {"ok": True}


@app.get("/api/auth/status")
def auth_status(request: Request) -> Dict[str, Any]:
    return {
        "auth_required": bool(get_app_password()),
        "authenticated": _is_authenticated(request),
        "cloud_mode": is_cloud_mode(),
    }


@app.post("/api/auth/login")
def auth_login(req: LoginRequest, request: Request, response: Response) -> Dict[str, Any]:
    expected_pw = get_app_password()
    if not expected_pw:
        return {"ok": True, "authenticated": True}
    if not hmac.compare_digest(req.password, expected_pw):
        raise HTTPException(status_code=401, detail="Invalid password.")

    token = _make_auth_token(expected_pw)
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=60 * 60 * 24 * 7,
    )
    return {"ok": True, "authenticated": True}


@app.post("/api/auth/logout")
def auth_logout(response: Response) -> Dict[str, Any]:
    response.delete_cookie(key=AUTH_COOKIE_NAME)
    return {"ok": True}


@app.get("/api/status")
def get_status() -> Dict[str, Any]:
    cloud = is_cloud_mode()
    with state.lock:
        provider = state.prefs.provider
        if cloud and provider == "ollama":
            provider = "groq"
        active_key = state.api_keys.get(provider, "")
        requires_key = bool(PROVIDER_ENV_VARS.get(provider))
        active_session = state.chat_store.get_active_session()
        return {
            "provider": provider,
            "providers": _provider_status_map(),
            "has_api_key": bool(active_key) if requires_key else True,
            "masked_api_key": mask_api_key(active_key),
            "model_name": state.prefs.model_name,
            "available_models": state.models_by_provider.get(provider, []),
            "privacy_mode": state.prefs.privacy_mode,
            "glossary": state.prefs.glossary,
            "last_pbix_path": "" if cloud else state.prefs.last_pbix_path,
            "on_disk": True if cloud else state.prefs.on_disk,
            "loaded_model": _model_summary(state.loaded_model),
            "active_chat_id": active_session["id"],
            "active_messages": active_session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
            "stale": False if cloud else _is_code_stale(),
            "cloud_mode": cloud,
            "auth_required": bool(get_app_password()),
        }


@app.post("/api/settings/api-key")
def set_api_key(req: ApiKeyRequest) -> Dict[str, Any]:
    provider = req.provider.strip().lower()
    if provider not in PROVIDER_ENV_VARS:
        raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")

    requires_key = bool(PROVIDER_ENV_VARS[provider])
    key = req.api_key.strip()
    if requires_key and not key:
        raise HTTPException(status_code=400, detail="API key cannot be empty.")

    models, err = verify_and_list_models(key, provider=provider)
    if err:
        raise HTTPException(status_code=400, detail=f"Connection check failed: {err}")

    with state.lock:
        state.prefs.provider = provider
        if requires_key:
            state.api_keys[provider] = key
            if req.save_to_env and not is_cloud_mode():
                save_api_key_to_env(key, provider=provider)
        state.models_by_provider[provider] = models
        if state.prefs.model_name not in models and models:
            state.prefs.model_name = models[0]
        save_preferences(state.prefs)

        return {
            "ok": True,
            "provider": provider,
            "masked_api_key": mask_api_key(key) if requires_key else "Local",
            "available_models": models,
            "model_name": state.prefs.model_name,
            "providers": _provider_status_map(),
        }


@app.post("/api/settings/refresh-models")
def refresh_models(provider: Optional[str] = None) -> Dict[str, Any]:
    with state.lock:
        active_provider = (provider or state.prefs.provider).strip().lower()
        key = state.api_keys.get(active_provider, "")
    if PROVIDER_ENV_VARS.get(active_provider) and not key:
        raise HTTPException(status_code=400, detail="Save an API key for this provider first.")

    models, err = verify_and_list_models(key, provider=active_provider)
    if err:
        raise HTTPException(status_code=400, detail=f"Failed to refresh models: {err}")

    with state.lock:
        state.models_by_provider[active_provider] = models
        return {"ok": True, "available_models": models}


@app.post("/api/settings/preferences")
def update_preferences(req: PreferencesRequest) -> Dict[str, Any]:
    with state.lock:
        if req.provider is not None and req.provider in PROVIDER_ENV_VARS:
            state.prefs.provider = req.provider
        if req.model_name is not None:
            state.prefs.model_name = req.model_name
        if req.privacy_mode is not None:
            state.prefs.privacy_mode = req.privacy_mode
        if req.glossary is not None:
            state.prefs.glossary = req.glossary
        if req.on_disk is not None:
            state.prefs.on_disk = req.on_disk
        save_preferences(state.prefs)
        return {"ok": True}


@app.post("/api/pbix/load-path")
def load_pbix_from_path(req: LoadPathRequest) -> Dict[str, Any]:
    if is_cloud_mode():
        raise HTTPException(
            status_code=403,
            detail="Local file paths are disabled in cloud mode. Use Browse / Drop to upload a .pbix file.",
        )

    cleaned = req.file_path.strip().strip('"')
    if not cleaned:
        raise HTTPException(status_code=400, detail="Enter a path to a .pbix file.")

    try:
        loaded = load_pbix(cleaned, on_disk=req.on_disk)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with state.lock:
        state.loaded_model = loaded
        session = state.chat_store.create_session(pbix_file=loaded.file_name)
        state.prefs.last_pbix_path = cleaned
        state.prefs.on_disk = req.on_disk
        save_preferences(state.prefs)
        return {
            "ok": True,
            "loaded_model": _model_summary(loaded),
            "active_chat_id": session["id"],
            "active_messages": session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
        }


@app.post("/api/pbix/upload")
async def upload_pbix(
    file: UploadFile = File(...),
    on_disk: bool = Form(False),
) -> Dict[str, Any]:
    filename = file.filename or "uploaded.pbix"
    if not filename.lower().endswith(".pbix"):
        raise HTTPException(status_code=400, detail="Please upload a .pbix file.")

    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".pbix") as tmp:
            shutil.copyfileobj(file.file, tmp)
            tmp_path = Path(tmp.name)
        loaded = load_pbix(tmp_path, on_disk=on_disk)
        loaded.file_name = filename
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)

    with state.lock:
        state.loaded_model = loaded
        session = state.chat_store.create_session(pbix_file=loaded.file_name)
        return {
            "ok": True,
            "loaded_model": _model_summary(loaded),
            "active_chat_id": session["id"],
            "active_messages": session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
        }


@app.post("/api/chat")
def chat(req: ChatRequest) -> Dict[str, Any]:
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    with state.lock:
        provider = (req.provider or state.prefs.provider).strip().lower()
        api_key = state.api_keys.get(provider, "")
        loaded = state.loaded_model
        model_name = req.model_name or state.prefs.model_name
        privacy_mode = req.privacy_mode or state.prefs.privacy_mode
        glossary = req.glossary if req.glossary is not None else state.prefs.glossary

        if req.edit_index is not None:
            state.chat_store.truncate_active_from(req.edit_index)

        history_snapshot = state.chat_store.get_llm_history()

        state.prefs.provider = provider
        state.prefs.model_name = model_name
        state.prefs.privacy_mode = privacy_mode
        state.prefs.glossary = glossary
        save_preferences(state.prefs)

    if PROVIDER_ENV_VARS.get(provider) and not api_key:
        raise HTTPException(status_code=400, detail=f"Please save your {provider} API key first.")
    if loaded is None:
        raise HTTPException(status_code=400, detail="Please load a .pbix file first.")

    schema_only = privacy_mode == "schema_only"

    try:
        res = ask_question(
            api_key=api_key,
            model_name=model_name,
            question=question,
            schema_prompt=loaded.schema_prompt,
            tables=loaded.tables,
            history=history_snapshot,
            glossary=glossary,
            schema_only_privacy=schema_only,
            provider=provider,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"LLM API error ({provider}): {exc}") from exc

    wants_graph = any(
        kw in question.lower()
        for kw in ("chart", "graph", "plot", "visual", "trend", "pie", "bar", "line", "scatter")
    )
    serialized_result = serialize_result(res.result_data, chart_spec=res.chart)
    default_view = "graph" if wants_graph else "numbers"

    # Cap persisted table rows in JSON history to keep chat storage compact.
    stored_result = serialized_result
    if isinstance(serialized_result, dict) and serialized_result.get("kind") == "table":
        if len(serialized_result.get("rows", [])) > 200:
            stored_result = {
                **serialized_result,
                "rows": serialized_result["rows"][:200],
                "truncated": True,
            }

    payload = {
        "answer_text": res.answer_text,
        "python_code": res.python_code,
        "result": serialized_result,
        "default_view": default_view,
        "follow_ups": res.follow_ups[:3],
        "error": res.error,
    }
    stored_payload = {**payload, "result": stored_result}

    with state.lock:
        user_idx = state.chat_store.append_turn(
            question=question,
            assistant_payload=stored_payload,
            pbix_file=loaded.file_name,
        )
        active_id = state.chat_store.active_chat_id
        chats = state.chat_store.list_summaries()

    return {
        **payload,
        "chat_id": active_id,
        "user_message_index": user_idx,
        "chats": chats,
    }


@app.post("/api/chat/clear")
def clear_chat() -> Dict[str, Any]:
    with state.lock:
        session = state.chat_store.clear_active_session()
        return {
            "ok": True,
            "active_chat_id": session["id"],
            "active_messages": [],
            "chats": state.chat_store.list_summaries(),
        }


@app.get("/api/chats")
def list_chats() -> Dict[str, Any]:
    with state.lock:
        session = state.chat_store.get_active_session()
        return {
            "active_chat_id": session["id"],
            "active_messages": session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
        }


@app.post("/api/chats/new")
def new_chat() -> Dict[str, Any]:
    with state.lock:
        pbix_name = state.loaded_model.file_name if state.loaded_model else ""
        session = state.chat_store.create_session(pbix_file=pbix_name)
        return {
            "ok": True,
            "active_chat_id": session["id"],
            "active_messages": session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
        }


@app.post("/api/chats/{chat_id}/select")
def select_chat(chat_id: str) -> Dict[str, Any]:
    with state.lock:
        session = state.chat_store.select_session(chat_id)
        if session is None:
            raise HTTPException(status_code=404, detail="Chat session not found.")
        return {
            "ok": True,
            "active_chat_id": session["id"],
            "active_messages": session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
        }


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str) -> Dict[str, Any]:
    with state.lock:
        session = state.chat_store.delete_session(chat_id)
        return {
            "ok": True,
            "active_chat_id": session["id"],
            "active_messages": session.get("messages", []),
            "chats": state.chat_store.list_summaries(),
        }


@app.post("/api/shutdown")
def shutdown_server() -> Dict[str, Any]:
    """Allow stopping the background server cleanly from the local web UI."""
    if is_cloud_mode():
        raise HTTPException(status_code=403, detail="Shutdown is disabled in cloud hosting mode.")

    def _exit_soon() -> None:
        os._exit(0)

    threading.Timer(0.4, _exit_soon).start()
    return {"ok": True}


@app.post("/api/restart")
def restart_server() -> Dict[str, Any]:
    """Restart the background server process so local code updates take effect."""
    if is_cloud_mode():
        raise HTTPException(status_code=403, detail="Restart is disabled in cloud hosting mode.")
    def _respawn_and_exit() -> None:
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve())],
            cwd=str(BASE_DIR),
            creationflags=flags,
            close_fds=True,
        )
        os._exit(0)

    threading.Timer(0.3, _respawn_and_exit).start()
    return {"ok": True}


def _ensure_stdio() -> None:
    """Redirect None stdio streams when launched via pythonw.exe on Windows."""
    if sys.stdout is None or sys.stderr is None:
        log_file = open(BASE_DIR / ".chatbot.log", "a", encoding="utf-8")
        if sys.stdout is None:
            sys.stdout = log_file
        if sys.stderr is None:
            sys.stderr = log_file


def main() -> None:
    _ensure_stdio()
    port = int(os.getenv("PORT", "8000"))
    host = os.getenv("HOST", "0.0.0.0" if is_cloud_mode() else "127.0.0.1")
    uvicorn.run(app, host=host, port=port, log_level="warning", use_colors=False)


if __name__ == "__main__":
    main()
