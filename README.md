# Power BI Local Chatbot (Closed PBIX + Gemini)

A local web app that reads closed `.pbix` files directly using `pbixray` and Pandas, and uses the Gemini API to turn your plain-English questions into local Pandas queries. No database, no Power BI Service, and no Power BI Desktop window required.

## Quick Start (No PowerShell needed)

1. Double-click `launch_chatbot.vbs` (or `start_chatbot.bat`).
2. Your browser will open `http://127.0.0.1:8000`.
3. Paste your Gemini API key once and click **Save & Connect**. It is saved locally in `.env` so you will not be asked again.
4. Load your `.pbix` file (drag and drop, browse, or paste a local file path) and ask questions.
5. Click **Stop App** in the top-right bar whenever you want to shut down the background server.

## Privacy Modes

- **Schema-only (default):** Only table names, column names, relationships, and DAX measure formulas are sent to Gemini. All numbers stay on your PC.
- **Full summary:** Also sends the aggregated query result back to Gemini to write a plain-English summary.

## Optional Manual Start

```powershell
.\.venv\Scripts\python.exe server.py
```
