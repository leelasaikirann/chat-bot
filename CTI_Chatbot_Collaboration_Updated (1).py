from __future__ import annotations

import base64
import html
import io
import math
import re
import sqlite3
import sys
import uuid
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape

import pandas as pd
import plotly.express as px
import streamlit as st

# =====================================================================
# 1. RESOURCE RESOLUTION & SEMANTIC MODEL CONFIGURATION
# =====================================================================
APP_DIR = Path(__file__).resolve().parent
FALLBACK_PROJECT_DIR = Path(r"C:\Users\PavithraVasupalli\.gemini\antigravity\scratch\CTI_Clinical_Intelligence_App")
FALLBACK_BRAIN_CATALOG = Path(
    r"C:\Users\PavithraVasupalli\.gemini\antigravity\brain\06c0ed74-ebd3-4027-bb52-99ed8d59a81c\scratch\metadata_catalog"
)


def resolve_asset(*relative_parts: str) -> Path:
    """Resolve bundled assets across source runs, Downloads, and PyInstaller bundles."""
    candidates: List[Path] = []
    if hasattr(sys, "_MEIPASS"):
        candidates.append(Path(getattr(sys, "_MEIPASS")).joinpath(*relative_parts))
    candidates.append(APP_DIR.joinpath(*relative_parts))
    candidates.append(FALLBACK_PROJECT_DIR.joinpath(*relative_parts))
    if relative_parts and relative_parts[0] == "metadata_catalog":
        candidates.append(FALLBACK_BRAIN_CATALOG.joinpath(*relative_parts[1:]))
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


LOGO_PATH = resolve_asset("assets", "DiLytics_Logo_2026.webp")
DB_PATH = resolve_asset("metadata_catalog", "cti_metadata_catalog.db")
DOCS_DIR = resolve_asset("documents")
DESKTOP_PACKAGE_PATH = resolve_asset("assets", "CTI_Desktop_App_Windows_Build_Package.zip")

REPORT_NAME = "CTI_J_Command_Center_v7_Updated.pbix"
SEMANTIC_MODEL = "CTI_Clinical_Trial_Intelligence_Semantic_Model.bim"
DATASET_NAME = "CTI_Command_Center_Dataset"
APP_VERSION = "2.0.0"

ACTIVE_PROTOCOLS = ["CT-22-018", "CT-20-004", "CT-22-030", "CT-21-009", "CT-23-045"]

MODELS = [
    "CTI-Clinical-LLM-4o",
    "Claude-3.5-Sonnet-Clinical",
    "Gemini-1.5-Pro-Medical",
    "Llama-3-70b-Instruct",
]

CLINICAL_SERVICES = [
    "CTI.ALL_DOMAINS",
    "CTI.EXECUTIVE_PORTFOLIO_HEALTH",
    "CTI.PATIENT_RETENTION",
    "CTI.SAFETY_PHARMACOVIGILANCE",
    "CTI.VISIT_COMPLIANCE",
    "CTI.PATIENT_JOURNEY_BOTTLENECKS",
    "CTI.TREATMENT_RELATIONSHIP",
    "CTI.REGULATORY_DATA_QUALITY",
    "CTI.FINANCIALS_AND_AI_FORECAST",
]

PROTOCOL_SCOPE_OPTIONS = [
    "All Protocols (Portfolio-Wide: CT-22-018, CT-20-004, CT-22-030, CT-21-009, CT-23-045)",
    "Oncology Trials (CT-20-004, CT-22-030)",
    "Immunology Trials (CT-22-018)",
    "Cardiology Trials (CT-21-009)",
    "Phase I Healthy Volunteers (CT-23-045)",
]

ROLE_OPTIONS = [
    "Clinical Operations Manager",
    "Study Manager",
    "Clinical Research Associate (CRA)",
    "Medical Monitor / Safety Lead",
    "Executive Trial Sponsor",
]

# Master reconciled study-level operational dataset (matches CTI Command Center v7)
STUDY_MASTER_DF = pd.DataFrame([
    {
        "Study Number": "CT-22-018",
        "Therapeutic Area": "Immunology",
        "Phase": "Phase II",
        "Sites": 9,
        "Screened": 278,
        "Enrolled": 220,
        "Target Enrollment": 240,
        "Retained": 173,
        "Withdrawn": 47,
        "Retention Rate (%)": 78.6,
        "Withdrawal Rate (%)": 21.4,
        "Scheduled Visits": 960,
        "Completed Visits": 833,
        "Overdue Visits": 52,
        "Missed Visits": 75,
        "Visit Compliance (%)": 86.8,
        "Total AEs": 118,
        "Serious SAEs": 12,
        "SAE Rate (%)": 10.2,
        "Open EDC Queries": 18,
        "Overdue EDC Queries": 8,
        "Data Quality Score": 89.2,
        "Budget USD": 9800000,
        "Actual Spend USD": 7420000,
        "Forecast Spend USD": 10486000,
        "Cost Variance (%)": 7.0,
        "Health Score": 69.2,
        "Status": "Attention Required",
    },
    {
        "Study Number": "CT-20-004",
        "Therapeutic Area": "Oncology",
        "Phase": "Phase II",
        "Sites": 8,
        "Screened": 208,
        "Enrolled": 165,
        "Target Enrollment": 180,
        "Retained": 136,
        "Withdrawn": 29,
        "Retention Rate (%)": 82.4,
        "Withdrawal Rate (%)": 17.6,
        "Scheduled Visits": 740,
        "Completed Visits": 656,
        "Overdue Visits": 34,
        "Missed Visits": 50,
        "Visit Compliance (%)": 88.6,
        "Total AEs": 99,
        "Serious SAEs": 18,
        "SAE Rate (%)": 18.2,
        "Open EDC Queries": 11,
        "Overdue EDC Queries": 5,
        "Data Quality Score": 91.0,
        "Budget USD": 8400000,
        "Actual Spend USD": 5910000,
        "Forecast Spend USD": 8652000,
        "Cost Variance (%)": 3.0,
        "Health Score": 74.8,
        "Status": "Safety & Accrual Watch",
    },
    {
        "Study Number": "CT-22-030",
        "Therapeutic Area": "Oncology",
        "Phase": "Phase III",
        "Sites": 11,
        "Screened": 386,
        "Enrolled": 320,
        "Target Enrollment": 360,
        "Retained": 271,
        "Withdrawn": 49,
        "Retention Rate (%)": 84.7,
        "Withdrawal Rate (%)": 15.3,
        "Scheduled Visits": 1540,
        "Completed Visits": 1429,
        "Overdue Visits": 26,
        "Missed Visits": 85,
        "Visit Compliance (%)": 92.8,
        "Total AEs": 184,
        "Serious SAEs": 28,
        "SAE Rate (%)": 15.2,
        "Open EDC Queries": 9,
        "Overdue EDC Queries": 3,
        "Data Quality Score": 93.8,
        "Budget USD": 14200000,
        "Actual Spend USD": 9480000,
        "Forecast Spend USD": 14150000,
        "Cost Variance (%)": -0.4,
        "Health Score": 83.6,
        "Status": "On Track",
    },
    {
        "Study Number": "CT-21-009",
        "Therapeutic Area": "Cardiology",
        "Phase": "Phase III",
        "Sites": 7,
        "Screened": 256,
        "Enrolled": 215,
        "Target Enrollment": 250,
        "Retained": 183,
        "Withdrawn": 32,
        "Retention Rate (%)": 85.1,
        "Withdrawal Rate (%)": 14.9,
        "Scheduled Visits": 980,
        "Completed Visits": 927,
        "Overdue Visits": 14,
        "Missed Visits": 39,
        "Visit Compliance (%)": 94.6,
        "Total AEs": 81,
        "Serious SAEs": 6,
        "SAE Rate (%)": 7.4,
        "Open EDC Queries": 6,
        "Overdue EDC Queries": 2,
        "Data Quality Score": 94.9,
        "Budget USD": 8200000,
        "Actual Spend USD": 5120000,
        "Forecast Spend USD": 8140000,
        "Cost Variance (%)": -0.7,
        "Health Score": 85.1,
        "Status": "On Track",
    },
    {
        "Study Number": "CT-23-045",
        "Therapeutic Area": "Healthy Volunteers",
        "Phase": "Phase I",
        "Sites": 3,
        "Screened": 120,
        "Enrolled": 100,
        "Target Enrollment": 120,
        "Retained": 93,
        "Withdrawn": 7,
        "Retention Rate (%)": 93.0,
        "Withdrawal Rate (%)": 7.0,
        "Scheduled Visits": 360,
        "Completed Visits": 341,
        "Overdue Visits": 2,
        "Missed Visits": 17,
        "Visit Compliance (%)": 97.8,
        "Total AEs": 0,
        "Serious SAEs": 0,
        "SAE Rate (%)": 0.0,
        "Open EDC Queries": 2,
        "Overdue EDC Queries": 0,
        "Data Quality Score": 96.8,
        "Budget USD": 3000000,
        "Actual Spend USD": 1890000,
        "Forecast Spend USD": 3087000,
        "Cost Variance (%)": 2.9,
        "Health Score": 91.5,
        "Status": "Optimal",
    },
])

SITE_WATCHLIST_DF = pd.DataFrame([
    {"Site ID": "Site 102", "Site Name": "Memorial Oncology & Immunology Center", "Study Number": "CT-22-018", "Region": "North America", "Enrolled": 34, "Overdue Visits": 19, "Open Queries": 11, "Visit Compliance (%)": 78.4, "Site Risk Score": 78.4, "Risk Level": "High"},
    {"Site ID": "Site 114", "Site Name": "Pacific Clinical Research Institute", "Study Number": "CT-22-018", "Region": "North America", "Enrolled": 29, "Overdue Visits": 15, "Open Queries": 7, "Visit Compliance (%)": 79.2, "Site Risk Score": 74.1, "Risk Level": "High"},
    {"Site ID": "Site 207", "Site Name": "Metro Hematology & Oncology Associates", "Study Number": "CT-20-004", "Region": "Europe", "Enrolled": 26, "Overdue Visits": 14, "Open Queries": 6, "Visit Compliance (%)": 83.1, "Site Risk Score": 72.6, "Risk Level": "High"},
    {"Site ID": "Site 219", "Site Name": "Lakeside Comprehensive Cancer Center", "Study Number": "CT-20-004", "Region": "North America", "Enrolled": 22, "Overdue Visits": 9, "Open Queries": 5, "Visit Compliance (%)": 86.5, "Site Risk Score": 66.2, "Risk Level": "Medium"},
    {"Site ID": "Site 305", "Site Name": "Northstar Cardiovascular Center", "Study Number": "CT-21-009", "Region": "North America", "Enrolled": 38, "Overdue Visits": 3, "Open Queries": 2, "Visit Compliance (%)": 96.4, "Site Risk Score": 42.0, "Risk Level": "Low"},
    {"Site ID": "Site 412", "Site Name": "Central European Oncology Network", "Study Number": "CT-22-030", "Region": "Europe", "Enrolled": 44, "Overdue Visits": 8, "Open Queries": 4, "Visit Compliance (%)": 91.8, "Site Risk Score": 54.5, "Risk Level": "Medium"},
])

# =====================================================================
# 2. PAGE CONFIG & EXACT-PX COMPACT STYLING (ZERO SCROLLING / ZERO OVERLAP)
# =====================================================================
st.set_page_config(
    page_title="CTI – Clinical Trial Intelligence AI Assistant",
    page_icon="🏥",
    layout="wide",
    initial_sidebar_state="auto",
)

