"""Power BI Service & Microsoft Fabric REST client for live semantic model schema and DAX queries."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import pandas as pd
import requests

from pbix_loader import AUTO_DATE_PREFIXES, is_auto_date_table

POWERBI_API_BASE = "https://api.powerbi.com/v1.0/myorg"
FABRIC_API_BASE = "https://api.fabric.microsoft.com/v1"
ONELAKE_DFS_BASE = "https://onelake.dfs.fabric.microsoft.com"
POWERBI_SCOPE = "https://analysis.windows.net/powerbi/api/.default"
FABRIC_SCOPE = "https://api.fabric.microsoft.com/.default"
ONELAKE_SCOPE = "https://storage.azure.com/.default"

_TOKEN_CACHE: Dict[Tuple[str, str, str, str], Tuple[str, float]] = {}
_TOKEN_LOCK = threading.Lock()


@dataclass
class PbiConfig:
    """Service Principal credentials for Microsoft Entra ID / Power BI / Fabric."""

    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""

    def is_configured(self) -> bool:
        return bool(self.tenant_id.strip() and self.client_id.strip() and self.client_secret.strip())


def load_pbi_config_from_env() -> PbiConfig:
    """Load default Power BI Service Principal credentials from environment variables."""
    return PbiConfig(
        tenant_id=os.getenv("PBI_TENANT_ID", "").strip(),
        client_id=os.getenv("PBI_CLIENT_ID", "").strip(),
        client_secret=os.getenv("PBI_CLIENT_SECRET", "").strip(),
    )


def _extract_error(resp: requests.Response) -> str:
    try:
        data = resp.json()
        if isinstance(data, dict):
            if "error_description" in data:
                return f"HTTP {resp.status_code}: {data['error_description']}"
            err = data.get("error")
            if isinstance(err, dict):
                code = err.get("code", "")
                msg = err.get("message", "") or err.get("pbi.error", {}).get("details", [{}])[0].get("detail", {}).get("value", "")
                details = err.get("pbi.error", {}).get("details", [])
                detail_msgs = []
                for item in details:
                    val = item.get("detail", {}).get("value")
                    if val:
                        detail_msgs.append(str(val))
                extra = f" ({'; '.join(detail_msgs)})" if detail_msgs else ""
                return f"HTTP {resp.status_code} [{code}]: {msg}{extra}".strip()
            if err:
                return f"HTTP {resp.status_code}: {err}"
            if "message" in data:
                return f"HTTP {resp.status_code}: {data['message']}"
    except Exception:
        pass
    return f"HTTP {resp.status_code}: {resp.text[:350]}"


def get_access_token(config: PbiConfig, scope: str = POWERBI_SCOPE) -> str:
    """Acquire (or reuse cached) OAuth2 client_credentials token from Microsoft Entra ID."""
    tenant = config.tenant_id.strip()
    client_id = config.client_id.strip()
    secret = config.client_secret.strip()
    if not (tenant and client_id and secret):
        raise ValueError("Power BI Tenant ID, Client ID, and Client Secret are required.")

    cache_key = (tenant, client_id, secret, scope)
    now = time.time()
    with _TOKEN_LOCK:
        cached = _TOKEN_CACHE.get(cache_key)
        if cached and cached[1] > now + 60:
            return cached[0]

    token_url = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
    resp = requests.post(
        token_url,
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": secret,
            "scope": scope,
        },
        timeout=25,
    )
    if not resp.ok:
        raise RuntimeError(f"Microsoft sign-in failed: {_extract_error(resp)}")

    payload = resp.json()
    token = str(payload.get("access_token", "")).strip()
    if not token:
        raise RuntimeError("Microsoft Entra ID returned an empty access token.")
    expires_in = int(payload.get("expires_in", 3600))

    with _TOKEN_LOCK:
        _TOKEN_CACHE[cache_key] = (token, now + expires_in)
    return token


def _headers(token: str) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


def list_workspaces(config: PbiConfig) -> List[Dict[str, str]]:
    """List Power BI / Fabric workspaces accessible to the Service Principal."""
    token = get_access_token(config, POWERBI_SCOPE)
    resp = requests.get(f"{POWERBI_API_BASE}/groups?$top=200", headers=_headers(token), timeout=25)
    if not resp.ok:
        raise RuntimeError(f"Could not list workspaces: {_extract_error(resp)}")
    items = resp.json().get("value", [])
    workspaces = [
        {"id": str(w.get("id", "")), "name": str(w.get("name", "Workspace"))}
        for w in items
        if w.get("id")
    ]
    workspaces.sort(key=lambda w: w["name"].lower())
    return workspaces


def list_datasets(config: PbiConfig, workspace_id: str) -> List[Dict[str, Any]]:
    """List semantic models (datasets) inside the selected workspace."""
    token = get_access_token(config, POWERBI_SCOPE)
    resp = requests.get(
        f"{POWERBI_API_BASE}/groups/{workspace_id}/datasets",
        headers=_headers(token),
        timeout=25,
    )
    if not resp.ok:
        raise RuntimeError(f"Could not list semantic models: {_extract_error(resp)}")
    items = resp.json().get("value", [])
    models = []
    for ds in items:
        ds_id = str(ds.get("id", "")).strip()
        if not ds_id:
            continue
        models.append(
            {
                "id": ds_id,
                "name": str(ds.get("name", "Semantic Model")),
                "configured_by": str(ds.get("configuredBy", "")),
                "storage_mode": str(ds.get("targetStorageMode", "")),
            }
        )
    models.sort(key=lambda m: m["name"].lower())
    return models


def _poll_fabric_lro(resp: requests.Response, token: str, max_wait_s: float = 45.0) -> Dict[str, Any]:
    if resp.status_code == 200:
        return resp.json()
    if resp.status_code != 202:
        raise RuntimeError(_extract_error(resp))

    location = resp.headers.get("Location", "").strip()
    op_id = resp.headers.get("x-ms-operation-id", "").strip()
    retry_after = float(resp.headers.get("Retry-After", "1") or "1")
    poll_url = location or (f"{FABRIC_API_BASE}/operations/{op_id}" if op_id else "")
    if not poll_url:
        raise RuntimeError("Fabric operation did not return a polling Location header.")

    deadline = time.time() + max_wait_s
    while time.time() < deadline:
        time.sleep(min(max(retry_after, 0.5), 3.0))
        poll_resp = requests.get(poll_url, headers=_headers(token), timeout=25)
        if not poll_resp.ok:
            raise RuntimeError(_extract_error(poll_resp))
        data = poll_resp.json()
        if "definition" in data:
            return data
        status = str(data.get("status", "")).lower()
        if status == "succeeded":
            result_url = poll_resp.headers.get("Location") or (
                f"{FABRIC_API_BASE}/operations/{op_id}/result" if op_id else ""
            )
            if not result_url:
                return data
            res_resp = requests.get(result_url, headers=_headers(token), timeout=25)
            if not res_resp.ok:
                raise RuntimeError(_extract_error(res_resp))
            return res_resp.json()
        if status in {"failed", "cancelled", "canceled"}:
            err_msg = data.get("error", {}).get("message", status)
            raise RuntimeError(f"Fabric schema fetch {status}: {err_msg}")

    raise RuntimeError("Timed out waiting for Fabric semantic model definition.")


def _join_expr(expr: Any) -> str:
    if expr is None:
        return ""
    if isinstance(expr, list):
        return "\n".join(str(x) for x in expr).strip()
    return str(expr).strip()


def extract_source_table(query_def: Any, fallback_table: str) -> str:
    """Resolve physical source table name from Power Query M or SQL expression."""
    if not isinstance(query_def, str) or not query_def.strip():
        return fallback_table

    m = re.search(r'EntityName\s*=\s*"([^"]+)"', query_def, re.IGNORECASE)
    if m:
        return m.group(1).strip()

    item_matches = re.findall(r'Item\s*=\s*"([^"]+)"', query_def, re.IGNORECASE)
    if item_matches:
        return item_matches[-1].strip()

    sql_matches = re.findall(
        r'FROM\s+(?:(?:"[^"]+"|\[[^\]]+\]|[A-Za-z0-9_]+)\s*\.\s*){0,2}("[^"]+"|\[[^\]]+\]|[A-Za-z0-9_]+)',
        query_def,
        re.IGNORECASE,
    )
    if sql_matches:
        return sql_matches[-1].strip().strip('"').strip("[]")

    name_matches = re.findall(r'\{\s*\[\s*Name\s*=\s*"([^"]+)"', query_def, re.IGNORECASE)
    if name_matches:
        return name_matches[-1].strip()

    return fallback_table


def extract_m_rename_map(query_def: Any) -> Dict[str, str]:
    """Extract {renamed_col_lower: original_source_col} from Power Query M rename pairs."""
    rename_map: Dict[str, str] = {}
    if not isinstance(query_def, str) or not query_def.strip():
        return rename_map
    for orig, renamed in re.findall(r'\{\s*"([^"]+)"\s*,\s*"([^"]+)"\s*\}', query_def):
        rename_map[renamed.strip().casefold()] = orig.strip()
    return rename_map


def resolve_original_column_name(name: str, renames: Dict[str, str]) -> str:
    """Walk chained M rename pairs backwards to reach the original source column name."""
    curr = str(name).strip()
    visited: set[str] = set()
    while curr and curr.casefold() in renames and curr.casefold() not in visited:
        visited.add(curr.casefold())
        curr = renames[curr.casefold()]
    return curr


def extract_tables_meta_from_tmsl(model_json: Dict[str, Any]) -> pd.DataFrame:
    """Extract rich table-level metadata (Source Table, StorageMode, IsHidden, Expression) from model.bim JSON."""
    model_obj = model_json.get("model", model_json)
    rows: List[Dict[str, Any]] = []
    for tbl in model_obj.get("tables", []):
        t_name = str(tbl.get("name", "")).strip()
        if not t_name or is_auto_date_table(t_name):
            continue
        if tbl.get("isPrivate") or tbl.get("showAsVariationOnly"):
            continue
        partitions = tbl.get("partitions", []) or []
        part = partitions[0] if partitions else {}
        src = part.get("source", {}) or {}
        src_type = str(src.get("type", "") or "").strip().lower()
        q_def = _join_expr(src.get("expression", ""))
        storage_mode = str(part.get("mode", tbl.get("mode", "")) or "").strip()
        rows.append(
            {
                "Name": t_name,
                "Source Table": extract_source_table(q_def, t_name),
                "StorageMode": storage_mode,
                "IsHidden": bool(tbl.get("isHidden", False)),
                # Omit Power Query M partition scripts; only include DAX calculated-table expressions.
                "Expression": q_def if src_type == "calculated" else "",
            }
        )
    return pd.DataFrame(rows)


def _parse_tmsl_model_json(model_json: Dict[str, Any]) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, List[str]]:
    """Extract schema, relationships, measures, calculated columns, and table names from model.bim JSON."""
    model_obj = model_json.get("model", model_json)
    raw_tables = model_obj.get("tables", [])

    table_names: List[str] = []
    schema_rows: List[Dict[str, Any]] = []
    measure_rows: List[Dict[str, Any]] = []
    calc_col_rows: List[Dict[str, Any]] = []

    for tbl in raw_tables:
        t_name = str(tbl.get("name", "")).strip()
        if not t_name or is_auto_date_table(t_name):
            continue
        if tbl.get("isHidden") and t_name.startswith(AUTO_DATE_PREFIXES):
            continue
        if tbl.get("isPrivate") or tbl.get("showAsVariationOnly"):
            continue
        table_names.append(t_name)

        partitions = tbl.get("partitions", []) or []
        q_def = _join_expr((partitions[0].get("source", {}) or {}).get("expression", "")) if partitions else ""
        src_table = extract_source_table(q_def, t_name)
        renames = extract_m_rename_map(q_def)

        for col in tbl.get("columns", []):
            c_name = str(col.get("name", "")).strip()
            if not c_name or c_name.startswith("RowNumber-") or str(col.get("type", "")).strip() == "rowNumber":
                continue
            dtype = str(col.get("dataType", "string"))
            col_type = str(col.get("type", "data") or "data")
            col_expr = _join_expr(col.get("expression", ""))
            raw_src_col = str(col.get("sourceColumn", "") or "").strip()
            if raw_src_col and raw_src_col.casefold() in renames:
                resolved_src_col = resolve_original_column_name(raw_src_col, renames)
            elif c_name.casefold() in renames:
                resolved_src_col = resolve_original_column_name(c_name, renames)
            else:
                resolved_src_col = raw_src_col

            schema_rows.append(
                {
                    "TableName": t_name,
                    "Source Table": src_table,
                    "ColumnName": c_name,
                    "Source Column": resolved_src_col,
                    "Description": str(col.get("description", "") or "").strip(),
                    "PandasDataType": dtype,
                    "Type": col_type,
                    "Expression": col_expr,
                    "FormatString": str(col.get("formatString", "") or "").strip(),
                    "SummarizeBy": str(col.get("summarizeBy", "") or "").strip(),
                    "IsHidden": bool(col.get("isHidden", False)),
                    "IsKey": bool(col.get("isKey", False)),
                    "IsUnique": bool(col.get("isUnique", False)),
                    "IsNullable": col.get("isNullable", True),
                    "SortByColumn": str(col.get("sortByColumn", "") or "").strip(),
                    "DisplayFolder": str(col.get("displayFolder", "") or "").strip(),
                }
            )
            if col_type == "calculated" and col_expr:
                calc_col_rows.append(
                    {
                        "TableName": t_name,
                        "ColumnName": c_name,
                        "Expression": col_expr,
                    }
                )

        for m in tbl.get("measures", []):
            m_name = str(m.get("name", "")).strip()
            if not m_name:
                continue
            expr = _join_expr(m.get("expression", ""))
            measure_rows.append(
                {
                    "TableName": t_name,
                    "Name": m_name,
                    "Description": str(m.get("description", "") or "").strip(),
                    "Expression": expr,
                    "DataType": str(m.get("dataType", "") or "").strip(),
                    "IsHidden": bool(m.get("isHidden", False)),
                    "DisplayFolder": str(m.get("displayFolder", "") or "").strip(),
                }
            )

    rel_rows: List[Dict[str, Any]] = []
    visible = set(table_names)
    for rel in model_obj.get("relationships", []):
        ft = str(rel.get("fromTable", "")).strip()
        fc = str(rel.get("fromColumn", "")).strip()
        tt = str(rel.get("toTable", "")).strip()
        tc = str(rel.get("toColumn", "")).strip()
        if ft in visible and tt in visible:
            from_card = str(rel.get("fromCardinality", "many") or "many")
            to_card = str(rel.get("toCardinality", "one") or "one")
            rel_rows.append(
                {
                    "FromTableName": ft,
                    "FromColumnName": fc,
                    "FromCardinality": from_card,
                    "ToTableName": tt,
                    "ToColumnName": tc,
                    "ToCardinality": to_card,
                    "Cardinality": f"{from_card}To{to_card}",
                    "IsActive": bool(rel.get("isActive", True)),
                    "CrossFilteringBehavior": str(rel.get("crossFilteringBehavior", "") or "").strip(),
                }
            )

    return (
        pd.DataFrame(schema_rows),
        pd.DataFrame(rel_rows),
        pd.DataFrame(measure_rows),
        pd.DataFrame(calc_col_rows),
        table_names,
    )


def _fetch_schema_via_fabric_tmsl(
    config: PbiConfig,
    workspace_id: str,
    dataset_id: str,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, List[str], pd.DataFrame]:
    token = get_access_token(config, FABRIC_SCOPE)
    url = f"{FABRIC_API_BASE}/workspaces/{workspace_id}/semanticModels/{dataset_id}/getDefinition?format=TMSL"
    resp = requests.post(url, headers=_headers(token), json={}, timeout=30)
    data = _poll_fabric_lro(resp, token)
    parts = data.get("definition", {}).get("parts", [])
    model_part = next((p for p in parts if str(p.get("path", "")).lower().endswith("model.bim")), None)
    if not model_part or not model_part.get("payload"):
        raise RuntimeError("Fabric getDefinition response did not include model.bim.")

    decoded = base64.b64decode(model_part["payload"]).decode("utf-8")
    model_json = json.loads(decoded)
    schema_df, rel_df, measures_df, calc_cols_df, table_names = _parse_tmsl_model_json(model_json)
    tables_meta_df = extract_tables_meta_from_tmsl(model_json)
    return schema_df, rel_df, measures_df, calc_cols_df, table_names, tables_meta_df


def _fetch_schema_via_admin_scanner(
    config: PbiConfig,
    workspace_id: str,
    dataset_id: str,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, List[str]]:
    token = get_access_token(config, POWERBI_SCOPE)
    start_url = (
        f"{POWERBI_API_BASE}/admin/workspaces/getInfo"
        "?datasetSchema=true&datasetExpressions=true"
    )
    resp = requests.post(
        start_url,
        headers=_headers(token),
        json={"workspaces": [workspace_id]},
        timeout=25,
    )
    if not resp.ok:
        raise RuntimeError(_extract_error(resp))

    scan_id = str(resp.json().get("id", "")).strip()
    if not scan_id:
        raise RuntimeError("Power BI Scanner API did not return a scan id.")

    deadline = time.time() + 45.0
    while time.time() < deadline:
        time.sleep(1.0)
        st_resp = requests.get(
            f"{POWERBI_API_BASE}/admin/workspaces/scanStatus/{scan_id}",
            headers=_headers(token),
            timeout=25,
        )
        if not st_resp.ok:
            raise RuntimeError(_extract_error(st_resp))
        status = str(st_resp.json().get("status", "")).lower()
        if status == "succeeded":
            break
        if status in {"failed", "cancelled", "canceled"}:
            raise RuntimeError(f"Workspace metadata scan {status}.")
    else:
        raise RuntimeError("Timed out waiting for workspace metadata scan.")

    res_resp = requests.get(
        f"{POWERBI_API_BASE}/admin/workspaces/scanResult/{scan_id}",
        headers=_headers(token),
        timeout=30,
    )
    if not res_resp.ok:
        raise RuntimeError(_extract_error(res_resp))

    workspaces = res_resp.json().get("workspaces", [])
    target_ds: Optional[Dict[str, Any]] = None
    for ws in workspaces:
        for ds in ws.get("datasets", []):
            if str(ds.get("id", "")).lower() == dataset_id.lower():
                target_ds = ds
                break
        if target_ds is not None:
            break

    if target_ds is None:
        raise RuntimeError("Semantic model schema was not returned by the Scanner API.")

    table_names: List[str] = []
    schema_rows: List[Dict[str, Any]] = []
    measure_rows: List[Dict[str, Any]] = []
    calc_col_rows: List[Dict[str, Any]] = []

    for tbl in target_ds.get("tables", []):
        t_name = str(tbl.get("name", "")).strip()
        if not t_name or is_auto_date_table(t_name):
            continue
        table_names.append(t_name)

        for col in tbl.get("columns", []):
            c_name = str(col.get("name", "")).strip()
            if not c_name or c_name.startswith("RowNumber-"):
                continue
            schema_rows.append(
                {
                    "TableName": t_name,
                    "ColumnName": c_name,
                    "PandasDataType": str(col.get("dataType", "string")),
                    "IsHidden": bool(col.get("isHidden", False)),
                    "DisplayFolder": str(col.get("displayFolder", "") or "").strip(),
                }
            )
            if col.get("columnType") == "Calculated" and col.get("expression"):
                calc_col_rows.append(
                    {
                        "TableName": t_name,
                        "ColumnName": c_name,
                        "Expression": str(col.get("expression", "")).strip(),
                    }
                )

        for m in tbl.get("measures", []):
            m_name = str(m.get("name", "")).strip()
            if not m_name:
                continue
            measure_rows.append(
                {
                    "TableName": t_name,
                    "Name": m_name,
                    "Expression": str(m.get("expression", "")).strip(),
                    "DisplayFolder": str(m.get("displayFolder", "") or "").strip(),
                }
            )

    rel_rows: List[Dict[str, Any]] = []
    visible = set(table_names)
    for rel in target_ds.get("relationships", []):
        ft = str(rel.get("fromTable", "")).strip()
        fc = str(rel.get("fromColumn", "")).strip()
        tt = str(rel.get("toTable", "")).strip()
        tc = str(rel.get("toColumn", "")).strip()
        if ft in visible and tt in visible:
            rel_rows.append(
                {
                    "FromTableName": ft,
                    "FromColumnName": fc,
                    "ToTableName": tt,
                    "ToColumnName": tc,
                    "Cardinality": str(rel.get("crossFilteringBehavior", "")),
                    "IsActive": bool(rel.get("isActive", True)),
                }
            )

    return (
        pd.DataFrame(schema_rows),
        pd.DataFrame(rel_rows),
        pd.DataFrame(measure_rows),
        pd.DataFrame(calc_col_rows),
        table_names,
    )


def _short_dtype(raw_dtype: Any) -> str:
    val = str(raw_dtype or "").strip().lower()
    mapping = {
        "int64": "int",
        "integer": "int",
        "double": "float",
        "decimal": "dec",
        "boolean": "bool",
        "datetime": "date",
        "datetime64[ns]": "date",
        "string": "str",
        "object": "str",
    }
    return mapping.get(val, val or "str")


def build_dax_schema_prompt(
    table_names: List[str],
    schema_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
    measures_df: pd.DataFrame,
    calc_columns_df: pd.DataFrame,
) -> str:
    """Build a compact, metadata-only schema prompt formatted for DAX queries within tight LLM token budgets."""
    rel_cols: set[Tuple[str, str]] = set()
    if not relationships_df.empty:
        for _, row in relationships_df.iterrows():
            rel_cols.add((str(row.get("FromTableName", "")), str(row.get("FromColumnName", ""))))
            rel_cols.add((str(row.get("ToTableName", "")), str(row.get("ToColumnName", ""))))

    total_measures = 0 if measures_df.empty else len(measures_df)
    include_short_expr = total_measures <= 30

    lines: List[str] = ["### TABLES, COLUMNS & MEASURES (Power BI Semantic Model)"]
    for table_name in table_names:
        col_groups: Dict[str, List[str]] = {}
        col_total = 0
        if not schema_df.empty and "TableName" in schema_df.columns:
            t_cols = schema_df[schema_df["TableName"] == table_name]
            visible_cols = [
                row for _, row in t_cols.iterrows()
                if not bool(row.get("IsHidden")) or (table_name, str(row.get("ColumnName", ""))) in rel_cols
            ]
            chosen_cols = visible_cols if visible_cols else [row for _, row in t_cols.iterrows()]
            col_total = len(chosen_cols)
            for row in chosen_cols[:80]:
                col_name = str(row.get("ColumnName", "")).strip()
                dtype = _short_dtype(row.get("PandasDataType", "str"))
                folder = str(row.get("DisplayFolder", "") or "").strip()
                col_groups.setdefault(folder, []).append(f"{col_name}({dtype})")

        meas_groups: Dict[str, List[str]] = {}
        if not measures_df.empty and "TableName" in measures_df.columns:
            t_meas = measures_df[measures_df["TableName"] == table_name]
            for _, row in t_meas.iterrows():
                m_name = str(row.get("Name", "")).strip()
                if not m_name:
                    continue
                folder = str(row.get("DisplayFolder", "") or "").strip()
                if include_short_expr:
                    expr = " ".join(str(row.get("Expression", "")).split())
                    if expr and len(expr) <= 70:
                        meas_groups.setdefault(folder, []).append(f"[{m_name}]={expr}")
                        continue
                meas_groups.setdefault(folder, []).append(f"[{m_name}]")

        if not col_groups and not meas_groups:
            continue

        lines.append(f"\nTable '{table_name}':")
        for folder, items in col_groups.items():
            prefix = f"  Cols [Folder: {folder}]: " if folder else "  Cols: "
            lines.append(prefix + ", ".join(items))
        if col_total > 80:
            lines.append(f"  ...+{col_total - 80} more columns")
        for folder, items in meas_groups.items():
            prefix = f"  Measures [Folder: {folder}]: " if folder else "  Measures: "
            lines.append(prefix + ", ".join(items))

    if not relationships_df.empty:
        rel_lines: List[str] = []
        for _, row in relationships_df.iterrows():
            ft = row.get("FromTableName", "?")
            fc = row.get("FromColumnName", "?")
            tt = row.get("ToTableName", "?")
            tc = row.get("ToColumnName", "?")
            active = "" if row.get("IsActive", True) else " [inactive]"
            rel_lines.append(f"'{ft}'[{fc}]->'{tt}'[{tc}]{active}")
        if rel_lines:
            lines.append("\n### RELATIONSHIPS\n" + "; ".join(rel_lines[:80]))

    return "\n".join(lines)


def fetch_semantic_model_schema(
    config: PbiConfig,
    workspace_id: str,
    dataset_id: str,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, List[str], str, pd.DataFrame]:
    """Fetch semantic model schema via Fabric TMSL API, falling back to Admin Scanner API."""
    errors: List[str] = []

    try:
        schema_df, rel_df, measures_df, calc_cols_df, table_names, tables_meta_df = _fetch_schema_via_fabric_tmsl(
            config, workspace_id, dataset_id
        )
        prompt = build_dax_schema_prompt(table_names, schema_df, rel_df, measures_df, calc_cols_df)
        return schema_df, rel_df, measures_df, calc_cols_df, table_names, prompt, tables_meta_df
    except Exception as exc:
        errors.append(f"Fabric getDefinition: {exc}")

    try:
        schema_df, rel_df, measures_df, calc_cols_df, table_names = _fetch_schema_via_admin_scanner(
            config, workspace_id, dataset_id
        )
        tables_meta_df = pd.DataFrame(
            [{"Name": t, "Source Table": t, "StorageMode": "", "IsHidden": False, "Expression": ""} for t in table_names]
        )
        prompt = build_dax_schema_prompt(table_names, schema_df, rel_df, measures_df, calc_cols_df)
        return schema_df, rel_df, measures_df, calc_cols_df, table_names, prompt, tables_meta_df
    except Exception as exc:
        errors.append(f"Scanner API: {exc}")

    raise RuntimeError(
        "Could not read the semantic model schema automatically. "
        "Make sure the workspace is on a Fabric capacity or read-only admin metadata scanning is enabled in the Power BI Admin Portal. "
        f"Details: {' | '.join(errors)}"
    )


def _clean_dax_column_name(raw_name: str) -> str:
    """Turn Power BI executeQueries column names like 'Sales[Region]' or '[Total]' into clean names."""
    name = str(raw_name).strip()
    if "[" in name and name.endswith("]"):
        inside = name[name.find("[") + 1 : -1].strip()
        if inside:
            return inside
    return name


def execute_dax_query(
    config: PbiConfig,
    workspace_id: str,
    dataset_id: str,
    dax_query: str,
) -> Any:
    """Run a DAX query via Power BI REST API executeQueries and return DataFrame or scalar."""
    token = get_access_token(config, POWERBI_SCOPE)
    url = f"{POWERBI_API_BASE}/groups/{workspace_id}/datasets/{dataset_id}/executeQueries"
    body = {
        "queries": [{"query": dax_query}],
        "serializerSettings": {"includeNulls": True},
    }
    resp = requests.post(url, headers=_headers(token), json=body, timeout=45)
    if not resp.ok:
        raise RuntimeError(f"Power BI DAX error: {_extract_error(resp)}")

    payload = resp.json()
    results = payload.get("results", [])
    if not results:
        return pd.DataFrame()
    first = results[0]
    if first.get("error"):
        raise RuntimeError(f"Power BI DAX error: {first['error'].get('message', first['error'])}")

    tables = first.get("tables", [])
    if not tables:
        return pd.DataFrame()
    rows = tables[0].get("rows", [])
    if not rows:
        return pd.DataFrame()

    raw_df = pd.DataFrame(rows)
    seen: Dict[str, int] = {}
    cleaned_cols: List[str] = []
    for col in raw_df.columns:
        base = _clean_dax_column_name(col)
        count = seen.get(base, 0)
        seen[base] = count + 1
        cleaned_cols.append(base if count == 0 else f"{base} ({count + 1})")
    raw_df.columns = cleaned_cols

    if len(raw_df) == 1 and len(raw_df.columns) == 1:
        return raw_df.iloc[0, 0]
    return raw_df


def resolve_lakehouse_id(
    config: PbiConfig,
    workspace_id: str,
    lakehouse_name: str = "Documentation_Lakehouse",
) -> Optional[str]:
    """Return the Fabric Lakehouse GUID matching `lakehouse_name` in `workspace_id`, or None."""
    token = get_access_token(config, FABRIC_SCOPE)
    url = f"{FABRIC_API_BASE}/workspaces/{workspace_id}/lakehouses"
    resp = requests.get(url, headers=_headers(token), timeout=25)
    if not resp.ok:
        raise RuntimeError(f"Could not list Lakehouses: {_extract_error(resp)}")
    target = lakehouse_name.strip().casefold()
    for item in resp.json().get("value", []):
        if str(item.get("displayName", "")).strip().casefold() == target:
            return str(item.get("id", "")).strip() or None
    return None


def resolve_lakehouse_location(
    config: PbiConfig,
    preferred_workspace_id: str,
    lakehouse_name: str = "Documentation_Lakehouse",
    doc_workspace_hint: str = "",
) -> Optional[Tuple[str, str, str]]:
    """Find (workspace_id, workspace_name, lakehouse_id) across preferred or any accessible workspace."""
    hint = doc_workspace_hint.strip()
    workspaces: Optional[List[Dict[str, str]]] = None

    if hint:
        try:
            workspaces = list_workspaces(config)
        except Exception:
            workspaces = []
        hint_cf = hint.casefold()
        for ws in workspaces:
            if ws["id"].casefold() == hint_cf or ws["name"].strip().casefold() == hint_cf:
                lh_id = resolve_lakehouse_id(config, ws["id"], lakehouse_name)
                if lh_id:
                    return ws["id"], ws["name"], lh_id
                return None

    if preferred_workspace_id:
        lh_id = resolve_lakehouse_id(config, preferred_workspace_id, lakehouse_name)
        if lh_id:
            return preferred_workspace_id, "", lh_id

    if workspaces is None:
        workspaces = list_workspaces(config)

    for ws in workspaces:
        if ws["id"] == preferred_workspace_id:
            continue
        try:
            lh_id = resolve_lakehouse_id(config, ws["id"], lakehouse_name)
        except Exception:
            lh_id = None
        if lh_id:
            return ws["id"], ws["name"], lh_id
    return None


def list_lakehouse_files(
    config: PbiConfig,
    workspace_id: str,
    lakehouse_id: str,
    subdir: str = "Files",
) -> List[str]:
    """List bare filenames inside a Lakehouse directory via OneLake ADLS Gen2 REST API."""
    token = get_access_token(config, ONELAKE_SCOPE)
    directory = f"{lakehouse_id}/{subdir.strip('/')}"
    url = (
        f"{ONELAKE_DFS_BASE}/{workspace_id}"
        f"?resource=filesystem&recursive=false&directory={quote(directory, safe='/')}"
    )
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}", "x-ms-version": "2021-06-08"},
        timeout=25,
    )
    if resp.status_code == 404:
        return []
    if not resp.ok:
        raise RuntimeError(f"OneLake list failed: {_extract_error(resp)}")

    names: List[str] = []
    prefix = f"{directory}/".casefold()
    for entry in resp.json().get("paths", []):
        if str(entry.get("isDirectory", "")).lower() == "true":
            continue
        raw_name = str(entry.get("name", "")).strip()
        if raw_name.casefold().startswith(prefix):
            names.append(raw_name[len(prefix) :])
        elif "/" in raw_name:
            names.append(raw_name.rsplit("/", 1)[-1])
        elif raw_name:
            names.append(raw_name)
    return names


def download_lakehouse_file(
    config: PbiConfig,
    workspace_id: str,
    lakehouse_id: str,
    filename: str,
    subdir: str = "Files",
) -> bytes:
    """Download raw file bytes from a Fabric Lakehouse directory via OneLake."""
    token = get_access_token(config, ONELAKE_SCOPE)
    clean_subdir = subdir.strip("/")
    url = f"{ONELAKE_DFS_BASE}/{workspace_id}/{lakehouse_id}/{clean_subdir}/{quote(filename)}"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {token}", "x-ms-version": "2021-06-08"},
        timeout=45,
    )
    if not resp.ok:
        raise RuntimeError(f"OneLake download failed: {_extract_error(resp)}")
    return resp.content


def upload_lakehouse_file(
    config: PbiConfig,
    workspace_id: str,
    lakehouse_id: str,
    filename: str,
    data: bytes,
    subdir: str = "Files",
) -> None:
    """Upload bytes to a Fabric Lakehouse file using ADLS Gen2 Create -> Append -> Flush."""
    token = get_access_token(config, ONELAKE_SCOPE)
    clean_subdir = subdir.strip("/")
    base_url = f"{ONELAKE_DFS_BASE}/{workspace_id}/{lakehouse_id}/{clean_subdir}/{quote(filename)}"
    auth_headers = {"Authorization": f"Bearer {token}", "x-ms-version": "2021-06-08"}

    create_resp = requests.put(
        f"{base_url}?resource=file",
        headers={**auth_headers, "Content-Length": "0"},
        timeout=30,
    )
    if not create_resp.ok:
        raise RuntimeError(f"OneLake file create failed: {_extract_error(create_resp)}")

    append_resp = requests.patch(
        f"{base_url}?action=append&position=0",
        headers={**auth_headers, "Content-Type": "application/octet-stream"},
        data=data,
        timeout=60,
    )
    if not append_resp.ok:
        raise RuntimeError(f"OneLake file append failed: {_extract_error(append_resp)}")

    flush_resp = requests.patch(
        f"{base_url}?action=flush&position={len(data)}",
        headers={**auth_headers, "Content-Length": "0"},
        timeout=30,
    )
    if not flush_resp.ok:
        raise RuntimeError(f"OneLake file flush failed: {_extract_error(flush_resp)}")
