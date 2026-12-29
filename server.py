"""FastAPI backend for the local Power BI (.pbix) chatbot."""

from __future__ import annotations

from decimal import Decimal
import hashlib
import hmac
import math
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from chat_store import ChatStore
from data_dictionary import generate_data_dictionary
from gemini_analyst import (
    DEFAULT_MODELS_BY_PROVIDER,
    ChartSpec,
    ask_dax_question,
    ask_question,
    filter_active_models,
    is_model_in_cooldown,
    verify_and_list_models,
)
from pbi_service import (
    PbiConfig,
    execute_dax_query,
    list_datasets,
    list_workspaces,
    load_pbi_config_from_env,
)
from pbix_loader import LoadedModel, load_pbi_service_model, load_pbix
from settings_store import (
    DEFAULT_MODEL_BY_PROVIDER,
    PROVIDER_ENV_VARS,
    AppPreferences,
    load_all_api_keys,
    load_default_preferences,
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
ANON_SID_COOKIE_NAME = "pbix_sid"
MAX_USER_SESSIONS = 40
_PROCESS_SECRET = secrets.token_hex(32)


def is_cloud_mode() -> bool:
    return any(
        os.getenv(var, "").strip().lower() in {"1", "true", "yes"}
        for var in ("CLOUD_MODE", "RENDER")
    )


def get_app_password() -> str:
    return os.getenv("APP_PASSWORD", "").strip()


def get_app_users() -> Dict[str, str]:
    """Parse APP_USERS env var ('alice:pass1,bob:pass2') into lowercase_username -> password."""
    raw = os.getenv("APP_USERS", "").strip()
    users: Dict[str, str] = {}
    if not raw:
        return users
    normalized = raw.replace("\r\n", "\n").replace(";", ",").replace("\n", ",")
    for entry in normalized.split(","):
        item = entry.strip()
        if not item or ":" not in item:
            continue
        user, pw = item.split(":", 1)
        clean_user = user.strip().lower()
        clean_pw = pw.strip()
        if clean_user and clean_pw:
            users[clean_user] = clean_pw
    return users


def is_auth_required() -> bool:
    return bool(get_app_users() or get_app_password())


def _signing_secret() -> bytes:
    return (os.getenv("SESSION_SECRET", "").strip() or _PROCESS_SECRET).encode("utf-8")


def _sign_value(raw_payload: str) -> str:
    sig = hmac.new(_signing_secret(), raw_payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{raw_payload}|{sig}"


def _verify_signed_value(token: str) -> Optional[str]:
    if not token or "|" not in token:
        return None
    raw_payload, provided_sig = token.rsplit("|", 1)
    expected_sig = hmac.new(_signing_secret(), raw_payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        return None
    return raw_payload


def _make_auth_cookie(sid: str, username: str) -> str:
    safe_user = username.replace("|", "_").strip() or "User"
    return _sign_value(f"{sid}|{safe_user}")


def _parse_auth_cookie(request: Request) -> Optional[Tuple[str, str]]:
    token = request.cookies.get(AUTH_COOKIE_NAME, "")
    payload = _verify_signed_value(token)
    if not payload or "|" not in payload:
        return None
    sid, username = payload.split("|", 1)
    if not sid:
        return None
    return sid, username


def _is_https_request(request: Request) -> bool:
    return (
        request.url.scheme == "https"
        or request.headers.get("x-forwarded-proto", "").lower() == "https"
    )


def _cookie_kwargs(request: Request) -> Dict[str, Any]:
    is_https = _is_https_request(request)
    return {
        "httponly": True,
        "samesite": "none" if is_https else "lax",
        "secure": is_https,
    }


def _is_authenticated(request: Request) -> bool:
    if not is_auth_required():
        return True
    parsed = _parse_auth_cookie(request)
    if not parsed:
        return False
    sid, _ = parsed
    # Require an active server-side session so Logout immediately invalidates old cookies.
    with state.lock:
        return sid in state.sessions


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


class UserSession:
    """Isolated per-user or per-browser workspace state."""

    def __init__(
        self,
        sid: str,
        username: str = "",
        persistent: bool = False,
    ) -> None:
        self.sid = sid
        self.username = username
        self.persistent = persistent
        self.last_used = time.time()
        self.api_keys: Dict[str, str] = load_all_api_keys()
        self.prefs: AppPreferences = (
            load_preferences() if persistent else load_default_preferences()
        )
        self.loaded_model: Optional[LoadedModel] = None
        self.chat_store: ChatStore = ChatStore() if persistent else ChatStore(file_path=None)
        self.pbi_config: PbiConfig = load_pbi_config_from_env()
        self.pbi_custom_creds: bool = False
        self.dictionary_cache: Dict[str, Any] = {}
        self.dictionary_jobs: Dict[str, Dict[str, Any]] = {}

    def touch(self) -> None:
        self.last_used = time.time()


class ServerState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.models_by_provider: Dict[str, List[str]] = {
            k: list(v) for k, v in DEFAULT_MODELS_BY_PROVIDER.items()
        }
        # Local single-user default session (also preserves direct state access in unit tests).
        self.default_session = UserSession(sid="local", username="", persistent=True)
        self.sessions: Dict[str, UserSession] = {}

    def _evict_if_needed(self) -> None:
        while len(self.sessions) >= MAX_USER_SESSIONS:
            oldest_sid = min(self.sessions.keys(), key=lambda k: self.sessions[k].last_used)
            self.sessions.pop(oldest_sid, None)

    def create_session(self, username: str = "", persistent: bool = False) -> UserSession:
        sid = secrets.token_urlsafe(24)
        self._evict_if_needed()
        sess = UserSession(sid=sid, username=username, persistent=persistent)
        self.sessions[sid] = sess
        return sess

    def drop_session(self, sid: str) -> None:
        self.sessions.pop(sid, None)

    def get_or_create_session(self, request: Optional[Request]) -> Tuple[UserSession, Optional[str]]:
        """Return (UserSession, new_anon_sid_cookie_to_set)."""
        auth_needed = is_auth_required()
        cloud = is_cloud_mode()

        if request is not None and auth_needed:
            parsed = _parse_auth_cookie(request)
            if parsed:
                sid, _ = parsed
                sess = self.sessions.get(sid)
                if sess is not None:
                    sess.touch()
                    return sess, None

        if request is not None and (cloud or auth_needed):
            anon_raw = request.cookies.get(ANON_SID_COOKIE_NAME, "")
            sid = _verify_signed_value(anon_raw)
            if sid and sid in self.sessions:
                sess = self.sessions[sid]
                sess.touch()
                return sess, None
            sess = self.create_session(username="", persistent=False)
            return sess, _sign_value(sess.sid)

        self.default_session.touch()
        return self.default_session, None

    @property
    def api_keys(self) -> Dict[str, str]:
        return self.default_session.api_keys

    @api_keys.setter
    def api_keys(self, value: Dict[str, str]) -> None:
        self.default_session.api_keys = value

    @property
    def prefs(self) -> AppPreferences:
        return self.default_session.prefs

    @prefs.setter
    def prefs(self, value: AppPreferences) -> None:
        self.default_session.prefs = value

    @property
    def loaded_model(self) -> Optional[LoadedModel]:
        return self.default_session.loaded_model

    @loaded_model.setter
    def loaded_model(self, value: Optional[LoadedModel]) -> None:
        self.default_session.loaded_model = value

    @property
    def chat_store(self) -> ChatStore:
        return self.default_session.chat_store

    @chat_store.setter
    def chat_store(self, value: ChatStore) -> None:
        self.default_session.chat_store = value

    @property
    def api_key(self) -> str:
        return self.default_session.api_keys.get(self.default_session.prefs.provider, "")

    @api_key.setter
    def api_key(self, value: str) -> None:
        self.default_session.api_keys[self.default_session.prefs.provider] = value


state = ServerState()


def _resolve_session(request: Request) -> Tuple[UserSession, Optional[str]]:
    with state.lock:
        return state.get_or_create_session(request)


def _attach_anon_cookie(response: Response, request: Request, new_cookie_val: Optional[str]) -> None:
    if not new_cookie_val:
        return
    response.set_cookie(
        key=ANON_SID_COOKIE_NAME,
        value=new_cookie_val,
        max_age=60 * 60 * 24 * 7,
        **_cookie_kwargs(request),
    )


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
    username: str = ""
    password: str


class PbiCredsRequest(BaseModel):
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""


class PbiConnectRequest(BaseModel):
    workspace_id: str
    workspace_name: str = ""
    dataset_id: str
    dataset_name: str = ""
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""


class DictionaryStartRequest(BaseModel):
    measure_table: Optional[str] = None
    display_folders: Optional[List[str]] = None
    tables: Optional[List[str]] = None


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
    if model.source_type == "pbi_service":
        table_names = model.table_names or list(model.tables.keys())
        tables = []
        for name in table_names:
            col_count = 0
            if not model.schema_df.empty and "TableName" in model.schema_df.columns:
                col_count = int((model.schema_df["TableName"] == name).sum())
            tables.append({"name": name, "rows": None, "cols": col_count})
    else:
        tables = [
            {"name": name, "rows": int(len(df)), "cols": int(len(df.columns))}
            for name, df in model.tables.items()
        ]
    measures: List[str] = []
    if not model.measures_df.empty and "Name" in model.measures_df.columns:
        measures = [str(m) for m in model.measures_df["Name"].tolist()]
    return {
        "file_name": model.file_name,
        "source_type": model.source_type,
        "workspace_id": model.workspace_id,
        "workspace_name": model.workspace_name,
        "dataset_id": model.dataset_id,
        "tables": tables,
        "measures": measures,
        "relationships_count": int(len(model.relationships_df)),
    }


def _active_models_for(provider: str) -> List[str]:
    base = filter_active_models(provider, list(state.models_by_provider.get(provider, [])))
    active = [m for m in base if not is_model_in_cooldown(provider, m)]
    return active or base


def _provider_status_map(sess: UserSession) -> Dict[str, Dict[str, Any]]:
    cloud = is_cloud_mode()
    result: Dict[str, Dict[str, Any]] = {}
    for p, env_var in PROVIDER_ENV_VARS.items():
        if cloud and p == "ollama":
            continue
        key = sess.api_keys.get(p, "")
        models = _active_models_for(p)
        default_m = DEFAULT_MODEL_BY_PROVIDER[p]
        if models and default_m not in models:
            default_m = models[0]
        result[p] = {
            "requires_key": bool(env_var),
            "has_key": bool(key) if env_var else True,
            "masked_key": mask_api_key(key) if env_var else "Local",
            "models": models,
            "default_model": default_m,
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
    users = get_app_users()
    parsed = _parse_auth_cookie(request)
    authenticated = _is_authenticated(request)
    username = parsed[1] if (authenticated and parsed) else ""
    return {
        "auth_required": is_auth_required(),
        "users_mode": bool(users),
        "authenticated": authenticated,
        "username": username,
        "cloud_mode": is_cloud_mode(),
    }


@app.post("/api/auth/login")
def auth_login(req: LoginRequest, request: Request, response: Response) -> Dict[str, Any]:
    users = get_app_users()
    shared_pw = get_app_password()
    if not users and not shared_pw:
        return {"ok": True, "authenticated": True, "username": ""}

    entered_user = req.username.strip()
    entered_pw = req.password

    if users:
        if not entered_user:
            raise HTTPException(status_code=401, detail="Enter your username.")
        expected = users.get(entered_user.lower())
        if expected is None or not hmac.compare_digest(entered_pw, expected):
            raise HTTPException(status_code=401, detail="Invalid username or password.")
        display_user = entered_user
    else:
        if not hmac.compare_digest(entered_pw, shared_pw):
            raise HTTPException(status_code=401, detail="Invalid password.")
        display_user = entered_user or "User"

    with state.lock:
        # Drop any previous anonymous session cookie state if present.
        anon_raw = request.cookies.get(ANON_SID_COOKIE_NAME, "")
        old_sid = _verify_signed_value(anon_raw)
        if old_sid:
            state.drop_session(old_sid)
        sess = state.create_session(username=display_user, persistent=False)

    token = _make_auth_cookie(sess.sid, display_user)
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=60 * 60 * 24 * 7,
        **_cookie_kwargs(request),
    )
    response.delete_cookie(key=ANON_SID_COOKIE_NAME)
    return {"ok": True, "authenticated": True, "username": display_user}


@app.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> Dict[str, Any]:
    parsed = _parse_auth_cookie(request)
    anon_raw = request.cookies.get(ANON_SID_COOKIE_NAME, "")
    anon_sid = _verify_signed_value(anon_raw)
    with state.lock:
        if parsed:
            state.drop_session(parsed[0])
        if anon_sid:
            state.drop_session(anon_sid)
    cookie_opts = _cookie_kwargs(request)
    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        samesite=cookie_opts["samesite"],
        secure=cookie_opts["secure"],
    )
    response.delete_cookie(
        key=ANON_SID_COOKIE_NAME,
        samesite=cookie_opts["samesite"],
        secure=cookie_opts["secure"],
    )
    return {"ok": True}


@app.get("/api/status")
def get_status(request: Request, response: Response) -> Dict[str, Any]:
    cloud = is_cloud_mode()
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        provider = sess.prefs.provider
        if cloud and provider == "ollama":
            provider = "groq"
        active_key = sess.api_keys.get(provider, "")
        requires_key = bool(PROVIDER_ENV_VARS.get(provider))
        active_session = sess.chat_store.get_active_session()
        avail_models = _active_models_for(provider)
        selected_model = sess.prefs.model_name
        if avail_models and selected_model not in avail_models:
            selected_model = avail_models[0]
        return {
            "username": sess.username,
            "provider": provider,
            "providers": _provider_status_map(sess),
            "has_api_key": bool(active_key) if requires_key else True,
            "masked_api_key": mask_api_key(active_key),
            "model_name": selected_model,
            "available_models": avail_models,
            "privacy_mode": sess.prefs.privacy_mode,
            "glossary": sess.prefs.glossary,
            "last_pbix_path": "" if cloud else sess.prefs.last_pbix_path,
            "on_disk": True if cloud else sess.prefs.on_disk,
            "loaded_model": _model_summary(sess.loaded_model),
            "active_chat_id": active_session["id"],
            "active_messages": active_session.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
            "stale": False if cloud else _is_code_stale(),
            "cloud_mode": cloud,
            "auth_required": is_auth_required(),
            "users_mode": bool(get_app_users()),
            "pbi_configured": sess.pbi_config.is_configured(),
        }


@app.post("/api/settings/api-key")
def set_api_key(req: ApiKeyRequest, request: Request, response: Response) -> Dict[str, Any]:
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

    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        sess.prefs.provider = provider
        if requires_key:
            sess.api_keys[provider] = key
            if req.save_to_env and sess.persistent and not is_cloud_mode():
                save_api_key_to_env(key, provider=provider)
        state.models_by_provider[provider] = models
        if sess.prefs.model_name not in models and models:
            sess.prefs.model_name = models[0]
        if sess.persistent and not is_cloud_mode():
            save_preferences(sess.prefs)

        return {
            "ok": True,
            "provider": provider,
            "masked_api_key": mask_api_key(key) if requires_key else "Local",
            "available_models": models,
            "model_name": sess.prefs.model_name,
            "providers": _provider_status_map(sess),
        }


@app.post("/api/settings/refresh-models")
def refresh_models(request: Request, response: Response, provider: Optional[str] = None) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        active_provider = (provider or sess.prefs.provider).strip().lower()
        key = sess.api_keys.get(active_provider, "")
    if PROVIDER_ENV_VARS.get(active_provider) and not key:
        raise HTTPException(status_code=400, detail="Save an API key for this provider first.")

    models, err = verify_and_list_models(key, provider=active_provider)
    if err:
        raise HTTPException(status_code=400, detail=f"Failed to refresh models: {err}")

    with state.lock:
        state.models_by_provider[active_provider] = models
        filtered = _active_models_for(active_provider)
        return {"ok": True, "available_models": filtered}


@app.post("/api/settings/preferences")
def update_preferences(req: PreferencesRequest, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        if req.provider is not None and req.provider in PROVIDER_ENV_VARS:
            sess.prefs.provider = req.provider
        if req.model_name is not None:
            sess.prefs.model_name = req.model_name
        if req.privacy_mode is not None:
            sess.prefs.privacy_mode = req.privacy_mode
        if req.glossary is not None:
            sess.prefs.glossary = req.glossary
        if req.on_disk is not None:
            sess.prefs.on_disk = req.on_disk
        if sess.persistent and not is_cloud_mode():
            save_preferences(sess.prefs)
        return {"ok": True}


def _resolve_pbi_config(
    sess: UserSession,
    tenant_id: str = "",
    client_id: str = "",
    client_secret: str = "",
) -> PbiConfig:
    t = tenant_id.strip()
    c = client_id.strip()
    s = client_secret.strip()
    if t and c and s:
        cfg = PbiConfig(tenant_id=t, client_id=c, client_secret=s)
        sess.pbi_config = cfg
        sess.pbi_custom_creds = True
        return cfg
    return sess.pbi_config


@app.get("/api/pbi/config")
def get_pbi_config(request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    env_cfg = load_pbi_config_from_env()
    with state.lock:
        cfg = sess.pbi_config
        return {
            "configured": cfg.is_configured(),
            "has_env_credentials": env_cfg.is_configured(),
            "using_override": sess.pbi_custom_creds,
            "masked_client_id": mask_api_key(cfg.client_id),
        }


@app.post("/api/pbi/workspaces")
def pbi_workspaces(req: PbiCredsRequest, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        cfg = _resolve_pbi_config(sess, req.tenant_id, req.client_id, req.client_secret)
    if not cfg.is_configured():
        raise HTTPException(
            status_code=400,
            detail="Enter Tenant ID, Client ID, and Client Secret (or set PBI_TENANT_ID, PBI_CLIENT_ID, PBI_CLIENT_SECRET on Render).",
        )
    try:
        workspaces = list_workspaces(cfg)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "workspaces": workspaces}


@app.get("/api/pbi/workspaces/{workspace_id}/datasets")
def pbi_datasets(workspace_id: str, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        cfg = sess.pbi_config
    if not cfg.is_configured():
        raise HTTPException(status_code=400, detail="Configure Power BI credentials first.")
    try:
        datasets = list_datasets(cfg, workspace_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "datasets": datasets}


@app.post("/api/pbi/connect")
def pbi_connect(req: PbiConnectRequest, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        cfg = _resolve_pbi_config(sess, req.tenant_id, req.client_id, req.client_secret)
    if not cfg.is_configured():
        raise HTTPException(status_code=400, detail="Configure Power BI credentials first.")

    try:
        loaded = load_pbi_service_model(
            config=cfg,
            workspace_id=req.workspace_id.strip(),
            workspace_name=req.workspace_name.strip(),
            dataset_id=req.dataset_id.strip(),
            dataset_name=req.dataset_name.strip(),
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    with state.lock:
        sess.loaded_model = loaded
        chat_sess = sess.chat_store.create_session(pbix_file=loaded.file_name)
        return {
            "ok": True,
            "loaded_model": _model_summary(loaded),
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
        }


@app.post("/api/pbix/load-path")
def load_pbix_from_path(req: LoadPathRequest, request: Request, response: Response) -> Dict[str, Any]:
    if is_cloud_mode():
        raise HTTPException(
            status_code=403,
            detail="Local file paths are disabled in cloud mode. Use Power BI Service or upload a .pbix file.",
        )

    cleaned = req.file_path.strip().strip('"')
    if not cleaned:
        raise HTTPException(status_code=400, detail="Enter a path to a .pbix file.")

    try:
        loaded = load_pbix(cleaned, on_disk=req.on_disk)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        sess.loaded_model = loaded
        chat_sess = sess.chat_store.create_session(pbix_file=loaded.file_name)
        sess.prefs.last_pbix_path = cleaned
        sess.prefs.on_disk = req.on_disk
        if sess.persistent:
            save_preferences(sess.prefs)
        return {
            "ok": True,
            "loaded_model": _model_summary(loaded),
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
        }


@app.post("/api/pbix/upload")
async def upload_pbix(
    request: Request,
    response: Response,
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

    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        sess.loaded_model = loaded
        chat_sess = sess.chat_store.create_session(pbix_file=loaded.file_name)
        return {
            "ok": True,
            "loaded_model": _model_summary(loaded),
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
        }


@app.post("/api/chat")
def chat(req: ChatRequest, request: Request, response: Response) -> Dict[str, Any]:
    question = req.question.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Question cannot be empty.")

    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    cloud = is_cloud_mode()
    with state.lock:
        provider = (req.provider or sess.prefs.provider).strip().lower()
        api_key = sess.api_keys.get(provider, "")
        loaded = sess.loaded_model
        model_name = req.model_name or sess.prefs.model_name
        privacy_mode = req.privacy_mode or sess.prefs.privacy_mode
        glossary = req.glossary if req.glossary is not None else sess.prefs.glossary

        fallback_providers: Dict[str, Tuple[str, List[str]]] = {}
        for p, env_var in PROVIDER_ENV_VARS.items():
            if cloud and p == "ollama":
                continue
            p_key = sess.api_keys.get(p, "")
            if env_var and not p_key:
                continue
            fallback_providers[p] = (p_key, _active_models_for(p))

        if req.edit_index is not None:
            sess.chat_store.truncate_active_from(req.edit_index)

        history_snapshot = sess.chat_store.get_llm_history()

        sess.prefs.provider = provider
        sess.prefs.model_name = model_name
        sess.prefs.privacy_mode = privacy_mode
        sess.prefs.glossary = glossary
        if sess.persistent and not cloud:
            save_preferences(sess.prefs)

    if PROVIDER_ENV_VARS.get(provider) and not api_key and not fallback_providers:
        raise HTTPException(status_code=400, detail=f"Please save your {provider} API key first.")
    if loaded is None:
        raise HTTPException(status_code=400, detail="Please connect a Power BI model or load a .pbix file first.")

    if _is_data_dictionary_request(question):
        measure_table_ov, folders_ov, tables_ov = _parse_dictionary_scope(question, loaded)
        scope_parts: List[str] = []
        if tables_ov:
            scope_parts.append(f"Tables: {', '.join(tables_ov)}")
        if folders_ov:
            scope_parts.append(f"Display Folder: {', '.join(folders_ov)}")
        scope_note = f" ({'; '.join(scope_parts)})" if scope_parts else ""
        job_id = _launch_dictionary_job(
            sess=sess,
            loaded=loaded,
            provider=provider,
            api_key=api_key,
            model_name=model_name,
            fallback_providers=fallback_providers,
            measure_table_override=measure_table_ov,
            display_folders_override=folders_ov,
            tables_override=tables_ov,
        )
        payload = {
            "answer_text": f"Generating AI Data Dictionary for **{loaded.file_name}**{scope_note}.",
            "python_code": "",
            "query_language": "python",
            "result": None,
            "default_view": "numbers",
            "follow_ups": [],
            "used_provider": provider,
            "used_model": model_name,
            "fallback_note": "",
            "dictionary_job_id": job_id,
            "error": None,
        }
        with state.lock:
            user_idx = sess.chat_store.append_turn(
                question=question,
                assistant_payload=payload,
                pbix_file=loaded.file_name,
            )
            active_id = sess.chat_store.active_chat_id
            chats = sess.chat_store.list_summaries()
        return {
            **payload,
            "chat_id": active_id,
            "user_message_index": user_idx,
            "chats": chats,
        }

    schema_only = privacy_mode == "schema_only"
    is_pbi_service = loaded.source_type == "pbi_service"

    try:
        if is_pbi_service:
            extra_measure_dax = _build_requested_measure_dax_context(question, loaded)
            effective_glossary = f"{glossary}\n\n{extra_measure_dax}".strip() if extra_measure_dax else glossary
            res = ask_dax_question(
                api_key=api_key,
                model_name=model_name,
                question=question,
                schema_prompt=loaded.schema_prompt,
                dax_executor=lambda dax: execute_dax_query(
                    loaded.pbi_config,
                    loaded.workspace_id,
                    loaded.dataset_id,
                    dax,
                ),
                history=history_snapshot,
                glossary=effective_glossary,
                schema_only_privacy=schema_only,
                provider=provider,
                fallback_providers=fallback_providers,
            )
        else:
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
                fallback_providers=fallback_providers,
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
        "query_language": "dax" if is_pbi_service else "python",
        "result": serialized_result,
        "default_view": default_view,
        "follow_ups": res.follow_ups[:3],
        "used_provider": res.used_provider or provider,
        "used_model": res.used_model or model_name,
        "fallback_note": res.fallback_note,
        "error": res.error,
    }
    stored_payload = {**payload, "result": stored_result}

    with state.lock:
        user_idx = sess.chat_store.append_turn(
            question=question,
            assistant_payload=stored_payload,
            pbix_file=loaded.file_name,
        )
        active_id = sess.chat_store.active_chat_id
        chats = sess.chat_store.list_summaries()

    return {
        **payload,
        "chat_id": active_id,
        "user_message_index": user_idx,
        "chats": chats,
    }


def _build_requested_measure_dax_context(question: str, loaded: Optional[LoadedModel]) -> str:
    """Attach exact DAX expressions for measures referenced in the user's question."""
    if loaded is None or loaded.measures_df is None or loaded.measures_df.empty:
        return ""
    if "Name" not in loaded.measures_df.columns or "Expression" not in loaded.measures_df.columns:
        return ""

    q_lower = question.lower()
    bracketed = [b.strip().lower() for b in re.findall(r"\[([^\]]+)\]", question) if b.strip()]
    matched_rows: List[Tuple[int, str, str, str]] = []
    seen_names: set[str] = set()

    for _, row in loaded.measures_df.iterrows():
        m_name = str(row.get("Name", "")).strip()
        m_expr = str(row.get("Expression", "")).strip()
        if not m_name or not m_expr or m_expr.lower() == "nan":
            continue
        m_lower = m_name.lower()
        if m_lower in seen_names:
            continue

        score = 0
        if m_lower in bracketed or m_lower in q_lower:
            score = 100 + len(m_name)
        else:
            tokens = [t for t in re.split(r"[^a-z0-9]+", m_lower) if len(t) >= 3]
            if tokens:
                hits = sum(1 for t in tokens if re.search(rf"(?<!\w){re.escape(t)}(?!\w)", q_lower))
                if hits >= 2 and hits == len(tokens):
                    score = 50 + hits

        if score > 0:
            tbl = str(row.get("TableName", row.get("Table", ""))).strip()
            matched_rows.append((score, tbl, m_name, m_expr))
            seen_names.add(m_lower)

    if not matched_rows:
        return ""

    matched_rows.sort(key=lambda x: x[0], reverse=True)
    lines = ["REQUESTED MEASURE DAX EXPRESSIONS (use these exact formulas to answer):"]
    total_chars = 0
    for _, tbl, m_name, m_expr in matched_rows[:6]:
        snippet = m_expr if len(m_expr) <= 1200 else (m_expr[:1200] + " ... [truncated]")
        prefix = f"[{m_name}]" + (f" (table: {tbl})" if tbl else "")
        entry = f"- {prefix}: {snippet}"
        if total_chars + len(entry) > 4000:
            break
        lines.append(entry)
        total_chars += len(entry)

    return "\n".join(lines) if len(lines) > 1 else ""


def _is_data_dictionary_request(question: str) -> bool:
    q = question.strip().lower()
    if re.search(r"\b(generate|create|build|export|make|download|run)\b.*\bdata\s+dictionary\b", q):
        return True
    return bool(re.match(r"^data\s+dictionary\b", q))


def _split_scope_items(raw: str) -> List[str]:
    """Split comma/and/& separated scope items and strip filler words."""
    cleaned = raw.strip().strip(".,;:\"'")
    cleaned = re.sub(r"\s+(?:please|only|just|thanks|thank you)$", "", cleaned, flags=re.IGNORECASE).strip()
    parts = [p.strip().strip("\"'") for p in re.split(r",|;|\band\b|&|\+", cleaned, flags=re.IGNORECASE) if p.strip()]
    out: List[str] = []
    for p in parts:
        p = re.sub(r"^(?:the|only|just|my)\s+", "", p, flags=re.IGNORECASE).strip()
        p = re.sub(r"^(?:display\s+)?folders?\s+", "", p, flags=re.IGNORECASE).strip()
        p = re.sub(r"^(?:measure\s+)?tables?\s+", "", p, flags=re.IGNORECASE).strip()
        if p:
            out.append(p)
    return out


def _resolve_scope_names(raw_items: List[str], known_names: List[str]) -> List[str]:
    """Resolve exact or unambiguous partial user terms against real model names."""
    if not raw_items:
        return []
    if not known_names:
        return list(dict.fromkeys(raw_items))

    known_by_cf = {k.casefold(): k for k in known_names}
    resolved: List[str] = []
    for item in raw_items:
        item_cf = item.casefold()
        if item_cf in known_by_cf:
            resolved.append(known_by_cf[item_cf])
            continue

        # Whole-word match inside known names (e.g. "balance" -> "04 Inventory Balance", "batch" -> "05 Batch").
        token_matches = [
            k for k in known_names
            if re.search(rf"(?<!\w){re.escape(item_cf)}(?!\w)", k.casefold())
        ]
        if token_matches:
            resolved.extend(token_matches)
            continue

        # Fallback substring match (e.g. "invbal" or unspaced partial).
        sub_matches = [k for k in known_names if item_cf in k.casefold()]
        if sub_matches:
            resolved.extend(sub_matches)
        else:
            resolved.append(item)

    return list(dict.fromkeys(resolved))


def _parse_dictionary_scope(
    question: str,
    loaded: Optional[LoadedModel] = None,
) -> Tuple[Optional[str], Optional[List[str]], Optional[List[str]]]:
    """Extract optional measure table, display folder, and data table filters from a chat prompt."""
    q = question.strip()
    folders_override: Optional[List[str]] = None
    table_override: Optional[str] = None
    selected_tables_override: Optional[List[str]] = None

    known_folders: List[str] = []
    if loaded is not None and not loaded.measures_df.empty and "DisplayFolder" in loaded.measures_df.columns:
        known_folders = sorted(
            {
                str(f).strip()
                for f in loaded.measures_df["DisplayFolder"].dropna().tolist()
                if str(f).strip()
            },
            key=len,
            reverse=True,
        )

    known_tables: List[str] = []
    if loaded is not None:
        if loaded.table_names:
            known_tables.extend(str(t).strip() for t in loaded.table_names if str(t).strip())
        elif loaded.tables_meta_df is not None and not loaded.tables_meta_df.empty and "Name" in loaded.tables_meta_df.columns:
            known_tables.extend(str(t).strip() for t in loaded.tables_meta_df["Name"].dropna().tolist() if str(t).strip())
        known_tables = sorted(set(known_tables), key=len, reverse=True)

    # 1. Explicit display folder mentions:
    # e.g. "for folder Material Health", "for display folders Material Health, Cost", "for Material Health folder"
    m_folders = re.search(
        r"\b(?:for|in|only)\s+(?:the\s+)?(?:display\s+)?folders?\s+[\"']?(.+?)[\"']?(?=\s+(?:in|from|for)\s+(?:measure\s+)?tables?\b|\s*[.?!]*$)",
        q,
        flags=re.IGNORECASE,
    )
    if not m_folders:
        m_folders = re.search(
            r"\b(?:for|only)\s+(?:the\s+)?[\"']?([A-Za-z0-9 _\-\\/&]+?)[\"']?\s+(?:display\s+)?folders?\b",
            q,
            flags=re.IGNORECASE,
        )

    if m_folders:
        parts = _split_scope_items(m_folders.group(1))
        if parts and not all(p.lower() in {"all", "all folders"} for p in parts):
            folders_override = _resolve_scope_names(parts, known_folders) if known_folders else parts

    # Also match against known DisplayFolder names in the loaded model if user wrote e.g. "for Material Health"
    if folders_override is None and known_folders:
        q_lower = q.lower()
        matched = [f for f in known_folders if re.search(rf"(?<!\w){re.escape(f.lower())}(?!\w)", q_lower)]
        if matched:
            folders_override = matched

    # 2. Explicit measure table override (e.g. "in measure table _Measures" or "for folder X in table _Measures")
    m_measure_tbl = re.search(
        r"\b(?:in|from)\s+(?:measure\s+)?table\s+[\"']?([A-Za-z0-9 _\-.]+?)[\"']?(?=\s*[.?!]*$|\s+(?:for|with)\b)",
        q,
        flags=re.IGNORECASE,
    )
    if not m_measure_tbl:
        m_measure_tbl = re.search(
            r"\bfor\s+measure\s+table\s+[\"']?([A-Za-z0-9 _\-.]+?)[\"']?(?=\s*[.?!]*$|\s+(?:for|with)\b)",
            q,
            flags=re.IGNORECASE,
        )
    if m_measure_tbl:
        tbl = m_measure_tbl.group(1).strip().strip(".,;:\"'")
        if tbl:
            resolved_mt = _resolve_scope_names([tbl], known_tables) if known_tables else [tbl]
            table_override = resolved_mt[0] if resolved_mt else tbl

    # 3. Explicit selected table(s) filter (e.g. "for table Fact_Inventory", "for tables Balance, Batch", "for table A and table B")
    m_tables = re.search(
        r"\b(?:for|only)\s+(?:the\s+)?tables?\s+[\"']?(.+?)[\"']?(?=\s+(?:in|from)\s+(?:measure\s+)?table\b|\s+(?:and|with)\s+(?:the\s+)?(?:display\s+)?folders?\b|\s*[.?!]*$)",
        q,
        flags=re.IGNORECASE,
    )
    if not m_tables:
        m_tables = re.search(
            r"\b(?:for|only)\s+(?:the\s+)?[\"']?([A-Za-z0-9 _\-.,&+]+?)[\"']?\s+tables?\b",
            q,
            flags=re.IGNORECASE,
        )
    if m_tables:
        t_parts = _split_scope_items(m_tables.group(1))
        if t_parts and not all(p.lower() in {"all", "all tables", "measure"} for p in t_parts):
            selected_tables_override = _resolve_scope_names(t_parts, known_tables) if known_tables else t_parts

    # 4. Free-text parser for partial or full names after "for ..." (e.g. "Generate data dictionary for balance and batch").
    # Runs before exact full-prompt scanning so an exact match on "Batch" cannot mask a partial match on "balance" -> "04 Inventory Balance".
    if selected_tables_override is None and folders_override is None and table_override is None and (known_tables or known_folders):
        m_free = re.search(
            r"\b(?:for|only|just)\s+(?:the\s+)?[\"']?(.+?)[\"']?\s*$",
            q,
            flags=re.IGNORECASE,
        )
        if m_free:
            free_parts = _split_scope_items(m_free.group(1))
            free_parts = [p for p in free_parts if p.lower() not in {"all", "whole model", "full model", "everything", "model"}]
            if free_parts:
                matched_t: List[str] = []
                matched_f: List[str] = []
                for p in free_parts:
                    p_cf = p.casefold()
                    t_hits = [k for k in known_tables if re.search(rf"(?<!\w){re.escape(p_cf)}(?!\w)", k.casefold())]
                    f_hits = [k for k in known_folders if re.search(rf"(?<!\w){re.escape(p_cf)}(?!\w)", k.casefold())]
                    if t_hits:
                        matched_t.extend(t_hits)
                    elif f_hits:
                        matched_f.extend(f_hits)
                if matched_t:
                    selected_tables_override = list(dict.fromkeys(matched_t))
                if matched_f:
                    folders_override = list(dict.fromkeys(matched_f))

    # 5. Also match exact known table names directly anywhere in the prompt as a fallback.
    if selected_tables_override is None and known_tables:
        q_lower = q.lower()
        excluded_cf = {table_override.casefold()} if table_override else set()
        if folders_override:
            excluded_cf.update(f.casefold() for f in folders_override)
        matched_tables = [
            t for t in known_tables
            if t.casefold() not in excluded_cf
            and re.search(rf"(?<!\w){re.escape(t.lower())}(?!\w)", q_lower)
        ]
        if matched_tables:
            selected_tables_override = matched_tables

    return table_override, folders_override, selected_tables_override


def _launch_dictionary_job(
    *,
    sess: UserSession,
    loaded: LoadedModel,
    provider: str,
    api_key: str,
    model_name: str,
    fallback_providers: Dict[str, Tuple[str, List[str]]],
    measure_table_override: Optional[str] = None,
    display_folders_override: Optional[List[str]] = None,
    tables_override: Optional[List[str]] = None,
) -> str:
    job_id = secrets.token_hex(8)
    job: Dict[str, Any] = {
        "id": job_id,
        "status": "running",
        "logs": ["Preparing model metadata..."],
        "filename": "",
        "bytes": None,
        "summary": None,
        "error": "",
    }
    with state.lock:
        if len(sess.dictionary_jobs) >= 5:
            oldest_key = next(iter(sess.dictionary_jobs))
            sess.dictionary_jobs.pop(oldest_key, None)
        sess.dictionary_jobs[job_id] = job

    def _progress(msg: str) -> None:
        with state.lock:
            job["logs"].append(msg)
            if len(job["logs"]) > 12:
                job["logs"] = job["logs"][-12:]

    def _worker() -> None:
        try:
            fname, xlsx_bytes, stats = generate_data_dictionary(
                model=loaded,
                primary_provider=provider,
                primary_key=api_key,
                primary_model=model_name,
                fallback_providers=fallback_providers,
                cache_store=sess.dictionary_cache,
                measure_table_override=measure_table_override,
                display_folders_override=display_folders_override,
                column_tables_override=tables_override,
                progress_cb=_progress,
            )
            with state.lock:
                job["filename"] = fname
                job["bytes"] = xlsx_bytes
                job["summary"] = stats
                job["status"] = "done"
                job["logs"].append(f"Ready: {fname}")
        except Exception as exc:
            with state.lock:
                job["status"] = "error"
                job["error"] = str(exc)
                job["logs"].append(f"Failed: {exc}")

    threading.Thread(target=_worker, daemon=True).start()
    return job_id


@app.post("/api/dictionary/start")
def start_dictionary(req: DictionaryStartRequest, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    cloud = is_cloud_mode()
    with state.lock:
        provider = sess.prefs.provider.strip().lower()
        api_key = sess.api_keys.get(provider, "")
        loaded = sess.loaded_model
        model_name = sess.prefs.model_name
        fallback_providers: Dict[str, Tuple[str, List[str]]] = {}
        for p, env_var in PROVIDER_ENV_VARS.items():
            if cloud and p == "ollama":
                continue
            p_key = sess.api_keys.get(p, "")
            if env_var and not p_key:
                continue
            fallback_providers[p] = (p_key, _active_models_for(p))

    if PROVIDER_ENV_VARS.get(provider) and not api_key and not fallback_providers:
        raise HTTPException(status_code=400, detail=f"Please save your {provider} API key first.")
    if loaded is None:
        raise HTTPException(status_code=400, detail="Please connect a Power BI model or load a .pbix file first.")

    job_id = _launch_dictionary_job(
        sess=sess,
        loaded=loaded,
        provider=provider,
        api_key=api_key,
        model_name=model_name,
        fallback_providers=fallback_providers,
        measure_table_override=req.measure_table,
        display_folders_override=req.display_folders,
        tables_override=req.tables,
    )
    return {"ok": True, "job_id": job_id}


@app.get("/api/dictionary/status/{job_id}")
def dictionary_status(job_id: str, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        job = sess.dictionary_jobs.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Data dictionary job not found or expired.")
        return {
            "id": job["id"],
            "status": job["status"],
            "logs": list(job["logs"]),
            "filename": job["filename"],
            "summary": job["summary"],
            "error": job["error"],
            "download_url": f"/api/dictionary/download/{job_id}" if job["status"] == "done" else "",
        }


@app.get("/api/dictionary/download/{job_id}")
def dictionary_download(job_id: str, request: Request) -> Response:
    sess, _ = _resolve_session(request)
    with state.lock:
        job = sess.dictionary_jobs.get(job_id)
        if not job or job["status"] != "done" or not job["bytes"]:
            raise HTTPException(status_code=404, detail="Data dictionary file is not available.")
        data_bytes = job["bytes"]
        fname = job["filename"] or "Data_Dictionary.xlsx"

    return Response(
        content=data_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/chat/clear")
def clear_chat(request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        chat_sess = sess.chat_store.clear_active_session()
        return {
            "ok": True,
            "active_chat_id": chat_sess["id"],
            "active_messages": [],
            "chats": sess.chat_store.list_summaries(),
        }


@app.get("/api/chats")
def list_chats(request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        chat_sess = sess.chat_store.get_active_session()
        return {
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
        }


@app.post("/api/chats/new")
def new_chat(request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        pbix_name = sess.loaded_model.file_name if sess.loaded_model else ""
        chat_sess = sess.chat_store.create_session(pbix_file=pbix_name)
        return {
            "ok": True,
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
        }


@app.post("/api/chats/{chat_id}/select")
def select_chat(chat_id: str, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        chat_sess = sess.chat_store.select_session(chat_id)
        if chat_sess is None:
            raise HTTPException(status_code=404, detail="Chat session not found.")
        return {
            "ok": True,
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
        }


@app.delete("/api/chats/{chat_id}")
def delete_chat(chat_id: str, request: Request, response: Response) -> Dict[str, Any]:
    sess, new_cookie = _resolve_session(request)
    _attach_anon_cookie(response, request, new_cookie)
    with state.lock:
        chat_sess = sess.chat_store.delete_session(chat_id)
        return {
            "ok": True,
            "active_chat_id": chat_sess["id"],
            "active_messages": chat_sess.get("messages", []),
            "chats": sess.chat_store.list_summaries(),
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
