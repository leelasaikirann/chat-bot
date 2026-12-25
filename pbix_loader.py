"""Load Power BI (.pbix) files locally using pbixray without Power BI Desktop."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from pbixray import PBIXRay


@dataclass
class LoadedModel:
    """In-memory representation of an extracted PBIX semantic model."""

    file_name: str
    tables: Dict[str, pd.DataFrame]
    schema_df: pd.DataFrame
    relationships_df: pd.DataFrame
    measures_df: pd.DataFrame
    calc_columns_df: pd.DataFrame
    schema_prompt: str
    source_type: str = "pbix"
    workspace_id: str = ""
    workspace_name: str = ""
    dataset_id: str = ""
    pbi_config: Any = field(default=None, repr=False)
    table_names: List[str] = field(default_factory=list)
    tables_meta_df: pd.DataFrame = field(default_factory=pd.DataFrame)


AUTO_DATE_PREFIXES = ("LocalDateTable_", "DateTableTemplate_")


def is_auto_date_table(table_name: str) -> bool:
    """Return True for Power BI auto-generated hidden date template tables."""
    return str(table_name).startswith(AUTO_DATE_PREFIXES)


def _safe_df(value: Optional[pd.DataFrame]) -> pd.DataFrame:
    if value is None or not isinstance(value, pd.DataFrame):
        return pd.DataFrame()
    return value


def _filter_metadata_df(df: pd.DataFrame, visible_tables: set[str]) -> pd.DataFrame:
    if df.empty:
        return df
    filtered = df
    if "TableName" in filtered.columns:
        filtered = filtered[filtered["TableName"].astype(str).isin(visible_tables)]
    if "FromTableName" in filtered.columns and "ToTableName" in filtered.columns:
        filtered = filtered[
            filtered["FromTableName"].astype(str).isin(visible_tables)
            & filtered["ToTableName"].astype(str).isin(visible_tables)
        ]
    return filtered.reset_index(drop=True)


def build_schema_prompt(
    tables: Dict[str, pd.DataFrame],
    schema_df: pd.DataFrame,
    relationships_df: pd.DataFrame,
    measures_df: pd.DataFrame,
    calc_columns_df: pd.DataFrame,
) -> str:
    """Build a metadata-only schema summary (no row data values)."""
    lines: List[str] = ["### TABLES AND COLUMNS"]

    for table_name, df in tables.items():
        lines.append(f"\nTable `{table_name}` ({len(df)} rows):")
        if not schema_df.empty and "TableName" in schema_df.columns:
            t_cols = schema_df[schema_df["TableName"] == table_name]
            if not t_cols.empty:
                for _, row in t_cols.iterrows():
                    col_name = row.get("ColumnName", "")
                    dtype = row.get("PandasDataType", df[col_name].dtype if col_name in df.columns else "unknown")
                    lines.append(f"  - {col_name} ({dtype})")
                continue

        for col in df.columns:
            lines.append(f"  - {col} ({df[col].dtype})")

    if not relationships_df.empty:
        lines.append("\n### RELATIONSHIPS")
        for _, row in relationships_df.iterrows():
            from_t = row.get("FromTableName", "?")
            from_c = row.get("FromColumnName", "?")
            to_t = row.get("ToTableName", "?")
            to_c = row.get("ToColumnName", "?")
            card = row.get("Cardinality", "")
            active = row.get("IsActive", True)
            status = "" if active else " [inactive]"
            card_str = f" ({card})" if card else ""
            lines.append(f"  - {from_t}.{from_c} -> {to_t}.{to_c}{card_str}{status}")

    if not measures_df.empty:
        lines.append("\n### DAX MEASURES (for metric definitions; translate logic to Pandas)")
        for _, row in measures_df.iterrows():
            t_name = row.get("TableName", "")
            m_name = row.get("Name", "")
            expr = str(row.get("Expression", "")).strip().replace("\n", " ")
            lines.append(f"  - [{m_name}] (on {t_name}): {expr}")

    if not calc_columns_df.empty:
        lines.append("\n### CALCULATED COLUMNS")
        for _, row in calc_columns_df.iterrows():
            t_name = row.get("TableName", "")
            c_name = row.get("ColumnName", "")
            expr = str(row.get("Expression", "")).strip().replace("\n", " ")
            lines.append(f"  - {t_name}.{c_name}: {expr}")

    return "\n".join(lines)


def load_pbix(
    file_path: str | Path,
    on_disk: bool = False,
    include_hidden_date_tables: bool = False,
) -> LoadedModel:
    """Open a closed .pbix file and extract user tables and model metadata."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if path.suffix.lower() not in {".pbix", ".xlsx"}:
        raise ValueError("Please select a .pbix file.")

    model = PBIXRay(str(path), on_disk=on_disk)
    try:
        all_table_names = list(model.tables or [])
        if include_hidden_date_tables:
            table_names = all_table_names
        else:
            non_auto = [t for t in all_table_names if not is_auto_date_table(t)]
            table_names = non_auto if non_auto else all_table_names

        visible_set = set(table_names)
        tables: Dict[str, pd.DataFrame] = {}
        for name in table_names:
            try:
                tables[name] = model.get_table(name)
            except Exception as exc:
                # DirectQuery or empty calculated tables may not have stored rows.
                tables[name] = pd.DataFrame({"_load_warning": [str(exc)]})

        schema_df = _filter_metadata_df(_safe_df(model.schema), visible_set)
        relationships_df = _filter_metadata_df(_safe_df(model.relationships), visible_set)
        measures_df = _filter_metadata_df(_safe_df(model.dax_measures), visible_set)
        calc_columns_df = _filter_metadata_df(_safe_df(model.dax_columns), visible_set)
    finally:
        model.close()

    schema_prompt = build_schema_prompt(
        tables=tables,
        schema_df=schema_df,
        relationships_df=relationships_df,
        measures_df=measures_df,
        calc_columns_df=calc_columns_df,
    )

    return LoadedModel(
        file_name=path.name,
        tables=tables,
        schema_df=schema_df,
        relationships_df=relationships_df,
        measures_df=measures_df,
        calc_columns_df=calc_columns_df,
        schema_prompt=schema_prompt,
        source_type="pbix",
        table_names=list(tables.keys()),
    )


def load_pbi_service_model(
    config: Any,
    workspace_id: str,
    workspace_name: str,
    dataset_id: str,
    dataset_name: str,
) -> LoadedModel:
    """Connect to a live Power BI Service / Fabric semantic model without uploading a .pbix file."""
    from pbi_service import fetch_semantic_model_schema

    schema_df, rel_df, measures_df, calc_cols_df, table_names, prompt, tables_meta_df = fetch_semantic_model_schema(
        config=config,
        workspace_id=workspace_id,
        dataset_id=dataset_id,
    )
    # Placeholder empty DataFrames per table so UI summary counts work uniformly.
    tables = {name: pd.DataFrame() for name in table_names}
    return LoadedModel(
        file_name=dataset_name or dataset_id,
        tables=tables,
        schema_df=schema_df,
        relationships_df=rel_df,
        measures_df=measures_df,
        calc_columns_df=calc_cols_df,
        schema_prompt=prompt,
        source_type="pbi_service",
        workspace_id=workspace_id,
        workspace_name=workspace_name,
        dataset_id=dataset_id,
        pbi_config=config,
        table_names=table_names,
        tables_meta_df=tables_meta_df,
    )
