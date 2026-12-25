# Power BI Local Chatbot (Closed PBIX + Free AI Providers)

A FastAPI + HTML/CSS/JS web app that reads closed Power BI (`.pbix`) files directly using `pbixray` and Pandas, and answers plain-English questions with both numeric tables and interactive Chart.js visuals. No database and no Power BI Desktop window required.

## Features

- **Closed `.pbix` Support:** Extracts Import-mode tables, relationships, and DAX measure definitions locally with `pbixray` (and filters out hidden `LocalDateTable_*` / `DateTableTemplate_*` tables).
- **Multiple AI Providers:** Supports **Groq** (free tier, no card), **OpenRouter** (`:free` models), **Google Gemini** (free tier), and **Local Ollama** (100% offline, no API key).
- **Privacy Modes:**
  - **Schema-only (default):** Only table names, column names, relationships, and DAX measure formulas go to the LLM; numbers stay on the server.
  - **Full summary:** Sends a compact result preview (up to 30 rows) back to the LLM to write a plain-English summary.
- **`Numbers` | `Graph` Toggle:** Multi-row results show a toggle between the data table (CSV download) and an interactive Chart.js graph (switch Bar, Line, Area, Pie, Scatter, and download PNG).
- **Chat History, Edit & Regenerate:** Persistent local chat sessions (`.chat_sessions.json`), inline question editing, `Regenerate`, and clickable follow-up question chips.
- **AI Data Dictionary Export (`.xlsx`):** Type `"generate data dictionary"` in chat or click **Data Dictionary (.xlsx)** in the user menu to build a formatted 5-sheet Excel workbook (`Model Summary`, `Tables`, `Columns`, `Measures`, `Relationships`) with AI descriptions, source table/column mapping, and session caching.
- **Pins & Report Export:** Pin answers/charts to **Pins** and export chats or pinned items as standalone HTML reports.
- **Power BI Service / Fabric Support:** Connect directly to published Power BI Semantic Models (without uploading `.pbix` files) using Microsoft Entra ID Service Principal credentials (`PBI_TENANT_ID`, `PBI_CLIENT_ID`, `PBI_CLIENT_SECRET`) and live DAX queries via `executeQueries`.
- **Per-User Sessions & Logins:** Supports `APP_USERS` (`alice:pass1,bob:pass2`) or `APP_PASSWORD`. Each signed-in user starts with a blank isolated workspace and wipes their session data on **Logout**.
- **Optional Password Lock:** Set `APP_USERS` or `APP_PASSWORD` in `.env` or Render environment variables to require login when sharing publicly.

## Project Structure (Which File Has What)

| File | Purpose |
| :--- | :--- |
| `server.py` | FastAPI backend, REST API endpoints (`/api/chat`, `/api/pbix/...`, `/api/chats/...`, `/api/auth/...`), safe JSON serialization, chart config resolution, and `APP_PASSWORD` / cloud-mode guards. |
| `data_dictionary.py` | Generates the 5-sheet styled Excel (`.xlsx`) Data Dictionary with configurable code defaults, batched AI descriptions, fallback, and session caching. |
| `pbi_service.py` | Microsoft Entra ID token client, Power BI / Fabric workspace & semantic model discovery, schema extraction (Fabric TMSL + Admin Scanner fallback), and live DAX query execution via `executeQueries`. |
| `pbix_loader.py` | Opens `.pbix` files with `pbixray` (or builds a model wrapper from Power BI Service), filters hidden auto-date tables, and builds schema prompts. |
| `gemini_analyst.py` | Multi-provider LLM planner (`QueryPlan`, `ChartSpec`, `follow_ups`), AST safety validator (`validate_safe_code`), sandboxed local Pandas execution, and single-retry error repair. |
| `settings_store.py` | Reads and saves provider API keys in `.env` (masked in API responses) and UI preferences in `.app_settings.json`. |
| `chat_store.py` | Saves and manages local chat threads and message-edit truncation in `.chat_sessions.json`. |
| `static/index.html` | Main web UI layout, Settings modal (Sections 1 to 4), Pinned Insights modal, and optional Team Sign In modal. |
| `static/styles.css` | Neubrutalism light and dark mode styling. |
| `static/app.js` | Frontend chat logic, Chart.js rendering, `Numbers` / `Graph` toggle, follow-up chips, inline editing, Pins, and HTML report export. |
| `launch_chatbot.vbs` | Silent Windows double-click launcher (runs `.venv\Scripts\pythonw.exe server.py` without a PowerShell window and auto-restarts stale code). |
| `start_chatbot.bat` | Alternative Windows batch launcher. |
| `render.yaml` | Render deployment blueprint (`uvicorn server:app --host 0.0.0.0 --port $PORT`). |
| `requirements.txt` | Python dependencies. |
| `.env.example` | Template for API keys and optional `APP_PASSWORD`. |
| `tests/test_app.py` | Unit and FastAPI `TestClient` tests. |
| `app.py` | Legacy Streamlit prototype (kept for reference; not used by the FastAPI web app). |

## Quick Start on Windows (Local)

1. Create a virtual environment and install packages:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. Double-click `launch_chatbot.vbs` (or run `.\.venv\Scripts\python.exe server.py`).
3. Open `http://127.0.0.1:8000`, click **Settings**, enter your free API key (for example Groq) or pick **Local Ollama**, and load your `.pbix` file.

## Setup Using Antigravity

Teammates can paste this prompt into Antigravity:

```text
Clone https://github.com/leelasaikirann/chat-bot.git into a local folder, create a Python .venv, install requirements.txt, run the unit tests in tests/test_app.py, and launch the chatbot.
```

## Deploy to Render (Permanent `https://` Link)

1. Push this repository to GitHub (`.gitignore` excludes `.env`, `.venv/`, `.chat_sessions.json`, `backups/`, and `*.pbix`).
2. In Render (`https://dashboard.render.com`), click **New +** > **Web Service** (or **Blueprint** using `render.yaml`) and connect your repo:
   - **Runtime:** `Python 3`
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn server:app --host 0.0.0.0 --port $PORT`
   - **Instance Type:** `Free`
3. Under **Environment Variables**, set:
   - `PYTHON_VERSION` = `3.12.8`
   - `CLOUD_MODE` = `true`
   - `GROQ_API_KEY` = your `gsk_...` key (and/or `GEMINI_API_KEY`, `OPENROUTER_API_KEY`)
   - `APP_USERS` = per-user logins in `kiran:pass1,anita:pass2` format (or `APP_PASSWORD` for a single shared password)
   - `PBI_TENANT_ID`, `PBI_CLIENT_ID`, `PBI_CLIENT_SECRET` = optional Azure App Registration (Service Principal) credentials to query published Power BI / Fabric Semantic Models directly without uploading `.pbix` files
4. Open the generated `https://...onrender.com` URL, sign in, and upload a `.pbix` file (under 20 MB, with **Low memory mode** checked) via **Settings > Browse / Drop**.

## Run Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