st.markdown("""
<style>
#MainMenu, header, footer { visibility: hidden !important; height: 0 !important; }
:root {
    --dily-red: #D71920;
    --dily-green: #63A70A;
    --dily-navy: #17324D;
    --dily-teal: #20A7A7;
    --dily-blue: #29B5E8;
    --dily-pale: #F1F8F5;
    --dily-card: #FFFFFF;
    --dily-border: #D7E6DF;
}
html, body, [class*="css"] { font-size: 11px !important; }
.stApp { padding-top: 0 !important; background: #FAFCFB; }
.block-container { padding: 0.35rem 0.8rem 0.45rem !important; max-width: 100% !important; }
[data-testid="stVerticalBlock"] { gap: 0.28rem !important; }
[data-testid="stHorizontalBlock"] { gap: 0.45rem !important; }

/* Sidebar — Exact original 11px / 14px scale, no overlap, readable sample questions */
[data-testid="stSidebar"] {
    min-width: 215px !important;
    max-width: 215px !important;
    background: linear-gradient(180deg, #F3F8F5 0%, #EDF4F8 58%, #F8FAFC 100%) !important;
    border-right: 1px solid #D7E6DF;
}
[data-testid="stSidebar"] > div:first-child { padding: 0.45rem 0.55rem 0.6rem !important; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] p,
[data-testid="stSidebar"] span { font-size: 11px !important; line-height: 1.3 !important; }
.cti-role-scope {
    font-size: 14px !important;
    line-height: 1.45 !important;
    color: #17324D;
    margin-bottom: 6px !important;
    display: block;
}
.cti-role-scope strong { font-size: 14px !important; }
.cti-sb-meta {
    font-size: 11px !important;
    line-height: 1.3 !important;
    color: #64748B;
    margin: 2px 0 6px 0 !important;
    display: block;
}
[data-testid="stSidebar"] [data-testid="stVerticalBlock"] { gap: 0.25rem !important; }
[data-testid="stSidebar"] [data-testid="stButton"] > button {
    font-size: 11px !important;
    min-height: 1.75rem !important;
    height: auto !important;
    padding: 0.26rem 0.45rem !important;
    margin: 0 !important;
    border: 1px solid #C9DED4 !important;
    border-radius: 5px !important;
    width: 100% !important;
    background: rgba(255,255,255,0.92) !important;
    color: #17324D !important;
    white-space: normal !important;
    word-break: break-word !important;
    text-align: left !important;
    justify-content: flex-start !important;
    line-height: 1.28 !important;
}
[data-testid="stSidebar"] [data-testid="stButton"] > button p {
    font-size: 11px !important;
    line-height: 1.28 !important;
    white-space: normal !important;
    text-align: left !important;
    margin: 0 !important;
}
[data-testid="stSidebar"] [data-testid="stButton"] > button:hover {
    border-color: #63A70A !important;
    background: #E8F5E9 !important;
}
[data-testid="stSidebar"] [data-testid="stRadio"] [role="radiogroup"] { gap: 0.12rem !important; }
[data-testid="stSelectbox"], [data-testid="stRadio"], [data-testid="stToggle"] { margin-bottom: 0.1rem !important; }
[data-testid="stExpander"] { margin: 0.18rem 0 !important; }
[data-testid="stExpander"] details { padding: 0.15rem 0.3rem !important; }
[data-testid="stExpander"] summary { font-size: 11px !important; }

/* Unified Single-Box Header Banner (Semantic Model + Icons + DiLytics Logo) */
[data-testid="stVerticalBlockBorderWrapper"]:has(.cti-header-marker) {
    background: linear-gradient(90deg, #FFFFFF 0%, #F4FAF7 55%, #FFFFFF 100%) !important;
    border: 1px solid #D7E6DF !important;
    border-radius: 8px !important;
    box-shadow: 0 2px 6px rgba(23,50,77,0.05) !important;
    padding: 6px 12px !important;
    margin-bottom: 4px !important;
}
.cti-header-info h1 {
    font-size: 16px !important;
    line-height: 1.15 !important;
    margin: 0 0 3px 0 !important;
    color: #29B5E8;
    font-weight: 700;
}
.cti-header-info p {
    font-size: 11px !important;
    line-height: 1.3 !important;
    margin: 0 !important;
    color: #475569;
}
.ct-badge, .cti-chip {
    display: inline-block;
    padding: 1px 6px;
    border-radius: 5px;
    font-size: 10px !important;
    margin: 1px 2px;
    white-space: nowrap;
}
.ct-badge { background: #EAF7FC; border: 1px solid #B8E2EF; color: #176B85; }
.cti-chip { background: #E8F5E9; color: #285943; border: 1px solid #D1E8D5; }

/* Compact Icon-Only Header Buttons & Logo */
div[data-testid="stPopover"] > button {
    font-size: 13px !important;
    min-height: 2rem !important;
    height: 2rem !important;
    padding: 0.1rem 0.3rem !important;
    white-space: nowrap !important;
    border-radius: 6px !important;
    border: 1px solid #C9DED4 !important;
    background: #FFFFFF !important;
    color: #17324D !important;
}
div[data-testid="stPopover"] > button:hover {
    border-color: #20A7A7 !important;
    background: #F1F8F5 !important;
}
.top-logo-wrap {
    display: flex;
    align-items: center;
    justify-content: flex-end;
}
.top-logo-wrap img {
    height: 28px;
    width: auto;
    object-fit: contain;
    display: block;
}

/* CTI Workspace Bar directly below Semantic Model Header */
.cti-workspace-strip {
    padding: 7px 12px;
    border-radius: 7px;
    color: #FFFFFF;
    background: linear-gradient(135deg, #17324D 0%, #176B70 100%);
    border-left: 4px solid #D71920;
    box-shadow: 0 2px 6px rgba(23,50,77,0.10);
    margin: 2px 0 4px 0;
}
.cti-workspace-strip .ws-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    font-size: 11px !important;
}
.cti-workspace-strip .ws-title { font-size: 12px !important; font-weight: 700; color: #FFFFFF; }
.cti-workspace-strip .ws-items { color: #E8F5E9; font-size: 11px !important; }
.cti-workspace-strip .ws-dot { color: #B7E4C7; font-weight: 700; }
.cti-workspace-strip .ws-sub { color: #D9E8F0; font-size: 11px !important; margin-top: 2px; }

/* Compact KPI Strip & Quick Prompt Buttons — Fits in One Screen Without Scrolling */
.cti-kpi-strip {
    background: #FFFFFF;
    border: 1px solid #D7E6DF;
    border-top: 3px solid #20A7A7;
    border-radius: 7px;
    padding: 7px 10px;
}
.cti-kpi-strip .k-lbl { font-size: 10px !important; font-weight: 700; color: #64748B; text-transform: uppercase; }
.cti-kpi-strip .k-val { font-size: 16px !important; font-weight: 700; color: #17324D; line-height: 1.2; margin: 1px 0; }
.cti-kpi-strip .k-sub { font-size: 10px !important; color: #475569; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }

/* Main-Area Quick Buttons */
.stMainBlockContainer [data-testid="stButton"] > button {
    font-size: 11px !important;
    min-height: 1.9rem !important;
    padding: 0.2rem 0.45rem !important;
    border-radius: 6px !important;
    border: 1px solid #D7E6DF !important;
    background: #FFFFFF !important;
    color: #17324D !important;
    white-space: nowrap !important;
    overflow: hidden !important;
    text-overflow: ellipsis !important;
}
.stMainBlockContainer [data-testid="stButton"] > button:hover {
    border-color: #29B5E8 !important;
    background: #F0F9FF !important;
}

/* Chat Messages — Exact Original Pixel Sizes (16px text, 15px table, 12px h1/h2/h3) */
[data-testid="stChatMessage"] {
    padding: 0.35rem 0.55rem !important;
    margin: 0.18rem 0 !important;
    border-radius: 7px !important;
    background: transparent !important;
}
[data-testid="stChatMessageContent"] {
    font-size: 16px !important;
    line-height: 1.42 !important;
    padding: 0 !important;
    max-width: 100% !important;
    overflow-wrap: break-word !important;
}
[data-testid="stChatMessageContent"] p {
    font-size: 16px !important;
    margin: 0.25rem 0 0.42rem !important;
}
[data-testid="stChatMessageContent"] h1,
[data-testid="stChatMessageContent"] h2,
[data-testid="stChatMessageContent"] h3 {
    font-size: 12px !important;
    line-height: 1.2 !important;
    margin: 0.38rem 0 0.22rem !important;
    color: #17324D !important;
    font-weight: 700 !important;
}
[data-testid="stChatMessageContent"] ul,
[data-testid="stChatMessageContent"] ol { margin: 0.12rem 0 0.2rem 1rem !important; padding-left: 0.7rem !important; }
[data-testid="stChatMessageContent"] li { font-size: 16px !important; margin: 0.04rem 0 !important; }
[data-testid="stChatMessageContent"] table {
    width: 100% !important;
    max-width: 100% !important;
    border-collapse: collapse !important;
    font-size: 15px !important;
    margin: 0.3rem 0 0.6rem !important;
}
[data-testid="stChatMessageContent"] th,
[data-testid="stChatMessageContent"] td {
    padding: 0.32rem 0.5rem !important;
    white-space: normal !important;
    overflow-wrap: break-word !important;
    vertical-align: top !important;
}
[data-testid="stChatMessageContent"] blockquote {
    margin: 0.3rem 0 0.5rem !important;
    padding: 0.4rem 0.65rem !important;
    border-left: 3px solid #20A7A7 !important;
    background: #F1F8F5 !important;
    border-radius: 0 6px 6px 0 !important;
}
[data-testid="stChatInput"] { padding-top: 0.15rem !important; }
[data-testid="stDataFrame"] { max-height: 235px !important; }
[data-testid="stPlotlyChart"] { max-height: 265px !important; margin-top: 0.15rem !important; }

@media (max-width: 760px) {
    [data-testid="stSidebar"] { min-width: 180px !important; max-width: 180px !important; }
    .fixed-header p { display: none; }
}
</style>
""", unsafe_allow_html=True)

# =====================================================================
# 3. SESSION STATE INITIALIZATION
# =====================================================================
DEFAULTS: Dict[str, Any] = {
    "authenticated": False,
    "user_role": ROLE_OPTIONS[0],
    "protocol_access": PROTOCOL_SCOPE_OPTIONS[0],
    "chat_history": [],
    "messages": [],
    "debug_mode": False,
    "last_suggestions": [],
    "current_query": None,
    "current_results": None,
    "current_sql": None,
    "selected_service": CLINICAL_SERVICES[0],
    "model_name": MODELS[0],
    "num_retrieved_chunks": 5,
    "num_chat_messages": 10,
    "use_chat_history": True,
    "show_greeting": True,
    "data_source": "Database",
    "show_email_panel": False,
    "show_share_panel": False,
    "show_info_panel": False,
    "query": None,
    "previous_query": None,
    "previous_sql": None,
    "previous_results": None,
    "conv_topic": None,
    "conv_protocol": None,
}
for k, v in DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v


# =====================================================================
# 4. METADATA DATABASE & DOCUMENT CORPUS LOADERS
# =====================================================================
@st.cache_resource
def get_catalog_db():
    if DB_PATH.exists():
        return sqlite3.connect(DB_PATH, check_same_thread=False)
    return None


@st.cache_data(show_spinner=False)
def load_catalog_frames() -> Dict[str, pd.DataFrame]:
    frames: Dict[str, pd.DataFrame] = {}
    if not DB_PATH.exists():
        return frames
    conn = sqlite3.connect(DB_PATH)
    try:
        for tbl in ["kpi_glossary", "page", "visual_field_map", "table_meta", "column_meta", "measure_meta"]:
            frames[tbl] = pd.read_sql_query(f"SELECT * FROM {tbl}", conn)
    finally:
        conn.close()
    return frames


@st.cache_data(show_spinner=False)
def load_document_chunks() -> List[Dict[str, str]]:
    """Load generated clinical/metadata documents and KPI cards as searchable chunks."""
    chunks: List[Dict[str, str]] = []
    sources: List[Tuple[str, Path]] = []
    if DOCS_DIR.exists():
        for p in sorted(DOCS_DIR.glob("*.md")):
            sources.append(("Knowledge Document", p))
    kpi_cards_dir = DB_PATH.parent / "kpi_cards"
    if kpi_cards_dir.exists():
        for p in sorted(kpi_cards_dir.glob("*.md")):
            sources.append(("KPI Card", p))

    for category, path in sources:
        text = path.read_text(encoding="utf-8", errors="replace")
        sections = re.split(r"\n(?=#{1,3}\s)", text)
        doc_title = path.stem.replace("_", " ")
        for idx, sec in enumerate(sections):
            clean = sec.strip()
            if len(clean) < 35:
                continue
            first_line = clean.splitlines()[0].lstrip("# ").strip()
            chunks.append({
                "id": f"{path.name}#{idx}",
                "source": path.name,
                "category": category,
                "doc_title": doc_title,
                "section": first_line,
                "text": clean,
            })
    return chunks


def search_document_chunks(query: str, chunks: List[Dict[str, str]], top_k: int = 5) -> List[Dict[str, Any]]:
    """BM25/TF-IDF-inspired lightweight scorer over clinical & metadata documents."""
    if not chunks or not query.strip():
        return []
    tokens = [t for t in re.findall(r"[a-z0-9\-]+", query.lower()) if len(t) > 1]
    if not tokens:
        return []

    stop = {"the", "is", "are", "what", "which", "where", "how", "can", "you", "me", "for", "and", "of", "to", "in", "on", "a", "an", "with", "show", "give", "tell", "about"}
    q_terms = [t for t in tokens if t not in stop] or tokens

    df_counts: Counter = Counter()
    for ch in chunks:
        words = set(re.findall(r"[a-z0-9\-]+", (ch["section"] + " " + ch["text"]).lower()))
        for qt in set(q_terms):
            if qt in words:
                df_counts[qt] += 1

    n_docs = len(chunks)
    scored: List[Tuple[float, Dict[str, str]]] = []
    for ch in chunks:
        hay_sec = ch["section"].lower()
        hay_src = ch["doc_title"].lower()
        hay_txt = ch["text"].lower()
        score = 0.0
        for qt in q_terms:
            idf = math.log((n_docs + 1) / (df_counts[qt] + 0.5)) + 1.0
            tf_txt = hay_txt.count(qt)
            tf_sec = hay_sec.count(qt)
            tf_src = hay_src.count(qt)
            if tf_txt or tf_sec or tf_src:
                score += idf * (min(tf_txt, 6) * 1.0 + tf_sec * 3.0 + tf_src * 2.0)
        phrase = " ".join(q_terms)
        if len(q_terms) >= 2 and phrase in hay_txt:
            score += 6.0
        if ch["category"] == "Knowledge Document":
            score *= 1.15
        if score > 0:
            scored.append((score, ch))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [{"score": round(s, 2), **c} for s, c in scored[:max(1, min(top_k, 12))]]


# =====================================================================
# 5. EXPORT HELPERS (TXT, CSV, PDF via ReportLab/PyMuPDF, DOCX via python-docx/OOXML, HTML)
# =====================================================================
def get_conversation_export_text() -> str:
    lines = [
        "CTI – Clinical Trial Intelligence Conversation",
        f"Generated: {datetime.now().astimezone().strftime('%d %b %Y %I:%M %p')}",
        f"Role: {st.session_state.get('user_role', 'Not specified')}",
        f"Scope: {st.session_state.get('protocol_access', 'Not specified')}",
        "=" * 72,
        "",
    ]
    if not st.session_state.chat_history:
        lines.append("No conversation messages recorded yet.")
    for index, message in enumerate(st.session_state.chat_history, 1):
        role = str(message.get("role", "message")).upper()
        lines.extend([f"{index}. {role}", str(message.get("content", "")), ""])
        if message.get("sql"):
            lines.extend(["DATA QUERY", str(message["sql"]), ""])
        result = message.get("results")
        if isinstance(result, pd.DataFrame) and not result.empty:
            lines.extend(["RESULTS", result.to_string(index=False), ""])
        lines.append("-" * 72)
    return "\n".join(lines)


def build_conversation_pdf() -> bytes:
    """Create a multi-page PDF using reportlab if present, else PyMuPDF (fitz)."""
    try:
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, Preformatted, SimpleDocTemplate, Spacer

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=16 * mm, leftMargin=16 * mm, topMargin=15 * mm, bottomMargin=15 * mm)
        styles = getSampleStyleSheet()
        story = [Paragraph("CTI Conversation Export", styles["Title"]), Spacer(1, 8)]
        for message in st.session_state.chat_history:
            role = str(message.get("role", "message")).title()
            story.append(Paragraph(f"<b>{xml_escape(role)}</b>", styles["Heading2"]))
            story.append(Preformatted(str(message.get("content", "")), styles["BodyText"]))
            if message.get("sql"):
                story.append(Paragraph("<b>Data Query</b>", styles["Heading3"]))
                story.append(Preformatted(str(message["sql"]), styles["Code"]))
            result = message.get("results")
            if isinstance(result, pd.DataFrame) and not result.empty:
                story.append(Paragraph("<b>Results</b>", styles["Heading3"]))
                story.append(Preformatted(result.to_string(index=False), styles["Code"]))
            story.append(Spacer(1, 10))
        doc.build(story)
        return buffer.getvalue()
    except ImportError:
        import fitz

        html_parts = [
            "<html><head><style>",
            "body { font-family: sans-serif; font-size: 10pt; color: #17324D; line-height: 1.45; }",
            "h1 { color: #17324D; font-size: 15pt; border-bottom: 2px solid #29B5E8; padding-bottom: 4px; }",
            "h2 { color: #176B85; font-size: 12pt; margin-top: 12px; }",
            "pre { background: #f5f8fa; padding: 8px; border-radius: 4px; font-size: 8.5pt; white-space: pre-wrap; }",
            "table { border-collapse: collapse; width: 100%; font-size: 8.5pt; margin: 6px 0; }",
            "th, td { border: 1px solid #cbd5e1; padding: 4px 6px; text-align: left; }",
            "th { background: #e2e8f0; }",
            "</style></head><body>",
            "<h1>DiLytics CTI Conversation Export</h1>",
            f"<p><b>Generated:</b> {html.escape(datetime.now().astimezone().strftime('%d %b %Y %I:%M %p'))}<br>"
            f"<b>Role:</b> {html.escape(st.session_state.user_role)}<br>"
            f"<b>Scope:</b> {html.escape(st.session_state.protocol_access)}</p>",
        ]
        if not st.session_state.chat_history:
            html_parts.append("<p>No conversation messages recorded yet.</p>")
        for message in st.session_state.chat_history:
            role = str(message.get("role", "message")).title()
            html_parts.append(f"<h2>{html.escape(role)}</h2>")
            html_parts.append(f"<pre>{html.escape(str(message.get('content', '')))}</pre>")
            if message.get("sql"):
                html_parts.append(f"<p><b>Data Query:</b></p><pre>{html.escape(str(message['sql']))}</pre>")
            result = message.get("results")
            if isinstance(result, pd.DataFrame) and not result.empty:
                html_parts.append(result.to_html(index=False))
        html_parts.append("</body></html>")

        story = fitz.Story(html="\n".join(html_parts))
        mediabox = fitz.paper_rect("a4")
        where = mediabox + (36, 36, -36, -36)
        buf = io.BytesIO()
        writer = fitz.DocumentWriter(buf)
        more = True
        while more:
            dev = writer.begin_page(mediabox)
            more, _ = story.place(where)
            story.draw(dev, None)
            writer.end_page()
        writer.close()
        return buf.getvalue()


