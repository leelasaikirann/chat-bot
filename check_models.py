"""Quick CLI helper to list models available for your Groq, Gemini, or OpenRouter API keys."""

from __future__ import annotations

import os

import requests
from dotenv import load_dotenv
from google import genai

load_dotenv()


def check_groq(api_key: str) -> None:
    print("\n--- GROQ MODELS ---")
    resp = requests.get(
        "https://api.groq.com/openai/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=15,
    )
    if not resp.ok:
        print(f"Error {resp.status_code}: {resp.text}")
        return
    models = sorted(resp.json().get("data", []), key=lambda m: m.get("id", ""))
    for m in models:
        mid = m.get("id", "")
        ctx = m.get("context_window", "?")
        print(f"- {mid}  (context_window: {ctx})")


def check_gemini(api_key: str) -> None:
    print("\n--- GEMINI MODELS ---")
    try:
        client = genai.Client(api_key=api_key)
        for m in client.models.list():
            name = (getattr(m, "name", "") or "").removeprefix("models/")
            actions = (
                getattr(m, "supported_actions", None)
                or getattr(m, "supported_generation_methods", None)
                or []
            )
            if "gemini" in name.lower() and (
                not actions or any("generateContent" in a for a in actions)
            ):
                in_lim = getattr(m, "input_token_limit", "?")
                print(f"- {name}  (input_limit: {in_lim})")
    except Exception as exc:
        print(f"Error: {exc}")


def check_openrouter(api_key: str) -> None:
    print("\n--- OPENROUTER FREE MODELS ---")
    resp = requests.get(
        "https://openrouter.ai/api/v1/models",
        headers={"Authorization": f"Bearer {api_key}"},
        timeout=15,
    )
    if not resp.ok:
        print(f"Error {resp.status_code}: {resp.text}")
        return
    for m in resp.json().get("data", []):
        mid = m.get("id", "")
        if mid == "openrouter/free" or mid.endswith(":free"):
            print(f"- {mid}  (context: {m.get('context_length', '?')})")


def main() -> None:
    key = input("Paste an API key (or press Enter to read .env keys): ").strip()
    if key:
        if key.startswith("gsk_"):
            check_groq(key)
        elif key.startswith("sk-or-"):
            check_openrouter(key)
        else:
            check_gemini(key)
        return

    found = False
    if os.getenv("GROQ_API_KEY"):
        found = True
        check_groq(os.getenv("GROQ_API_KEY", "").strip())
    if os.getenv("GEMINI_API_KEY"):
        found = True
        check_gemini(os.getenv("GEMINI_API_KEY", "").strip())
    if os.getenv("OPENROUTER_API_KEY"):
        found = True
        check_openrouter(os.getenv("OPENROUTER_API_KEY", "").strip())
    if not found:
        print("No API keys found in .env and no key pasted.")


if __name__ == "__main__":
    main()
