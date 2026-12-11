"""Load Power BI (.pbix) files locally using pbixray without Power BI Desktop."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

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


def _safe_df(value: Optional[pd.DataFrame]) -> pd.DataFrame:
    if value is None or not isinstance(value, pd.DataFrame):
        return pd.DataFrame()
    return value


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


def load_pbix(file_path: str | Path, on_disk: bool = False) -> LoadedModel:
    """Open a closed .pbix file and extract all tables and model metadata."""
    path = Path(file_path)
    if not path.exists():
        raise FileNotFoundError(f"File not found: {path}")
    if path.suffix.lower() not in {".pbix", ".xlsx"}:
        raise ValueError("Please select a .pbix file.")

    model = PBIXRay(str(path), on_disk=on_disk)
    try:
        table_names = list(model.tables or [])
        tables: Dict[str, pd.DataFrame] = {}
        for name in table_names:
            try:
                tables[name] = model.get_table(name)
            except Exception as exc:
                # DirectQuery or empty calculated tables may not have stored rows.
                tables[name] = pd.DataFrame({"_load_warning": [str(exc)]})

        schema_df = _safe_df(model.schema)
        relationships_df = _safe_df(model.relationships)
        measures_df = _safe_df(model.dax_measures)
        calc_columns_df = _safe_df(model.dax_columns)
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
    )