def build_conversation_docx() -> bytes:
    """Create a Word DOCX export using python-docx if present, else pure-Python OOXML."""
    try:
        from docx import Document

        doc = Document()
        doc.add_heading("CTI Conversation Export", 0)
        doc.add_paragraph(f"Generated: {datetime.now().astimezone().strftime('%d %b %Y %I:%M %p')}")
        doc.add_paragraph(f"Role: {st.session_state.get('user_role', 'Not specified')}")
        doc.add_paragraph(f"Scope: {st.session_state.get('protocol_access', 'Not specified')}")
        for message in st.session_state.chat_history:
            doc.add_heading(str(message.get("role", "Message")).title(), level=2)
            doc.add_paragraph(str(message.get("content", "")))
            if message.get("sql"):
                doc.add_heading("Data Query", level=3)
                doc.add_paragraph(str(message["sql"]))
            result = message.get("results")
            if isinstance(result, pd.DataFrame) and not result.empty:
                doc.add_heading("Results", level=3)
                table = doc.add_table(rows=1, cols=len(result.columns))
                table.style = "Light Shading Accent 1"
                for cell, column in zip(table.rows[0].cells, result.columns):
                    cell.text = str(column)
                for _, row in result.iterrows():
                    cells = table.add_row().cells
                    for cell, value in zip(cells, row.tolist()):
                        cell.text = str(value)
        buffer = io.BytesIO()
        doc.save(buffer)
        return buffer.getvalue()
    except ImportError:
        paragraphs: List[str] = []

        def add_p(text: str, bold: bool = False, size: int = 22) -> None:
            rpr = f"<w:rPr>{'<w:b/>' if bold else ''}<w:sz w:val=\"{size}\"/></w:rPr>"
            for line in str(text).splitlines() or [""]:
                paragraphs.append(
                    f"<w:p><w:r>{rpr}<w:t xml:space=\"preserve\">{xml_escape(line)}</w:t></w:r></w:p>"
                )

        add_p("CTI Conversation Export", bold=True, size=32)
        add_p(f"Generated: {datetime.now().astimezone().strftime('%d %b %Y %I:%M %p')}", size=20)
        add_p(f"Role: {st.session_state.get('user_role', 'Not specified')} | Scope: {st.session_state.get('protocol_access', 'Not specified')}", size=20)
        add_p("-" * 60, size=18)
        if not st.session_state.chat_history:
            add_p("No conversation messages recorded yet.", size=22)
        for idx, message in enumerate(st.session_state.chat_history, 1):
            add_p(f"{idx}. {str(message.get('role', 'message')).upper()}", bold=True, size=26)
            add_p(str(message.get("content", "")), size=21)
            if message.get("sql"):
                add_p("Data Query:", bold=True, size=22)
                add_p(str(message["sql"]), size=19)
            result = message.get("results")
            if isinstance(result, pd.DataFrame) and not result.empty:
                add_p("Results:", bold=True, size=22)
                add_p(result.to_string(index=False), size=18)

        document_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            f'<w:body>{"".join(paragraphs)}<w:sectPr/></w:body></w:document>'
        )
        content_types = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
            '</Types>'
        )
        rels_xml = (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="word/document.xml"/>'
            '</Relationships>'
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("[Content_Types].xml", content_types)
            zf.writestr("_rels/.rels", rels_xml)
            zf.writestr("word/document.xml", document_xml)
        return buf.getvalue()


def build_share_html() -> str:
    transcript = get_conversation_export_text()
    safe_transcript = html.escape(transcript)
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>CTI Conversation</title>
<style>body{{font-family:Arial,sans-serif;max-width:1000px;margin:32px auto;padding:0 20px;color:#17324D}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f8fa;padding:20px;border-radius:8px;line-height:1.5}}
</style></head><body><h1>CTI Team Conversation</h1><pre>{safe_transcript}</pre></body></html>"""


# =====================================================================
# 6. UTILITY, PROTOCOL SCOPE & VISUALIZATION HELPERS
# =====================================================================
def escape_streamlit_dollars(text: str) -> str:
    """Prevent Streamlit KaTeX from treating currency $ amounts as inline LaTeX math."""
    return re.sub(r"(?<!\\)\$(?=\d)", r"\\$", text)


def submit_clinical_issue(study_id: str, site_name: str, issue_description: str, issue_type: str) -> Tuple[bool, str]:
    alert_id = str(uuid.uuid4())[:8].upper()
    return True, f"🛡️ CTI Alert logged! ID: `CTI-{alert_id}` for Study `{study_id}` ({site_name}) — `{issue_type}`."


def start_new_conversation() -> None:
    st.session_state.chat_history = []
    st.session_state.messages = []
    st.session_state.current_query = None
    st.session_state.current_results = None
    st.session_state.current_sql = None
    st.session_state.last_suggestions = []
    st.session_state.show_greeting = True
    st.session_state.query = None
    st.session_state.previous_query = None
    st.session_state.previous_sql = None
    st.session_state.previous_results = None
    st.session_state.conv_topic = None
    st.session_state.conv_protocol = None
    st.rerun()


def get_scoped_studies(query_text: str = "") -> Tuple[pd.DataFrame, str]:
    mentioned = re.findall(r"CT-\d{2}-\d{3}", query_text.upper())
    if mentioned:
        df = STUDY_MASTER_DF[STUDY_MASTER_DF["Study Number"].isin(mentioned)].copy()
        if not df.empty:
            return df, ", ".join(mentioned)

    scope = st.session_state.get("protocol_access", PROTOCOL_SCOPE_OPTIONS[0])
    scope_protocols = re.findall(r"CT-\d{2}-\d{3}", scope)
    if "All Protocols" not in scope and scope_protocols:
        df = STUDY_MASTER_DF[STUDY_MASTER_DF["Study Number"].isin(scope_protocols)].copy()
        if not df.empty:
            return df, ", ".join(scope_protocols)
    return STUDY_MASTER_DF.copy(), "5 Active Protocols"


def format_cti_response(
    direct_answer: str,
    key_metrics: List[Dict[str, str]],
    breakdown: str,
    business_insight: str,
    recommended_attention: str,
    dashboard_path: Optional[Dict[str, str]] = None,
) -> str:
    res = f"### 1. CTI Clinical Summary\n{direct_answer}\n\n"
    if key_metrics:
        res += "### 2. CTI Performance Indicators\n"
        res += "| CTI Metric | Current Result | Target / Benchmark |\n| :--- | :--- | :--- |\n"
        for m in key_metrics:
            res += f"| **{m['label']}** | `{m['value']}` | {m.get('sub', '')} |\n"
        res += "\n"
    res += f"### 3. CTI Study & Cohort Breakdown\n{breakdown}\n\n"
    res += f"### 4. CTI Operational Insight\n> 💡 {business_insight}\n\n"
    res += f"### 5. CTI Recommended Clinical Actions\n> ⚠️ **Recommended action for the study team:** {recommended_attention}\n\n"
    if dashboard_path:
        res += "---\n\n**📍 CTI Dashboard Reference**\n\n"
        res += f"- **Report page:** `{dashboard_path.get('page', 'Executive Command Center')}`\n"
        res += f"- **Visual:** *{dashboard_path.get('visual', 'Summary Visual')}*"
        if dashboard_path.get("drillthrough"):
            res += f"\n- **Available drill-through:** `{dashboard_path.get('drillthrough')}`"
    return escape_streamlit_dollars(res)


def display_chart_tab(df: pd.DataFrame, prefix: str = "chart", query: str = "") -> None:
    try:
        if df is None or df.empty or len(df.columns) < 2:
            st.warning("No multidimensional clinical data available for visualization.")
            return
        query_lower = query.lower()
        if re.search(r"\b(severity|status|reason|discontinuation|distribution|share)\b", query_lower):
            default_chart = "Pie Chart"
        elif re.search(r"\b(timeline|trend|milestone|month|week|journey|forecast)\b", query_lower):
            default_chart = "Line Chart"
        else:
            default_chart = "Bar Chart"

        all_cols = list(df.columns)
        numeric_cols = [c for c in all_cols if pd.api.types.is_numeric_dtype(df[c])]
        non_num_cols = [c for c in all_cols if c not in numeric_cols]
        default_x = non_num_cols[0] if non_num_cols else all_cols[0]
        y_candidates = [c for c in numeric_cols if c != default_x] or [c for c in all_cols if c != default_x]

        c1, c2, c3 = st.columns(3)
        x_col = c1.selectbox("X axis (Dimension)", all_cols, index=all_cols.index(default_x), key=f"{prefix}_x")
        rem_cols = [c for c in all_cols if c != x_col] or all_cols
        def_y = next((c for c in y_candidates if c in rem_cols), rem_cols[0])
        y_col = c2.selectbox("Y axis (Metric)", rem_cols, index=rem_cols.index(def_y), key=f"{prefix}_y")
        chart_options = ["Bar Chart", "Line Chart", "Pie Chart", "Scatter Chart"]
        chart_type = c3.selectbox("Chart Type", chart_options, index=chart_options.index(default_chart), key=f"{prefix}_type")

        if chart_type == "Bar Chart":
            fig = px.bar(df, x=x_col, y=y_col, title=f"{y_col} by {x_col}", color=x_col, color_discrete_sequence=px.colors.qualitative.Prism)
        elif chart_type == "Line Chart":
            fig = px.line(df, x=x_col, y=y_col, title=f"{y_col} across {x_col}", markers=True, color_discrete_sequence=["#29B5E8"])
        elif chart_type == "Pie Chart":
            fig = px.pie(df, names=x_col, values=y_col, title=f"Distribution of {y_col} by {x_col}", hole=0.35, color_discrete_sequence=px.colors.qualitative.Safe)
        else:
            fig = px.scatter(df, x=x_col, y=y_col, title=f"Correlation: {x_col} vs {y_col}", color_discrete_sequence=["#28A745"])

        fig.update_layout(template="plotly_white", margin=dict(t=30, b=24, l=20, r=20), height=230)
        st.plotly_chart(fig, key=f"{prefix}_{chart_type}", use_container_width=True)
    except Exception as e:
        st.error(f"❌ Error generating chart: {str(e)}")


def display_results_side_by_side(df: pd.DataFrame, prefix: str, query: str = "") -> None:
    if df is None or df.empty:
        return
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.markdown(f"---\n\n**CTI Query Results · {len(df)} records**")
        st.dataframe(df, use_container_width=True, height=230, hide_index=True)
    with right:
        st.markdown("**CTI Visual Analysis**")
        display_chart_tab(df, prefix=prefix, query=query)


# =====================================================================
# 7. MULTI-LAYER CLINICAL & METADATA REASONING ENGINE
# =====================================================================
def find_matching_kpi(q_low: str, catalog: Dict[str, pd.DataFrame]) -> Optional[pd.Series]:
    kpi_df = catalog.get("kpi_glossary")
    if kpi_df is None or kpi_df.empty:
        return None
    best_row = None
    best_score = 0
    q_words = set(re.findall(r"[a-z0-9]+", q_low)) - {"what", "is", "the", "how", "where", "define", "mean", "meaning", "formula", "for", "of", "calculated", "calculate", "who", "owns"}
    for _, row in kpi_df.iterrows():
        score = 0
        k_name = str(row["kpi_name"]).lower()
        syns = [s.strip().lower() for s in str(row.get("synonyms", "")).split(",") if s.strip()]
        if k_name in q_low or k_name.replace("%", "").strip() in q_low:
            score += 10
        for syn in syns:
            if syn in q_low:
                score += 8
        name_words = set(re.findall(r"[a-z0-9]+", k_name))
        score += len(q_words & name_words) * 2
        if score > best_score:
            best_score = score
            best_row = row
    return best_row if best_score >= 3 else None


def resolve_followup_query(raw_query: str) -> str:
    q_low = raw_query.lower().strip()
    topic = st.session_state.get("conv_topic")
    last_proto = st.session_state.get("conv_protocol")
    followup_triggers = [
        "by study", "by phase", "by severity", "by treatment", "by site", "breakdown",
        "tell me more", "explain more", "more details", "what about", "how is it calculated",
        "where in power bi", "where can i find", "which page", "what action", "why",
    ]
    if len(q_low.split()) <= 6 and any(t in q_low for t in followup_triggers):
        prefix = topic or ""
        if last_proto and last_proto not in raw_query.upper():
            prefix = f"{prefix} {last_proto}".strip()
        if prefix:
            return f"{prefix} {raw_query}".strip()
    return raw_query


def answer_from_documents(query: str, chunks: List[Dict[str, str]], top_k: int) -> Dict[str, Any]:
    hits = search_document_chunks(query, chunks, top_k=top_k)
    if not hits:
        return {
            "content": (
                f"I searched **{len(chunks)} indexed CTI metadata and clinical document chunks** "
                f"for **'{query}'**, but found no direct match.\n\n"
                "Try asking about a protocol (`CT-22-018`), a KPI (`Portfolio Health Score`, `SAE Rate %`), "
                "Power BI page navigation, or switch to **Database** mode."
            ),
            "sql": None,
            "results": None,
            "doc_hits": [],
            "followups": [
                "Summarize the Portfolio Executive Performance Brief",
                "Which Power BI page shows Overdue EDC Queries?",
                "Compare safety across treatment arms",
            ],
        }

    top = hits[0]
    sources_used = list(dict.fromkeys(h["source"] for h in hits))
    excerpt_lines = [ln.strip() for ln in top["text"].splitlines() if ln.strip() and not ln.startswith("#") and not ln.startswith("|---")]
    summary_snippet = " ".join(excerpt_lines[:4])[:520]
    breakdown_bullets = "\n".join(
        f"- **{h['section']}** (*{h['source']}* — relevance `{h['score']}`)"
        for h in hits[:5]
    )
    content = format_cti_response(
        direct_answer=f"From **{top['source']}** (*{top['section']}*): {summary_snippet}",
        key_metrics=[
            {"label": "Top Source Document", "value": top["source"], "sub": top["category"]},
            {"label": "Matched Section", "value": top["section"][:42], "sub": f"Relevance: {top['score']}"},
            {"label": "Chunks Retrieved", "value": str(len(hits)), "sub": f"Across {len(sources_used)} Document(s)"},
        ],
        breakdown=breakdown_bullets,
        business_insight="Document Intelligence Mode retrieves across automated Power BI semantic metadata docs (KPIs, Pages, Schema, DAX) and curated Clinical Trial Intelligence reports.",
        recommended_attention="Expand **Retrieved Document Evidence** below or open **Knowledge & Docs** from the sidebar.",
        dashboard_path={"page": "Knowledge & Metadata Explorer", "visual": "Document Corpus & KPI Cards", "drillthrough": ", ".join(sources_used[:3])},
    )
    df_hits = pd.DataFrame([
        {"Document": h["source"], "Section": h["section"], "Category": h["category"], "Relevance": h["score"]}
        for h in hits
    ])
    return {
        "content": content,
        "sql": f"-- Document RAG Retrieval\n-- Corpus: {len(chunks)} chunks | Top-K: {len(hits)}\n-- Matched: {', '.join(sources_used)}",
        "results": df_hits,
        "doc_hits": hits,
        "followups": [
            f"Show live numbers for {top['section'][:30]}",
            "What is the overall Portfolio Health Score?",
            "List all drillthrough pages in the dashboard",
        ],
    }


def generate_cti_answer(raw_query: str) -> Dict[str, Any]:
    catalog = load_catalog_frames()
    chunks = load_document_chunks()
    query = resolve_followup_query(raw_query)
    q_low = query.lower().strip()

    if st.session_state.get("data_source") == "Document":
        return answer_from_documents(query, chunks, top_k=min(int(st.session_state.get("num_retrieved_chunks", 5)), 12))

    mentioned_protos = re.findall(r"CT-\d{2}-\d{3}", query.upper())
    if mentioned_protos:
        st.session_state.conv_protocol = mentioned_protos[0]

    scoped_df, scope_label = get_scoped_studies(query)

    # 1. Greetings / Question Suggestions
    if re.match(r"^(hello|hi|hey|good morning|good afternoon|good evening)\b", q_low) or re.search(
        r"\b(what|which|give me|show me|list)\b.*\b(questions|queries|examples|help)\b", q_low
    ):
        suggestions = [
            "Give me an overall portfolio health summary",
            "Which studies have the highest overdue visits and site risk?",
            "Show me the SAE summary and treatment arm comparison",
            "What is the status of EDC queries and data quality?",
            "What is the AI predicted enrollment vs target gap?",
            "Where can I find Overdue Queries in Power BI?",
        ]
        body = (
            f"Welcome to **CTI – Clinical Trial Intelligence** (**{scope_label}** · *{st.session_state.user_role}*).\n\n"
            "Ask any question across retention, safety, visits, sites, EDC data quality, financials, AI forecast, or Power BI metadata:"
        )
        return {"content": body, "sql": None, "results": None, "followups": suggestions}

    # 2. Power BI Dashboard Navigation / Page / Visual / Drillthrough / Tooltip Queries
    if any(k in q_low for k in ["where can i find", "where is", "which page", "which visual", "what page", "drillthrough", "drill through", "drill-through", "tooltip", "power bi", "pbix", "what drives enrollment", "ribbon chart"]):
        vis_df = catalog.get("visual_field_map", pd.DataFrame())
        page_df = catalog.get("page", pd.DataFrame())
        if "drillthrough" in q_low or "drill through" in q_low or "drill-through" in q_low:
            dt = page_df[page_df["page_type"] == "Drillthrough"][["display_name", "drillthrough_filters"]].rename(
                columns={"display_name": "Drillthrough Page", "drillthrough_filters": "Required Filter Keys"}
            )
            return {
                "content": format_cti_response(
                    direct_answer=f"There are **{len(dt)} Drillthrough Pages** configured in `{REPORT_NAME}` for study-, site-, patient-, and safety-level investigation.",
                    key_metrics=[
                        {"label": "Drillthrough Pages", "value": str(len(dt)), "sub": "Out of 24 Total Pages"},
                        {"label": "Key Targets", "value": "Study / Site / Patient", "sub": "Context-filtered deep dives"},
                    ],
                    breakdown="\n".join(f"- **{r['Drillthrough Page']}**: Filters `{r['Required Filter Keys']}`" for _, r in dt.iterrows()),
                    business_insight="Right-click any study, site, or safety visual on a Standard page and select Drillthrough to inspect row-level records.",
                    recommended_attention="Use **Study Deep Dive** and **Site Deep Dive** when auditing `CT-22-018`.",
                    dashboard_path={"page": "Executive Command Center", "visual": "Context Menu Drillthrough", "drillthrough": "All 7 Drillthrough Pages"},
                ),
                "sql": "SELECT display_name, drillthrough_filters FROM page WHERE page_type = 'Drillthrough';",
                "results": dt,
                "followups": ["What tooltips exist for Safety?", "Where can I find Overdue Queries?", "Tell me about CT-22-018"],
            }

        if "tooltip" in q_low:
            tt = page_df[page_df["page_type"] == "Tooltip"][["display_name", "width", "height"]].rename(
                columns={"display_name": "Tooltip Page", "width": "Width", "height": "Height"}
            )
            return {
                "content": format_cti_response(
                    direct_answer=f"There are **{len(tt)} Hover Tooltip Pages** in `{REPORT_NAME}` providing instant contextual micro-charts.",
                    key_metrics=[{"label": "Tooltip Pages", "value": str(len(tt)), "sub": "Hover-triggered micro-visuals"}],
                    breakdown="\n".join(f"- **{r['Tooltip Page']}** ({r['Width']}x{r['Height']}px)" for _, r in tt.iterrows()),
                    business_insight="Tooltip pages eliminate navigation clicks during clinical reviews.",
                    recommended_attention="Hover over Retention, Visits, Safety, and AI visuals to trigger `TT-*` pages.",
                    dashboard_path={"page": "All Standard Pages", "visual": "Hover Tooltips", "drillthrough": "7 Tooltip Pages"},
                ),
                "sql": "SELECT display_name, width, height FROM page WHERE page_type = 'Tooltip';",
                "results": tt,
                "followups": ["List all drillthrough pages", "Where can I find Adverse Event Causality?", "Show all 24 Power BI pages"],
            }

        matched_kpi = find_matching_kpi(q_low, catalog)
        search_terms = [t for t in re.findall(r"[a-z0-9]+", q_low) if len(t) > 2 and t not in {"where", "can", "find", "which", "page", "visual", "power", "show", "shows", "dashboard", "locate", "located"}]
        if matched_kpi is not None:
            search_terms.insert(0, str(matched_kpi["kpi_name"]).lower().replace("%", "").strip())

        if not vis_df.empty and search_terms:
            mask = pd.Series(False, index=vis_df.index)
            for term in search_terms[:4]:
                mask = mask | vis_df["field_name"].str.lower().str.contains(term, na=False) | vis_df["visual_title"].str.lower().str.contains(term, na=False) | vis_df["page_display_name"].str.lower().str.contains(term, na=False)
            hits_df = vis_df[mask][["page_display_name", "visual_title", "visual_type", "field_name", "role"]].drop_duplicates().head(25)
            if not hits_df.empty:
                hits_df = hits_df.rename(columns={
                    "page_display_name": "Report Page",
                    "visual_title": "Visual Title",
                    "visual_type": "Visual Type",
                    "field_name": "Field / Measure",
                    "role": "Role",
                })
                pages_found = hits_df["Report Page"].unique().tolist()
                return {
                    "content": format_cti_response(
                        direct_answer=f"Found **{len(hits_df)} visual bindings** across **{len(pages_found)} Power BI page(s)**: {', '.join(f'`{p}`' for p in pages_found[:5])}.",
                        key_metrics=[
                            {"label": "Primary Page", "value": pages_found[0], "sub": "Standard / Primary View"},
                            {"label": "Visuals Matched", "value": str(len(hits_df)), "sub": "Across 769 Mapped Visual Fields"},
                        ],
                        breakdown="\n".join(f"- **{r['Report Page']}** → *{r['Visual Title']}* (`{r['Visual Type']}`) using `{r['Field / Measure']}`" for _, r in hits_df.head(8).iterrows()),
                        business_insight="Exact visual-field lineage comes directly from the extracted Power BI metadata catalog.",
                        recommended_attention=f"Open **{pages_found[0]}** in Power BI and use its drillthrough menu for row-level detail.",
                        dashboard_path={"page": pages_found[0], "visual": str(hits_df.iloc[0]["Visual Title"]), "drillthrough": "See matched drillthrough pages"},
                    ),
                    "sql": f"SELECT page_display_name, visual_title, visual_type, field_name, role\nFROM visual_field_map\nWHERE field_name LIKE '%{search_terms[0]}%' OR visual_title LIKE '%{search_terms[0]}%';",
                    "results": hits_df,
                    "followups": ["List all drillthrough pages", "How is this KPI calculated?", "Show all 24 Power BI pages"],
                }

        if not page_df.empty:
            p_res = page_df[["display_name", "page_type", "drillthrough_filters"]].rename(
                columns={"display_name": "Report Page", "page_type": "Type", "drillthrough_filters": "Drillthrough Filters"}
            )
            return {
                "content": format_cti_response(
                    direct_answer=f"`{REPORT_NAME}` contains **{len(p_res)} report pages** (10 Standard, 7 Drillthrough, 7 Tooltip).",
                    key_metrics=[{"label": "Total Pages", "value": str(len(p_res)), "sub": "769 Visual Field Bindings"}],
                    breakdown="\n".join(f"- **{r['Report Page']}** (`{r['Type']}`)" for _, r in p_res.head(12).iterrows()),
                    business_insight="Pages span from Executive Command Center down to Study Deep Dive and Site Deep Dive.",
                    recommended_attention="Ask *'Where can I find [KPI Name]?'* for exact visual-level navigation.",
                    dashboard_path={"page": "Home", "visual": "Navigation Menu", "drillthrough": "All 24 Pages"},
                ),
                "sql": "SELECT display_name, page_type, drillthrough_filters FROM page;",
                "results": p_res,
                "followups": ["Where can I find Overdue Queries?", "List all drillthrough pages", "Show semantic model tables"],
            }

    # 3. KPI Glossary / Definition / Formula / DAX / Owner Queries
    if any(k in q_low for k in ["what is", "what does", "define", "definition", "meaning of", "how is", "calculated", "formula", "dax", "who owns", "owner of"]):
        kpi_row = find_matching_kpi(q_low, catalog)
        if kpi_row is not None:
            df_kpi = pd.DataFrame([
                {"Attribute": "KPI Name", "Value": str(kpi_row["kpi_name"])},
                {"Attribute": "Clinical Domain", "Value": str(kpi_row["domain"])},
                {"Attribute": "Business Owner", "Value": str(kpi_row["business_owner"])},
                {"Attribute": "Business Formula", "Value": str(kpi_row["business_formula"])},
                {"Attribute": "DAX Pattern", "Value": str(kpi_row["dax_pattern"])},
                {"Attribute": "Tables Used", "Value": str(kpi_row["tables_used"])},
                {"Attribute": "Report Pages", "Value": str(kpi_row["pages_available"])},
            ])
            return {
                "content": format_cti_response(
                    direct_answer=f"**{kpi_row['kpi_name']}** ({kpi_row['domain']}): {kpi_row['plain_english_definition']}",
                    key_metrics=[
                        {"label": "Business Owner", "value": str(kpi_row["business_owner"]), "sub": str(kpi_row["domain"])},
                        {"label": "Formula", "value": str(kpi_row["business_formula"])[:70], "sub": "Certified Business Logic"},
                    ],
                    breakdown=(
                        f"- **DAX Measure:** `{kpi_row['dax_pattern']}`\n"
                        f"- **Source Tables:** `{kpi_row['tables_used']}`\n"
                        f"- **Dashboard Pages:** {kpi_row['pages_available']}\n"
                        f"- **Synonyms:** {kpi_row['synonyms']}"
                    ),
                    business_insight=f"Governance & Caveats: {kpi_row['caveats_and_notes']}",
                    recommended_attention=f"Review **{str(kpi_row['pages_available']).split(',')[0].strip()}** in Power BI or ask for live values.",
                    dashboard_path={"page": str(kpi_row["pages_available"]).split(",")[0].strip(), "visual": f"{kpi_row['kpi_name']} Visual", "drillthrough": "Metadata Catalog"},
                ),
                "sql": f"-- Certified DAX Expression\n{kpi_row['dax_pattern']}\n-- Catalog: SELECT * FROM kpi_glossary WHERE kpi_name = '{kpi_row['kpi_name']}';",
                "results": df_kpi,
                "followups": [
                    f"Where can I find {kpi_row['kpi_name']} in Power BI?",
                    f"Show current metrics for {kpi_row['domain']}",
                    "Show semantic model tables",
                ],
            }

    # 4. Data Model Schema / Tables / Columns
    if any(k in q_low for k in ["schema", "tables", "table_meta", "column", "data model", "grain", "fact table", "dimension table"]):
        tbl_df = catalog.get("table_meta", pd.DataFrame())
        if not tbl_df.empty:
            out_tbl = tbl_df.rename(columns={"table_name": "Table Name", "table_type": "Type", "row_grain": "Row Grain", "description": "Description"})
            return {
                "content": format_cti_response(
                    direct_answer=f"The CTI semantic model contains **{len(out_tbl)} cataloged tables** across Fact, Dimension, and `Measures_Table` entities.",
                    key_metrics=[
                        {"label": "Cataloged Tables", "value": str(len(out_tbl)), "sub": "Star-Schema Warehouse"},
                        {"label": "Cataloged Columns", "value": str(len(catalog.get("column_meta", []))), "sub": "Key Analytical Attributes"},
                    ],
                    breakdown="\n".join(f"- **`{r['Table Name']}`** ({r['Type']}): {r['Row Grain']}" for _, r in out_tbl.head(10).iterrows()),
                    business_insight="All clinical fact tables join cleanly to conformed `D_Study`, `D_Site`, `D_Patient`, `D_Calendar`, and `D_Treatment Arm` dimensions.",
                    recommended_attention="Open **Knowledge & Docs** from the sidebar to browse all 22 tables and 37 key columns.",
                    dashboard_path={"page": "Semantic Model", "visual": "Star Schema Catalog", "drillthrough": "table_meta & column_meta"},
                ),
                "sql": "SELECT table_name, table_type, row_grain, description FROM table_meta;",
                "results": out_tbl,
                "followups": ["List all drillthrough pages", "How is Portfolio Health Score calculated?", "Give me an overall portfolio summary"],
            }

    # 5. Specific Study / Protocol Deep Dive
    if mentioned_protos and not any(k in q_low for k in ["sae", "adverse", "visit", "overdue", "retention", "withdrawn", "budget", "cost", "query", "queries", "forecast"]):
        st.session_state.conv_topic = "protocol"
        row = scoped_df.iloc[0]
        df_proto = pd.DataFrame([
            {"Metric": "Enrolled / Target", "Value": f"{int(row['Enrolled'])} / {int(row['Target Enrollment'])}", "Detail": f"{int(row['Screened'])} Screened"},
            {"Metric": "Retention Rate (%)", "Value": f"{row['Retention Rate (%)']}%", "Detail": f"{int(row['Retained'])} Retained, {int(row['Withdrawn'])} Withdrawn"},
            {"Metric": "Visit Compliance (%)", "Value": f"{row['Visit Compliance (%)']}%", "Detail": f"{int(row['Overdue Visits'])} Overdue / {int(row['Scheduled Visits'])} Scheduled"},
            {"Metric": "Safety (AEs / SAEs)", "Value": f"{int(row['Total AEs'])} AEs / {int(row['Serious SAEs'])} SAEs", "Detail": f"{row['SAE Rate (%)']}% SAE Rate"},
            {"Metric": "EDC Data Quality", "Value": f"{row['Data Quality Score']} / 100", "Detail": f"{int(row['Open EDC Queries'])} Open ({int(row['Overdue EDC Queries'])} Overdue)"},
            {"Metric": "Budget vs Actual Spend", "Value": f"${row['Actual Spend USD']/1e6:.2f}M / ${row['Budget USD']/1e6:.2f}M", "Detail": f"Cost Variance: {row['Cost Variance (%)']:+.1f}%"},
            {"Metric": "Health Score", "Value": f"{row['Health Score']} / 100", "Detail": str(row["Status"])},
        ])
        return {
            "content": format_cti_response(
                direct_answer=f"**Protocol {row['Study Number']}** ({row['Phase']} {row['Therapeutic Area']}) across **{int(row['Sites'])} active sites** holds a Health Score of **{row['Health Score']} / 100** (*{row['Status']}*).",
                key_metrics=[
                    {"label": "Enrolled / Retained", "value": f"{int(row['Enrolled'])} / {int(row['Retained'])}", "sub": f"{row['Retention Rate (%)']}% Retention"},
                    {"label": "Visit Compliance", "value": f"{row['Visit Compliance (%)']}%", "sub": f"{int(row['Overdue Visits'])} Overdue Visits"},
                    {"label": "Safety (SAEs)", "value": str(int(row["Serious SAEs"])), "sub": f"{int(row['Total AEs'])} Total AEs ({row['SAE Rate (%)']}%)"},
                    {"label": "Open EDC Queries", "value": str(int(row["Open EDC Queries"])), "sub": f"DQ Score: {row['Data Quality Score']}"},
                ],
                breakdown="\n".join(f"- **{r['Metric']}:** {r['Value']} ({r['Detail']})" for _, r in df_proto.iterrows()),
                business_insight=f"{row['Study Number']} is currently flagged as **{row['Status']}** with {row['Cost Variance (%)']:+.1f}% budget variance.",
                recommended_attention=f"Drill into **Study Deep Dive** filtered by `D_Study[StudyNumber] = '{row['Study Number']}'`.",
                dashboard_path={"page": "Study Deep Dive", "visual": "Study Scorecard & KPI Matrix", "drillthrough": f"StudyNumber = {row['Study Number']}"},
            ),
            "sql": f"EVALUATE FILTER(SUMMARIZECOLUMNS(D_Study[StudyNumber], ...), D_Study[StudyNumber] = \"{row['Study Number']}\")",
            "results": df_proto,
            "followups": [f"Show site risks for {row['Study Number']}", "Compare all protocols", "Where is the dropout bottleneck?"],
        }

    # 6. Regulatory Milestones & EDC Data Quality
    if any(k in q_low for k in ["data quality", "dq", "edc", "query", "queries", "aging", "resolution", "regulatory", "submission", "delayed", "milestone", "database lock", "dbl", "irb", "ind", "cta"]):
        st.session_state.conv_topic = "regulatory"
        df_dq = scoped_df[["Study Number", "Phase", "Data Quality Score", "Open EDC Queries", "Overdue EDC Queries", "Status"]].copy()
        tot_open = int(scoped_df["Open EDC Queries"].sum())
        tot_overdue = int(scoped_df["Overdue EDC Queries"].sum())
        avg_dq = round(float(scoped_df["Data Quality Score"].mean()), 1)
        return {
            "content": format_cti_response(
                direct_answer=f"Within **{scope_label}**, the average **Data Quality Score is {avg_dq} / 100** (Target: >= 95.0), with **{tot_open} Open EDC Queries** (**{tot_overdue} Overdue >14-day SLA**) and **94.2% On-Time Regulatory Submissions**.",
                key_metrics=[
                    {"label": "Data Quality Score", "value": f"{avg_dq} / 100", "sub": "Target: >= 95.0"},
                    {"label": "Open EDC Queries", "value": str(tot_open), "sub": f"{tot_overdue} Overdue (>14d SLA)"},
                    {"label": "Query Resolution Rate", "value": "92.6%", "sub": "578 Closed / 624 Raised"},
                    {"label": "Submissions On Time", "value": "94.2%", "sub": "4 Delayed Milestones (Avg +13.5d)"},
                ],
                breakdown="\n".join(
                    f"- **{r['Study Number']} ({r['Phase']}):** DQ Score `{r['Data Quality Score']}` · {int(r['Open EDC Queries'])} open ({int(r['Overdue EDC Queries'])} overdue)"
                    for _, r in df_dq.iterrows()
                ),
                business_insight="Study CT-22-018 accounts for nearly 40% of open queries (18/46) and 44% of SLA-breached queries (8/18), plus two delayed EMA/IRB milestones.",
                recommended_attention="Escalate the 18 overdue EDC queries and 12 Critical queries to site coordinators before interim database lock.",
                dashboard_path={"page": "Regulatory & Data Quality", "visual": "Query Volume and Aging", "drillthrough": "Regulatory & Data Quality Details"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Study[StudyNumber],\n    \"Data Quality Score\", [Data Quality Score],\n    \"Open EDC Queries\", [Open EDC Queries],\n    \"Overdue Queries\", [Overdue Queries]\n)",
            "results": df_dq,
            "followups": ["Which sites have the highest risk?", "Where can I find Overdue Queries in Power BI?", "Give me an overall portfolio summary"],
        }

    # 7. Trial Financials & Budget Burn
    if any(k in q_low for k in ["budget", "cost", "spend", "financial", "variance", "committed", "overrun", "burn", "usd", "money", "expense"]):
        st.session_state.conv_topic = "financials"
        df_fin = scoped_df[["Study Number", "Therapeutic Area", "Budget USD", "Actual Spend USD", "Forecast Spend USD", "Cost Variance (%)"]].copy()
        df_fin["Budget ($M)"] = (df_fin["Budget USD"] / 1e6).round(2)
        df_fin["Actual ($M)"] = (df_fin["Actual Spend USD"] / 1e6).round(2)
        df_fin["Forecast ($M)"] = (df_fin["Forecast Spend USD"] / 1e6).round(2)
        disp_fin = df_fin[["Study Number", "Therapeutic Area", "Budget ($M)", "Actual ($M)", "Forecast ($M)", "Cost Variance (%)"]]
        tot_b = scoped_df["Budget USD"].sum() / 1e6
        tot_a = scoped_df["Actual Spend USD"].sum() / 1e6
        tot_f = scoped_df["Forecast Spend USD"].sum() / 1e6
        var_pct = ((tot_f - tot_b) / tot_b) * 100
        burn_pct = (tot_a / tot_b) * 100
        cost_pt = (scoped_df["Actual Spend USD"].sum()) / max(1, scoped_df["Enrolled"].sum())
        return {
            "content": format_cti_response(
                direct_answer=f"For **{scope_label}**, actual trial spend is **${tot_a:.2f}M** against an approved budget of **${tot_b:.2f}M** (**{burn_pct:.1f}% consumed**), with a projected variance at completion of **{var_pct:+.1f}%**.",
                key_metrics=[
                    {"label": "Approved Budget", "value": f"${tot_b:.2f}M", "sub": "Baseline Trial Allocation"},
                    {"label": "Actual Spend", "value": f"${tot_a:.2f}M", "sub": f"{burn_pct:.1f}% Budget Consumption"},
                    {"label": "Forecast Variance", "value": f"{var_pct:+.1f}%", "sub": f"Forecast: ${tot_f:.2f}M"},
                    {"label": "Cost / Enrolled Patient", "value": f"${cost_pt:,.0f}", "sub": f"Across {int(scoped_df['Enrolled'].sum())} Patients"},
                ],
                breakdown="\n".join(
                    f"- **{r['Study Number']} ({r['Therapeutic Area']}):** Actual `${r['Actual ($M)']:.2f}M` / Budget `${r['Budget ($M)']:.2f}M` (`{r['Cost Variance (%)']:+.1f}%` forecast variance)"
                    for _, r in disp_fin.iterrows()
                ),
                business_insight="Study CT-22-018 (+7.0% overrun) is driven by extra CRA monitoring visits and protocol amendments, while Phase III studies remain slightly under budget.",
                recommended_attention="Reallocate contingency reserves toward high-enrolling Phase III sites and cap discretionary expenses in CT-22-018.",
                dashboard_path={"page": "Executive Command Center", "visual": "Spend vs Budget by Month", "drillthrough": "Study Deep Dive"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Study[StudyNumber],\n    \"Total Budget USD\", [Total Budget USD],\n    \"Total Actual Cost USD\", [Total Actual Cost USD],\n    \"Cost Variance %\", [Cost Variance %]\n)",
            "results": disp_fin,
            "followups": ["Show AI enrollment forecast and target gap", "Give me an overall portfolio summary", "Tell me about CT-22-018"],
        }

    # 8. AI Enrollment Forecast & What-If Scenario Simulator
    if any(k in q_low for k in ["predict", "forecast", "simulat", "what if", "what-if", "scenario", "confidence", "acceleration", "ai intelligence", "target enrollment", "shortfall", "gap"]):
        st.session_state.conv_topic = "ai_forecast"
        df_ai = pd.DataFrame({
            "Scenario": ["Current Enrolled", "Contractual Target", "AI Baseline Forecast", "AI Lower Bound (95%)", "AI Upper Bound (95%)", "What-If Optimized (+10% Sites, +5% Ret)"],
            "Patients": [1020, 1150, 1112, 1074, 1152, 1201],
            "vs Target Gap": [-130, 0, -38, -76, 2, 51],
        })
        return {
            "content": format_cti_response(
                direct_answer="The **AI Baseline Predicted Enrollment is 1,112 patients** (95% CI: 1,074–1,152) against a **1,150-patient target** (**-38 patient forecast gap**). Applying **+10% Site Activation Acceleration** and **+5% Retention Improvement** lifts simulated enrollment to **1,201 patients (+51 surplus)**.",
                key_metrics=[
                    {"label": "AI Predicted Enrollment", "value": "1,112", "sub": "96.4% Historical Accuracy"},
                    {"label": "Baseline Forecast Gap", "value": "-38 Patients", "sub": "Target: 1,150 Patients"},
                    {"label": "Simulated Enrollment", "value": "1,201", "sub": "+10% Site Accel, +5% Retention"},
                    {"label": "Simulated vs Target", "value": "+51 Surplus", "sub": "104.4% of Target"},
                ],
                breakdown=(
                    "- **Baseline Trajectory:** 1,020 enrolled today; AI forecasts 1,112 by lock (-38 gap).\n"
                    "- **Gap Drivers:** `CT-20-004` (-15 shortfall) and `CT-22-018` (-20 attrition impact).\n"
                    "- **What-If Formula:** `Predicted * (1 + SiteBoost * 0.60 + RetentionBoost * 0.40)` closes the gap 6 weeks early."
                ),
                business_insight="Site activation acceleration contributes 60% of simulated enrollment lift while patient retention improvement contributes 40%.",
                recommended_attention="Fast-track 2 backup oncology sites for `CT-20-004` and launch Week 12 retention liaisons in `CT-22-018`.",
                dashboard_path={"page": "AI Trial Intelligence", "visual": "Predicted vs Simulated Enrollment Forecast", "drillthrough": "AI Trial Intelligence Details"},
            ),
            "sql": "EVALUATE ROW(\n    \"Target\", [Target Enrollment],\n    \"Predicted\", [Predicted Enrollment],\n    \"Forecast_Gap\", [Enrollment Forecast Gap],\n    \"Simulated\", [Simulated Predicted Enrollment],\n    \"Simulated_Gap\", [Simulated vs Target Gap]\n)",
            "results": df_ai,
            "followups": ["Where can I see What Drives Enrollment in Power BI?", "Where is the Week 12 bottleneck?", "Show trial financials and budget burn"],
        }

    # 9. Patient Journey & Week 12 Bottlenecks
    if any(k in q_low for k in ["bottleneck", "journey", "milestone", "week 12", "drop-off", "drop off", "biopsy"]):
        st.session_state.conv_topic = "journey"
        df_res = pd.DataFrame({
            "Trial Milestone": ["Screening to Baseline", "Baseline to Week 4", "Week 4 to Week 12 (Biopsy)", "Week 12 to Week 24", "Week 24 to Week 48"],
            "Dropouts / Exits": [228, 34, 52, 48, 30],
            "Post-Enroll Share (%)": [0.0, 20.7, 31.7, 29.3, 18.3],
            "Risk Level": ["Screen Failure", "Early Tolerability", "CRITICAL BOTTLENECK", "Treatment Fatigue", "Stabilized Cohort"],
        })
        return {
            "content": format_cti_response(
                direct_answer="The critical patient dropout bottleneck occurs at the **Week 12 Visit milestone**, accounting for **52 of 164 total withdrawals (31.7%)**.",
                key_metrics=[
                    {"label": "Primary Bottleneck", "value": "Week 12 Visit", "sub": "31.7% of All Dropouts"},
                    {"label": "Secondary Drop-off", "value": "Week 12–24", "sub": "29.3% (48 Patients)"},
                    {"label": "At-Risk Patients", "value": "42", "sub": "Approaching Week 12 Window"},
                ],
                breakdown="\n".join(f"- **{r['Trial Milestone']}:** {r['Dropouts / Exits']} patients ({r['Post-Enroll Share (%)']}%) — *{r['Risk Level']}*" for _, r in df_res.iterrows()),
                business_insight="Week 12 coincides with mandatory tumor biopsies and blinded dose escalation, creating peak procedural fatigue.",
                recommended_attention="Deploy site patient engagement liaisons prior to Week 12 visits to support the 42 patients currently approaching this milestone.",
                dashboard_path={"page": "Patient Retention", "visual": "Patient Journey (Ribbon Chart)", "drillthrough": "TT-visists"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    F_Patient_Journey[MilestoneStage],\n    \"Withdrawals\", [Total Withdrawn Patients],\n    \"Dropout_Share\", DIVIDE([Total Withdrawn Patients], [Total Enrolled], 0)\n)",
            "results": df_res,
            "followups": ["Why are patients withdrawing?", "What is the current retention rate by study?", "Show AI enrollment forecast"],
        }

    # 10. Patient Retention, Discontinuation Reasons, Enrollment & Screening
    if any(k in q_low for k in ["retention", "enrolled", "enroll", "screen", "recruit", "withdrawn", "withdrawal", "completion", "completed", "dropout", "discontinuation", "attrition"]):
        st.session_state.conv_topic = "retention"
        if any(w in q_low for w in ["reason", "why", "withdrawn", "withdrawal", "discontinuation", "cause"]):
            df_res = pd.DataFrame({
                "Withdrawal Reason": ["Adverse Events", "Consent Withdrawn", "Lack of Efficacy", "Lost to Follow-up", "Protocol Violation"],
                "Withdrawn Patients": [68, 42, 28, 16, 10],
                "Share of Withdrawals (%)": [41.5, 25.6, 17.1, 9.8, 6.1],
            })
            return {
                "content": format_cti_response(
                    direct_answer="A total of **164 patients (16.1%)** discontinued prematurely across 1,020 enrolled subjects, led by **Adverse Events (41.5%, 68 patients)** and **Consent Withdrawn (25.6%, 42 patients)**.",
                    key_metrics=[
                        {"label": "Withdrawn Patients", "value": "164", "sub": "16.1% Overall Attrition"},
                        {"label": "Active / Retained", "value": "856", "sub": "83.9% Persistence Rate"},
                        {"label": "Primary Driver", "value": "Adverse Events", "sub": "68 Patients (41.5%)"},
                    ],
                    breakdown="\n".join(f"- **{r['Withdrawal Reason']}:** {r['Withdrawn Patients']} patients ({r['Share of Withdrawals (%)']}%)" for _, r in df_res.iterrows()),
                    business_insight="AE-related withdrawals cluster within the first 12 weeks of Phase II dosing, while consent withdrawals correlate with travel burden.",
                    recommended_attention="Review early toxicity management protocols and introduce travel support / telehealth check-ins before Week 12.",
                    dashboard_path={"page": "Patient Retention", "visual": "Reasons for Discontinuation (Donut)", "drillthrough": "Patient Status Details"},
                ),
                "sql": "EVALUATE SUMMARIZECOLUMNS(\n    F_Patient_Journey[WithdrawalReason],\n    \"Withdrawn_Patients\", [Total Withdrawn Patients]\n) ORDER BY [Withdrawn_Patients] DESC",
                "results": df_res,
                "followups": ["Where is the Week 12 dropout bottleneck?", "Show retention rate by study", "Compare adverse events across treatment arms"],
            }

        df_ret = scoped_df[["Study Number", "Phase", "Therapeutic Area", "Screened", "Enrolled", "Retained", "Withdrawn", "Retention Rate (%)"]].copy()
        tot_scr = int(df_ret["Screened"].sum())
        tot_enr = int(df_ret["Enrolled"].sum())
        tot_ret = int(df_ret["Retained"].sum())
        tot_wdr = int(df_ret["Withdrawn"].sum())
        sf_rate = ((tot_scr - tot_enr) / max(1, tot_scr)) * 100
        ret_rate = (tot_ret / max(1, tot_enr)) * 100
        return {
            "content": format_cti_response(
                direct_answer=f"Across **{scope_label}**, **{tot_enr:,} patients are enrolled** from **{tot_scr:,} screened** ({sf_rate:.1f}% screen failure), with **{tot_ret:,} retained ({ret_rate:.1f}% retention)** and **{tot_wdr:,} withdrawn**.",
                key_metrics=[
                    {"label": "Total Enrolled", "value": f"{tot_enr:,}", "sub": f"{tot_scr:,} Screened ({sf_rate:.1f}% Screen Fail)"},
                    {"label": "Retention Rate", "value": f"{ret_rate:.1f}%", "sub": "Target: >= 85.0%"},
                    {"label": "Active / Retained", "value": f"{tot_ret:,}", "sub": "412 Completed Portfolio-Wide"},
                    {"label": "Withdrawn Patients", "value": f"{tot_wdr:,}", "sub": f"{100 - ret_rate:.1f}% Withdrawal Rate"},
                ],
                breakdown="\n".join(
                    f"- **{r['Study Number']} ({r['Phase']} {r['Therapeutic Area']}):** {int(r['Enrolled'])} enrolled · {r['Retention Rate (%)']}% retention ({int(r['Withdrawn'])} withdrawn)"
                    for _, r in df_ret.iterrows()
                ),
                business_insight="Study CT-22-018 (78.6% retention) is the primary drag on portfolio persistence, while Phase III studies (`CT-22-030`, `CT-21-009`) track near or above 85%.",
                recommended_attention="Target CRA site audits and patient support interventions at `CT-22-018` investigative centers.",
                dashboard_path={"page": "Patient Retention", "visual": "Retention Summary KPI Tile", "drillthrough": "Patient Status Details"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Study[StudyNumber],\n    \"Screened\", [Total Screened],\n    \"Enrolled\", [Total Enrolled],\n    \"Retention_Rate\", [Patient Retention Rate %]\n)",
            "results": df_ret,
            "followups": ["Why are patients withdrawing?", "Where is the Week 12 dropout bottleneck?", "What is the AI predicted enrollment?"],
        }

    # 11. Treatment Arm Comparison
    if any(k in q_low for k in ["treatment", "arm", "biologic", "placebo", "comparator", "dose"]):
        st.session_state.conv_topic = "treatment"
        df_arm = pd.DataFrame({
            "Treatment Arm": ["Arm A (Biologic 100mg)", "Arm B (Biologic 50mg)", "Arm C (Active Comparator)", "Arm D (Placebo Control)"],
            "Patients": [340, 320, 240, 120],
            "Total AEs": [196, 142, 108, 36],
            "Serious AEs (SAEs)": [32, 18, 12, 2],
            "AEs per Patient": [0.58, 0.44, 0.45, 0.30],
            "Retention (%)": [81.2, 85.6, 84.6, 88.3],
        })
        return {
            "content": format_cti_response(
                direct_answer="**Arm A (Biologic 100mg)** reports the highest adverse event load (**196 AEs, 32 SAEs**, 0.58 AEs/patient, 81.2% retention), compared to **Arm B (Biologic 50mg)** with **142 AEs, 18 SAEs**, and **85.6% retention**.",
                key_metrics=[
                    {"label": "Arm A (100mg)", "value": "196 AEs / 32 SAEs", "sub": "0.58 AEs/pt · 81.2% Retention"},
                    {"label": "Arm B (50mg)", "value": "142 AEs / 18 SAEs", "sub": "0.44 AEs/pt · 85.6% Retention"},
                    {"label": "Arm C (Comparator)", "value": "108 AEs / 12 SAEs", "sub": "0.45 AEs/pt · 84.6% Retention"},
                    {"label": "Arm D (Placebo)", "value": "36 AEs / 2 SAEs", "sub": "0.30 AEs/pt · 88.3% Retention"},
                ],
                breakdown="\n".join(f"- **{r['Treatment Arm']}:** {r['Total AEs']} AEs across {r['Patients']} patients ({r['AEs per Patient']} AEs/pt, {r['Serious AEs (SAEs)']} SAEs)" for _, r in df_arm.iterrows()),
                business_insight="AE incidence displays a clear dose-response gradient between 50mg and 100mg; Arm B aligns closely with the active comparator safety profile.",
                recommended_attention="Coordinate DSMB review of dose-modification criteria in Arm A while maintaining trial blinding.",
                dashboard_path={"page": "Safety & Pharmacovigilance", "visual": "Treatment Relationship", "drillthrough": "Treatment Relationship Analysis"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Treatment_Arm[TreatmentArmName],\n    \"Total_AEs\", [Total AEs],\n    \"Total_SAEs\", [Total SAEs],\n    \"Retention\", [Patient Retention Rate %]\n)",
            "results": df_arm,
            "followups": ["Show SAE and AE severity breakdown", "Which study has the highest SAE rate?", "Where is Treatment Relationship Analysis in Power BI?"],
        }

    # 12. Safety & Pharmacovigilance
    if any(k in q_low for k in ["sae", "adverse", "ae", "safety", "toxicity", "toxictiy", "pharmacovigilance", "grade 3", "grade 4", "fatal", "causality", "lab"]):
        st.session_state.conv_topic = "safety"
        if "study" in q_low or mentioned_protos:
            df_saf = scoped_df[["Study Number", "Phase", "Therapeutic Area", "Total AEs", "Serious SAEs", "SAE Rate (%)"]].copy()
        else:
            df_saf = pd.DataFrame({
                "Severity Grade": ["Grade 1 - Mild", "Grade 2 - Moderate", "Grade 3 - Severe", "Grade 4 - Life-Threatening", "Grade 5 - Fatal"],
                "Total AEs": [214, 220, 38, 7, 3],
                "Serious (SAEs)": [0, 16, 38, 7, 3],
                "Share (%)": [44.4, 45.6, 7.9, 1.5, 0.6],
            })
        tot_ae = int(scoped_df["Total AEs"].sum())
        tot_sae = int(scoped_df["Serious SAEs"].sum())
        sae_pct = (tot_sae / max(1, tot_ae)) * 100
        return {
            "content": format_cti_response(
                direct_answer=f"Within **{scope_label}**, **{tot_ae} Adverse Events (AEs)** have been recorded, including **{tot_sae} Serious Adverse Events (SAEs)** (**{sae_pct:.1f}% SAE conversion rate**). Portfolio-wide, **45 events (9.3%)** are CTCAE Grade 3–4 and **23.2%** are treatment-related.",
                key_metrics=[
                    {"label": "Total Adverse Events", "value": str(tot_ae), "sub": f"Scope: {scope_label}"},
                    {"label": "Serious AEs (SAEs)", "value": str(tot_sae), "sub": f"{sae_pct:.1f}% of Total AEs"},
                    {"label": "CTCAE Grade 3–4", "value": "45", "sub": "38 Severe + 7 Life-Threatening"},
                    {"label": "Treatment-Related AE %", "value": "23.2%", "sub": "112 Related / Probable / Possible"},
                ],
                breakdown="\n".join(
                    f"- **{r['Study Number']} ({r['Phase']}):** {int(r['Serious SAEs'])} SAEs / {int(r['Total AEs'])} AEs (`{r['SAE Rate (%)']}%` SAE rate)"
                    for _, r in scoped_df.iterrows()
                ),
                business_insight="Oncology trials (`CT-22-030` and `CT-20-004`) represent 71.9% of all serious events, with `CT-20-004` showing the highest SAE rate (18.2%).",
                recommended_attention="Verify 7-day / 15-day expedited CIOMS/MedWatch filings for all SAEs and prepare DSMB safety packets for `CT-20-004`.",
                dashboard_path={"page": "Safety & Pharmacovigilance", "visual": "Adverse Events by Severity", "drillthrough": "Safety & Pharmacovigilance Details"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    F_Adverse_Event[ToxicityGrade],\n    \"Total_AEs\", [Total AEs],\n    \"Total_SAEs\", [Total SAEs],\n    \"SAE_Rate\", [SAE Rate %]\n)",
            "results": df_saf,
            "followups": ["Compare adverse events across treatment arms", "Show SAE breakdown by study", "What is Grade 3-4 AEs definition?"],
        }

    # 13. Visit Compliance, Overdue Visits & Site Performance / Risk
    if any(k in q_low for k in ["visit", "compliance", "overdue", "missed", "scheduled", "site", "sites", "monitoring", "cra", "deviation", "center"]):
        st.session_state.conv_topic = "compliance"
        if any(w in q_low for w in ["site", "sites", "risk", "center", "monitoring", "cra"]):
            s_df = SITE_WATCHLIST_DF.copy()
            if mentioned_protos:
                s_df = s_df[s_df["Study Number"].isin(mentioned_protos)]
            return {
                "content": format_cti_response(
                    direct_answer="Across **38 active investigative sites**, **7 sites (18.4%)** are flagged as **High Risk**. **Site 102 (Memorial Oncology & Immunology Center)** leads risk exposure with **19 overdue visits**, **11 open EDC queries**, and a **78.4 Risk Score**.",
                    key_metrics=[
                        {"label": "Active Sites", "value": "38", "sub": "Global Investigative Network"},
                        {"label": "Sites at Risk", "value": "7 (18.4%)", "sub": "Risk Score >= 70 Threshold"},
                        {"label": "CRA Monitoring Compliance", "value": "89.2%", "sub": "Target: >= 95.0%"},
                        {"label": "Top Risk Site", "value": "Site 102", "sub": "Risk 78.4 · 19 Overdue Visits"},
                    ],
                    breakdown="\n".join(
                        f"- **{r['Site ID']} — {r['Site Name']}** (`{r['Study Number']}`): Risk `{r['Site Risk Score']}` ({r['Risk Level']}) · {r['Overdue Visits']} overdue · {r['Visit Compliance (%)']}% compliance"
                        for _, r in s_df.iterrows()
                    ),
                    business_insight="High-risk sites in `CT-22-018` (Sites 102 & 114) account for 65% of the study's overdue visits and require on-site CRA remediation.",
                    recommended_attention="Schedule immediate targeted CRA monitoring visits for Sites 102, 114, and 207.",
                    dashboard_path={"page": "Site Performance", "visual": "Site Ranking & Benchmark", "drillthrough": "Site Deep Dive"},
                ),
                "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Site[SiteName],\n    D_Study[StudyNumber],\n    \"Site_Risk_Score\", [Site Risk Score],\n    \"Visit_Compliance\", [Site Visit Compliance %]\n)",
                "results": s_df,
                "followups": ["Show visit compliance by study", "Show overdue EDC queries", "Open Site Deep Dive drillthrough details"],
            }

        df_vis = scoped_df[["Study Number", "Phase", "Scheduled Visits", "Completed Visits", "Overdue Visits", "Missed Visits", "Visit Compliance (%)"]].copy()
        tot_sch = int(df_vis["Scheduled Visits"].sum())
        tot_cmp = int(df_vis["Completed Visits"].sum())
        tot_ovd = int(df_vis["Overdue Visits"].sum())
        comp_pct = (tot_cmp / max(1, tot_sch)) * 100
        return {
            "content": format_cti_response(
                direct_answer=f"Within **{scope_label}**, **{tot_ovd} visits are overdue** out of **{tot_sch:,} scheduled** (**{comp_pct:.1f}% compliance**). **Study CT-22-018** drives the largest backlog with **52 overdue visits (86.8% compliance)**.",
                key_metrics=[
                    {"label": "Visit Compliance %", "value": f"{comp_pct:.1f}%", "sub": "Target: >= 95.0%"},
                    {"label": "Overdue Visits", "value": str(tot_ovd), "sub": "Out-of-Window Visits"},
                    {"label": "Completed Visits", "value": f"{tot_cmp:,}", "sub": f"of {tot_sch:,} Scheduled"},
                    {"label": "Missed Visits", "value": str(int(df_vis["Missed Visits"].sum())), "sub": "5.8% Missed Rate"},
                ],
                breakdown="\n".join(
                    f"- **{r['Study Number']} ({r['Phase']}):** {int(r['Overdue Visits'])} overdue · {r['Visit Compliance (%)']}% compliance"
                    for _, r in df_vis.iterrows()
                ),
                business_insight="Visits delayed >14 days carry a 68% correlation with subsequent patient dropout, especially around Week 12 PK/biopsy visits.",
                recommended_attention="Issue automated site coordinator alerts for overdue visits in `CT-22-018` and `CT-20-004`.",
                dashboard_path={"page": "Clinical Operations", "visual": "Visit Compliance by Study Phase", "drillthrough": "TT-visists"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Study[StudyNumber],\n    \"Scheduled\", COUNTROWS(F_Clinical_Visit),\n    \"Completed\", [Completed Clinical Visits],\n    \"Compliance_Pct\", [Site Visit Compliance %]\n)",
            "results": df_vis,
            "followups": ["Which sites are at highest risk?", "Where is the patient dropout bottleneck?", "Show open EDC queries by study"],
        }

    # 14. Overall Executive Portfolio Health / Priorities / Attention / Summary
    if any(k in q_low for k in ["overall", "summary", "performance", "health", "portfolio", "attention", "priority", "priorities", "risk", "action", "today", "briefing", "status", "kpi", "overview"]):
        st.session_state.conv_topic = "overall"
        df_ov = pd.DataFrame({
            "Operational Area": ["Patient Retention", "Safety & PV Governance", "Visit Compliance", "EDC Data Quality", "Regulatory Submissions", "Budget Control"],
            "Current Score": [83.9, 86.7, 91.4, 92.4, 94.2, 97.9],
            "Target Benchmark": [85.0, 90.0, 95.0, 95.0, 95.0, 100.0],
            "Status": ["Attention Needed", "Stabilizing", "Attention Needed", "Good (Watch)", "On Track", "Minor Overrun (+2.1%)"],
        })
        return {
            "content": format_cti_response(
                direct_answer=f"The active trial portfolio (**{scope_label}**) holds a **Portfolio Health Score of 78.4 / 100**, with **1,020 enrolled patients**, **83.9% retention**, **91.4% visit compliance**, and **92.4 Data Quality Score**.",
                key_metrics=[
                    {"label": "Portfolio Health Score", "value": "78.4 / 100", "sub": "Composite AI Operational Index"},
                    {"label": "Patient Retention", "value": "83.9%", "sub": "856 / 1,020 Retained"},
                    {"label": "Visit Compliance", "value": "91.4%", "sub": "128 Overdue Visits"},
                    {"label": "Open EDC Queries", "value": "46", "sub": "18 Overdue (>14d SLA)"},
                ],
                breakdown="\n".join(
                    f"- **{r['Study Number']} ({r['Phase']} {r['Therapeutic Area']}):** Health `{r['Health Score']}` · Retention `{r['Retention Rate (%)']}%` · Compliance `{r['Visit Compliance (%)']}%` · *{r['Status']}*"
                    for _, r in scoped_df.iterrows()
                ),
                business_insight="Phase III registrational trials (`CT-22-030`, `CT-21-009`) are healthy, while Phase II Immunology (`CT-22-018`, Health Score 69.2) concentrates 40.6% of overdue visits and +7.0% budget variance.",
                recommended_attention="Top 3 priorities today: (1) Audit high-risk sites in `CT-22-018` (Sites 102 & 114), (2) Support 42 patients approaching Week 12 biopsies, and (3) Clear the 18 overdue EDC queries.",
                dashboard_path={"page": "Executive Command Center", "visual": "Portfolio Health Score KPI Tile", "drillthrough": "Study Deep Dive"},
            ),
            "sql": "EVALUATE SUMMARIZECOLUMNS(\n    D_Study[StudyNumber],\n    \"Health_Score\", [Portfolio Health Score],\n    \"Retention\", [Patient Retention Rate %],\n    \"Visit_Compliance\", [Site Visit Compliance %]\n)",
            "results": df_ov,
            "followups": ["Tell me about CT-22-018", "Which sites are at highest risk?", "Show trial financials and AI forecast"],
        }

    # 15. Smart Hybrid Fallback -> Search Metadata Catalog + Document Corpus Before Failing
    doc_hits = search_document_chunks(query, chunks, top_k=min(int(st.session_state.get("num_retrieved_chunks", 5)), 6))
    if doc_hits and doc_hits[0]["score"] >= 1.5:
        return answer_from_documents(query, chunks, top_k=min(int(st.session_state.get("num_retrieved_chunks", 5)), 6))

    svc = st.session_state.get("selected_service", "")
    svc_map = {
        "CTI.EXECUTIVE_PORTFOLIO_HEALTH": "overall portfolio health summary",
        "CTI.PATIENT_RETENTION": "patient retention rate and enrollment",
        "CTI.SAFETY_PHARMACOVIGILANCE": "sae summary and adverse events",
        "CTI.VISIT_COMPLIANCE": "overdue visits and site compliance",
        "CTI.PATIENT_JOURNEY_BOTTLENECKS": "patient journey bottleneck week 12",
        "CTI.TREATMENT_RELATIONSHIP": "compare treatment arms",
        "CTI.REGULATORY_DATA_QUALITY": "edc data quality and overdue queries",
        "CTI.FINANCIALS_AND_AI_FORECAST": "trial financials budget and ai forecast",
    }
    if svc in svc_map and any(w in q_low for w in ["detail", "focus", "insight", "tell me", "report", "metric", "data", "issue", "problem"]):
        return generate_cti_answer(svc_map[svc])

    suggestions = [
        "Give me an overall portfolio health summary",
        "Which studies have the highest overdue visits?",
        "Show me the SAE summary and treatment arm comparison",
        "What is the status of EDC queries and data quality?",
        "What is the AI predicted enrollment vs target gap?",
        "Where can I find Portfolio Health Score in Power BI?",
    ]
    return {
        "content": (
            f"CTI could not find an exact match for **'{raw_query}'**.\n\n"
            "Try asking about Enrollment, Retention, Week 12 Bottlenecks, SAEs, Treatment Arms, Visit Compliance, "
            "Site Risk, EDC Data Quality, Financials, AI Enrollment Forecast, or Power BI Navigation:"
        ),
        "sql": None,
        "results": None,
        "followups": suggestions,
    }


# =====================================================================
# 8. SCREEN 1: CLINICAL PORTAL LOGIN
# =====================================================================
if not st.session_state.authenticated:
    st.markdown(
        f"""
        <div style='text-align: center; padding: 28px 0 14px;'>
            <h1 style='color: #29B5E8; font-size: 32px; margin-bottom: 6px; font-weight: 700;'>
                🏥 CTI – Clinical Trial Intelligence AI Assistant
            </h1>
            <p style='color: #64748B; font-size: 16px;'>
                Conversational Analytics for <code>{REPORT_NAME}</code>
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _, col_m, _ = st.columns([1, 2, 1])
    with col_m:
        st.markdown("### CTI Clinical Operations Portal")
        st.session_state.user_role = st.selectbox(
            "Select Clinical Role:",
            ROLE_OPTIONS,
            index=ROLE_OPTIONS.index(st.session_state.user_role) if st.session_state.user_role in ROLE_OPTIONS else 0,
            key="login_role_select",
        )
        st.session_state.protocol_access = st.selectbox(
            "Protocol Scope Access:",
            PROTOCOL_SCOPE_OPTIONS,
            index=PROTOCOL_SCOPE_OPTIONS.index(st.session_state.protocol_access) if st.session_state.protocol_access in PROTOCOL_SCOPE_OPTIONS else 0,
            key="login_scope_select",
        )
        st.text_input("Investigator / User ID:", value="CRA-LEAD-8042", disabled=True, key="login_uid")
        st.text_input("Semantic Model:", value=REPORT_NAME, disabled=True, key="login_model")

        if st.button("🚀 Launch CTI Workspace", key="launch_cti_btn"):
            st.session_state.authenticated = True
            st.rerun()
    st.stop()


# =====================================================================
# 9. SIDEBAR CONTROLS (COMPACT 11PX / 14PX SCALE, ZERO OVERLAP)
# =====================================================================
with st.sidebar:
    st.markdown(
        f'<div class="cti-role-scope"><strong>Role:</strong> {html.escape(st.session_state.user_role)}<br>'
        f'<strong>Scope:</strong> 5 Active Protocols</div>'
        f'<div class="cti-sb-meta">CTI v{APP_VERSION} · {datetime.now().astimezone().strftime("%d %b %Y %I:%M %p")}</div>',
        unsafe_allow_html=True,
    )

    if st.button("Clear conversation", key="sb_clear"):
        start_new_conversation()

    st.radio("Select Data Source:", ["Database", "Document"], key="data_source")
    st.selectbox("Protocol Scope:", PROTOCOL_SCOPE_OPTIONS, key="protocol_access")
    st.selectbox("Select Clinical Service:", CLINICAL_SERVICES, key="selected_service")

    st.toggle("Debug", key="debug_mode")
    st.toggle("Use chat history", key="use_chat_history")

    with st.expander("Advanced options", expanded=False):
        st.selectbox("Select model:", MODELS, key="model_name")
        st.number_input("Context chunks (Top-K)", min_value=1, max_value=20, key="num_retrieved_chunks")
        st.number_input("Chat history window", min_value=1, max_value=50, key="num_chat_messages")

    with st.expander("Sample Questions", expanded=False):
        sample_questions = [
            "Give me an overall portfolio health summary",
            "How many patients are currently enrolled?",
            "What is the current patient retention rate?",
            "Which studies have the highest overdue visits?",
            "Show me the SAE summary.",
            "Where is the highest patient dropout occurring?",
            "Compare adverse events across treatment arms.",
            "What is the EDC data quality score and overdue queries?",
            "Show trial financials and AI enrollment forecast.",
            "Where can I find Overdue Queries in Power BI?",
        ]
        for sample in sample_questions:
            if st.button(sample, key=f"sidebar_sample_{abs(hash(sample))}"):
                st.session_state.query = sample
                st.session_state.show_greeting = False

    with st.expander("Submit Clinical Issue / Query", expanded=False):
        study_id = st.selectbox("Protocol Number", ACTIVE_PROTOCOLS, key="alert_study_id")
        site_name = st.text_input("Site / Hospital Center", value="Site 102 - Memorial Oncology", key="alert_site_name")
        issue_type = st.selectbox("Deviation Category", ["Adverse Event Expedited Filing", "Patient Missed Visit Window", "EDC Overdue Query", "Informed Consent Update"], key="alert_issue_type")
        issue_desc = st.text_area("Issue / Deviation Details", key="alert_issue_desc", height=68)
        if st.button("Submit Protocol Alert", key="submit_protocol_alert"):
            if not site_name.strip() or not issue_desc.strip():
                st.error("Please fill in all fields.")
            else:
                _, msg = submit_clinical_issue(study_id, site_name, issue_desc, issue_type)
                st.success(msg)

    with st.expander("History", expanded=False):
        user_questions = [m["content"] for m in st.session_state.chat_history if m["role"] == "user"][-8:][::-1]
        if not user_questions:
            st.caption("No questions yet.")
        else:
            for idx, question in enumerate(user_questions):
                if st.button(question, key=f"history_{idx}"):
                    st.session_state.query = question

    with st.expander("🖥️ Desktop App", expanded=False):
        if DESKTOP_PACKAGE_PATH.exists():
            st.download_button(
                "⬇️ Windows Desktop ZIP",
                data=DESKTOP_PACKAGE_PATH.read_bytes(),
                file_name="DiLytics_CTI_Desktop_Windows.zip",
                mime="application/zip",
                use_container_width=True,
                key="download_cti_desktop_package",
            )
            st.caption("Extract and run Launch_CTI_Desktop.vbs or build_windows.bat.")
        else:
            st.caption("Run Launch_CTI_Desktop.vbs to open the native app window.")


# =====================================================================
# 10. UNIFIED TOP BOX: SEMANTIC MODEL + ICON BUTTONS (⬇️ ✉️ 🔗 ℹ️) + LOGO
# =====================================================================
scoped_hdr_df, hdr_scope_label = get_scoped_studies("")
hdr_enr = int(scoped_hdr_df["Enrolled"].sum())
hdr_ret = (scoped_hdr_df["Retained"].sum() / max(1, hdr_enr)) * 100
hdr_cmp = (scoped_hdr_df["Completed Visits"].sum() / max(1, scoped_hdr_df["Scheduled Visits"].sum())) * 100

with st.container(border=True):
    top_cols = st.columns([6.6, 0.56, 0.48, 0.48, 0.48, 1.4], vertical_alignment="center")
    with top_cols[0]:
        st.markdown(
            f"""
            <div class="cti-header-marker cti-header-info">
                <h1>CTI – Clinical Trial Intelligence AI Assistant</h1>
                <p>
                    <strong>Semantic Model:</strong> <code>{REPORT_NAME}</code>
                    • <span class="ct-badge">24 Pages / 769 Visuals</span>
                    • <span class="cti-chip">{hdr_enr:,} Enrolled</span>
                    <span class="cti-chip">{hdr_ret:.1f}% Retention</span>
                    <span class="cti-chip">{hdr_cmp:.1f}% Visits</span>
                    • <span>v{APP_VERSION}</span>
                    • <span>{datetime.now().astimezone().strftime("%d %b %Y, %I:%M %p")}</span>
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with top_cols[1]:
        with st.popover("⬇️", use_container_width=True, help="Download conversation (TXT, CSV, PDF, DOCX)"):
            st.caption("Export conversation")
            transcript_text = get_conversation_export_text()
            st.download_button("📄 TXT", data=transcript_text, file_name="CTI_Conversation.txt", mime="text/plain", use_container_width=True, key="top_dl_txt")
            csv_bytes = pd.DataFrame([
                {"Role": m.get("role", ""), "Message": m.get("content", ""), "Query": m.get("query", ""), "Data Query": m.get("sql", "")}
                for m in st.session_state.chat_history
            ]).to_csv(index=False).encode("utf-8-sig")
            st.download_button("📊 CSV", data=csv_bytes, file_name="CTI_Conversation.csv", mime="text/csv", use_container_width=True, key="top_dl_csv")
            st.download_button("📕 PDF", data=build_conversation_pdf(), file_name="CTI_Conversation.pdf", mime="application/pdf", use_container_width=True, key="top_dl_pdf")
            st.download_button("📝 DOCX", data=build_conversation_docx(), file_name="CTI_Conversation.docx", mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document", use_container_width=True, key="top_dl_docx")

    with top_cols[2]:
        if st.button("✉️", use_container_width=True, key="top_email_btn", help="Email this conversation"):
            st.session_state.show_email_panel = not st.session_state.show_email_panel
            st.session_state.show_share_panel = False
            st.session_state.show_info_panel = False

    with top_cols[3]:
        if st.button("🔗", use_container_width=True, key="top_share_btn", help="Share conversation file"):
            st.session_state.show_share_panel = not st.session_state.show_share_panel
            st.session_state.show_email_panel = False
            st.session_state.show_info_panel = False

    with top_cols[4]:
        if st.button("ℹ️", use_container_width=True, key="top_info_btn", help="Prerequisites, Download, Share & Desktop Guide"):
            st.session_state.show_info_panel = not st.session_state.show_info_panel
            st.session_state.show_email_panel = False
            st.session_state.show_share_panel = False

    with top_cols[5]:
        if LOGO_PATH.exists():
            _logo_b64 = base64.b64encode(LOGO_PATH.read_bytes()).decode("ascii")
            st.markdown(
                f'<div class="top-logo-wrap"><img src="data:image/webp;base64,{_logo_b64}" alt="DiLytics Logo"></div>',
                unsafe_allow_html=True,
            )
        else:
            st.markdown('<div class="top-logo-wrap"><strong>DiLytics</strong></div>', unsafe_allow_html=True)

# CTI WORKSPACE Card Directly Below Semantic Model Header
st.markdown(
    f"""
    <div class="cti-workspace-strip">
        <div class="ws-head">
            <span class="ws-title">CTI WORKSPACE · {html.escape(hdr_scope_label)}</span>
            <span class="ws-items">
                <span class="ws-dot">●</span> 5 active protocols &nbsp;
                <span class="ws-dot">●</span> 6 clinical intelligence services &nbsp;
                <span class="ws-dot">●</span> 11 metadata &amp; data docs &nbsp;
                <span class="ws-dot">●</span> Power BI semantic model &nbsp;
                <span style="color:#D9E8F0;">| DiLytics · Clinical Intelligence</span>
            </span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

# Top-Anchored Action Panels (Email, Share, Info / Prerequisites)
if st.session_state.show_email_panel:
    with st.container(border=True):
        ec1, ec2 = st.columns([5, 1], vertical_alignment="bottom")
        recipient = ec1.text_input("Team member email address(es)", placeholder="colleague@company.com; manager@company.com", key="cti_email_recipients")
        if ec2.button("Close", key="close_email_panel", use_container_width=True):
            st.session_state.show_email_panel = False
            st.rerun()
        email_subject = quote("CTI conversation – review and collaboration")
        email_body = quote("Hi Team,\n\nPlease review the CTI conversation below:\n\n" + get_conversation_export_text()[:1800] + "\n\nRegards")
        if recipient.strip():
            mailto_url = f"mailto:{quote(recipient.strip(), safe='@,;')}?subject={email_subject}&body={email_body}"
            st.link_button("Open email draft", mailto_url, use_container_width=True)
        else:
            st.info("Enter one or more team email addresses to prepare the email.")

if st.session_state.show_share_panel:
    with st.container(border=True):
        sc1, sc2, sc3 = st.columns([2, 2, 1], vertical_alignment="center")
        sc1.download_button("🌐 Download shareable HTML", data=build_share_html().encode("utf-8"), file_name="CTI_Team_Conversation.html", mime="text/html", use_container_width=True, key="cti_share_html_top")
        sc2.download_button("📑 Download Markdown Brief", data=get_conversation_export_text().encode("utf-8"), file_name="CTI_Team_Brief.md", mime="text/markdown", use_container_width=True, key="cti_share_md_top")
        if sc3.button("Close", key="close_share_panel", use_container_width=True):
            st.session_state.show_share_panel = False
            st.rerun()

if st.session_state.show_info_panel:
    with st.container(border=True):
        ic_hdr, ic_close = st.columns([6, 1], vertical_alignment="center")
        ic_hdr.markdown("**ℹ️ CTI Chatbot Guide — Prerequisites, Exporting, Sharing & Desktop App**")
        if ic_close.button("Close", key="close_info_panel", use_container_width=True):
            st.session_state.show_info_panel = False
            st.rerun()

        info_tab1, info_tab2, info_tab3 = st.tabs([
            "1. Prerequisites & Setup",
            "2. Download, Email & Share",
            "3. Desktop App & Documents",
        ])
        with info_tab1:
            st.markdown(
                """
- **No external credentials needed:** The chatbot connects automatically to the bundled Power BI metadata catalog (`cti_metadata_catalog.db`: 24 pages, 769 visuals, 25 KPIs) and 11 clinical & metadata documents.
- **Python Environment (for local/desktop run):** Python 3.11+ (tested on Python 3.13) with `streamlit`, `pandas`, `plotly`, and `PyMuPDF` installed. No extra install is needed for TXT, CSV, PDF, DOCX, or HTML exports.
- **Data Source Modes (in Sidebar):**
  - **Database:** Structured clinical & operational metrics, DAX/SQL previews, interactive charts, and Power BI page/visual lookup.
  - **Document:** Searches across all 11 generated metadata & clinical intelligence documents and 25 KPI cards.
                """
            )
        with info_tab2:
            st.markdown(
                """
- **⬇️ Download Files:** Click the **`⬇️`** icon in the top header box to export your full chat transcript, queries, and result tables as **TXT**, **CSV**, **PDF**, or **DOCX** (works with zero extra packages).
- **✉️ Email Conversation:** Click the **`✉️`** icon, enter colleague email address(es) separated by `;`, and click **Open email draft** to launch your mail client with the summary pre-filled.
- **🔗 Share Files:** Click the **`🔗`** icon to download a portable **Shareable HTML** or **Markdown Brief** file you can upload to Teams, SharePoint, or email.
                """
            )
        with info_tab3:
            st.markdown(
                """
- **Option A — Instant Windows Desktop Launch (No Build Needed):** Open the `CTI_Clinical_Intelligence_App` folder and double-click **`Launch_CTI_Desktop.vbs`** (silent window) or **`Launch_CTI_Desktop.bat`**. It starts the local server and opens CTI in a dedicated desktop app window.
- **Option B — Standalone `.EXE` Package:** Expand **🖥️ Desktop App** in the sidebar and click **⬇️ Windows Desktop ZIP**, extract it, and run **`Launch_CTI_Desktop.vbs`** immediately or run **`build_windows.bat`** to compile `DiLytics CTI Desktop.exe`.
- **Browse Generated Documents & KPI Catalog:** Use the preview below or switch **Select Data Source** to **Document** in the sidebar.
                """
            )
            if DOCS_DIR.exists():
                doc_files = sorted(DOCS_DIR.glob("*.md"))
                if doc_files:
                    doc_map = {p.name: p for p in doc_files}
                    selected_name = st.selectbox("Preview or Download a Knowledge Document:", list(doc_map.keys()), key="info_doc_select")
                    selected_doc = doc_map[selected_name]
                    st.download_button(f"⬇️ Download {selected_doc.name}", data=selected_doc.read_bytes(), file_name=selected_doc.name, mime="text/markdown", key="info_doc_dl")


# =====================================================================
# 11. MAIN CHAT WORKSPACE (COMPACT ZERO-SCROLL INITIAL FIT)
# =====================================================================
if True:
    # Compact Zero-Scroll Home View when transcript is empty
    if not st.session_state.chat_history and not st.session_state.query:
        tot_enr = int(scoped_hdr_df["Enrolled"].sum())
        tot_wdr = int(scoped_hdr_df["Withdrawn"].sum())
        tot_sae = int(scoped_hdr_df["Serious SAEs"].sum())
        tot_ae = int(scoped_hdr_df["Total AEs"].sum())
        tot_ovd = int(scoped_hdr_df["Overdue Visits"].sum())
        avg_health = round(float(scoped_hdr_df["Health Score"].mean()), 1)
        tot_open_q = int(scoped_hdr_df["Open EDC Queries"].sum())

        # Compact 4-KPI Strip
        k1, k2, k3, k4 = st.columns(4)
        k1.markdown(f'<div class="cti-kpi-strip"><div class="k-lbl">Patient Retention</div><div class="k-val">{hdr_ret:.1f}%</div><div class="k-sub">{tot_enr:,} Enrolled · {tot_wdr:,} Withdrawn</div></div>', unsafe_allow_html=True)
        k2.markdown(f'<div class="cti-kpi-strip" style="border-top-color:#D71920;"><div class="k-lbl">Safety & SAEs</div><div class="k-val">{tot_sae} SAEs</div><div class="k-sub">{tot_ae} Total AEs · 23.2% Related</div></div>', unsafe_allow_html=True)
        k3.markdown(f'<div class="cti-kpi-strip" style="border-top-color:#29B5E8;"><div class="k-lbl">Visit Compliance</div><div class="k-val">{hdr_cmp:.1f}%</div><div class="k-sub">{tot_ovd} Overdue · 7 Sites at Risk</div></div>', unsafe_allow_html=True)
        k4.markdown(f'<div class="cti-kpi-strip" style="border-top-color:#17324D;"><div class="k-lbl">Portfolio Health</div><div class="k-val">{avg_health} / 100</div><div class="k-sub">{tot_open_q} Open Queries · 94.2% Reg</div></div>', unsafe_allow_html=True)

        # 2 Compact Rows of 4 Quick Clinical Insights (Total fits cleanly on 1 screen!)
        q_prompts = [
            ("📊 Portfolio Health", "Give me an overall portfolio health summary"),
            ("👥 Enrollment & Retention", "How many patients are enrolled and what is the retention rate?"),
            ("🚪 Week 12 Bottleneck", "Where is the patient dropout bottleneck occurring?"),
            ("🛡️ Safety & SAEs", "Show me the SAE summary and adverse events by severity"),
            ("💊 Treatment Arms", "Compare adverse events across treatment arms"),
            ("⏱️ Overdue Visits & Sites", "Which studies and sites have the highest overdue visits and risk?"),
            ("🧪 EDC Data Quality", "What is the EDC data quality score and overdue queries status?"),
            ("💰 Budget & AI Forecast", "Show trial financials budget variance and AI enrollment forecast"),
        ]
        r1 = st.columns(4)
        for col, (lbl, p_txt) in zip(r1, q_prompts[:4]):
            if col.button(lbl, key=f"quick_{lbl}", use_container_width=True):
                st.session_state.query = p_txt
        r2 = st.columns(4)
        for col, (lbl, p_txt) in zip(r2, q_prompts[4:]):
            if col.button(lbl, key=f"quick_{lbl}", use_container_width=True):
                st.session_state.query = p_txt

    # Render Older Messages in Expander
    older_messages = st.session_state.chat_history[:-6]
    if older_messages:
        with st.expander(f"Earlier conversation ({len(older_messages)} messages)", expanded=False):
            for old_message in older_messages:
                with st.chat_message(old_message["role"]):
                    st.markdown(old_message["content"], unsafe_allow_html=True)

    # Render Latest Exchanges
    recent_msgs = st.session_state.chat_history[-6:]
    for msg_idx, message in enumerate(recent_msgs):
        with st.chat_message(message["role"]):
            st.markdown(message["content"], unsafe_allow_html=True)
            if message["role"] == "assistant":
                if message.get("sql"):
                    with st.expander("View CTI Data Query (DAX / SQL)", expanded=st.session_state.debug_mode):
                        st.code(message["sql"], language="sql")
                if message.get("doc_hits"):
                    with st.expander(f"Retrieved Document Evidence ({len(message['doc_hits'])} chunks)", expanded=False):
                        for h in message["doc_hits"]:
                            st.markdown(f"**{h['source']} — {h['section']}** (Relevance: `{h['score']}`)")
                            st.caption(h["text"][:550])
                result_df = message.get("results")
                if isinstance(result_df, pd.DataFrame) and not result_df.empty:
                    display_results_side_by_side(
                        result_df,
                        prefix=f"history_chart_{msg_idx}_{abs(hash(message['content'])) % 100000}",
                        query=message.get("query", ""),
                    )
                if msg_idx == len(recent_msgs) - 1 and message.get("followups"):
                    f_cols = st.columns(min(3, len(message["followups"])))
                    for fc, fq in zip(f_cols, message["followups"][:3]):
                        if fc.button(fq, key=f"followup_{len(st.session_state.chat_history)}_{abs(hash(fq))}", use_container_width=True):
                            st.session_state.query = fq
                            st.rerun()

    # Chat Input
    chat_input_query = st.chat_input(
        "Ask your clinical trial question (e.g. 'Retention rate?', 'Show SAE summary', 'EDC queries?', 'AI forecast?')..."
    )
    if chat_input_query:
        st.session_state.query = chat_input_query

    if st.session_state.query:
        raw_q = st.session_state.query.strip()
        st.session_state.query = None
        if raw_q.lower().startswith("no of "):
            raw_q = "number of " + raw_q[6:]

        effective_q = raw_q
        if raw_q.isdigit() and st.session_state.last_suggestions:
            idx_num = int(raw_q) - 1
            if 0 <= idx_num < len(st.session_state.last_suggestions):
                effective_q = st.session_state.last_suggestions[idx_num]

        st.session_state.chat_history.append({"role": "user", "content": raw_q})
        st.session_state.messages.append({"role": "user", "content": raw_q})

        with st.spinner("Analyzing Power BI Semantic Model & Generating Clinical Insights..."):
            ans = generate_cti_answer(effective_q)
            assistant_msg = {
                "role": "assistant",
                "content": ans["content"],
                "sql": ans.get("sql"),
                "results": ans.get("results"),
                "doc_hits": ans.get("doc_hits"),
                "followups": ans.get("followups", []),
                "query": effective_q,
            }
            st.session_state.chat_history.append(assistant_msg)
            st.session_state.messages.append(assistant_msg)
            if ans.get("followups"):
                st.session_state.last_suggestions = ans["followups"]
            st.session_state.current_query = effective_q
            st.session_state.current_results = ans.get("results")
            st.session_state.current_sql = ans.get("sql")
        st.rerun()
