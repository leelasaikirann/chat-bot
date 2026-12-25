"""Persistent local JSON storage for chat sessions and edit/truncate operations."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

BASE_DIR = Path(__file__).resolve().parent
CHAT_SESSIONS_FILE = BASE_DIR / ".chat_sessions.json"
MAX_SESSIONS = 50


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _make_title(first_question: str) -> str:
    cleaned = " ".join(first_question.strip().split())
    if not cleaned:
        return "New Chat"
    return cleaned if len(cleaned) <= 48 else f"{cleaned[:45]}..."


class ChatStore:
    """Manages saved chat threads in a local JSON file."""

    def __init__(self, file_path: Optional[Path] = CHAT_SESSIONS_FILE) -> None:
        self.file_path = file_path
        self.sessions: List[Dict[str, Any]] = []
        self.active_chat_id: str = ""
        self._load()

    def _load(self) -> None:
        if self.file_path is not None and self.file_path.exists():
            try:
                data = json.loads(self.file_path.read_text(encoding="utf-8"))
                self.sessions = list(data.get("sessions", []))
                self.active_chat_id = str(data.get("active_chat_id", ""))
            except Exception:
                self.sessions = []
                self.active_chat_id = ""

        if not self.sessions:
            self.create_session(save=False)
        elif not any(s.get("id") == self.active_chat_id for s in self.sessions):
            self.active_chat_id = self.sessions[0]["id"]

    def _save(self) -> None:
        self.sessions = self.sessions[:MAX_SESSIONS]
        if self.file_path is None:
            return
        payload = {
            "active_chat_id": self.active_chat_id,
            "sessions": self.sessions,
        }
        self.file_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    def get_session(self, chat_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        target_id = chat_id or self.active_chat_id
        for session in self.sessions:
            if session.get("id") == target_id:
                return session
        return None

    def get_active_session(self) -> Dict[str, Any]:
        session = self.get_session(self.active_chat_id)
        if session is None:
            session = self.create_session(save=True)
        return session

    def create_session(self, pbix_file: str = "", save: bool = True) -> Dict[str, Any]:
        # Reuse existing empty active session instead of cluttering history with blanks.
        current = self.get_session(self.active_chat_id)
        if current is not None and len(current.get("messages", [])) == 0:
            if pbix_file:
                current["pbix_file"] = pbix_file
            if save:
                self._save()
            return current

        session = {
            "id": uuid.uuid4().hex[:12],
            "title": "New Chat",
            "pbix_file": pbix_file,
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
            "messages": [],
        }
        self.sessions.insert(0, session)
        self.active_chat_id = session["id"]
        if save:
            self._save()
        return session

    def select_session(self, chat_id: str) -> Optional[Dict[str, Any]]:
        session = self.get_session(chat_id)
        if session is None:
            return None
        self.active_chat_id = chat_id
        self._save()
        return session

    def delete_session(self, chat_id: str) -> Dict[str, Any]:
        self.sessions = [s for s in self.sessions if s.get("id") != chat_id]
        if not self.sessions:
            return self.create_session(save=True)
        if self.active_chat_id == chat_id:
            self.active_chat_id = self.sessions[0]["id"]
        self._save()
        return self.get_active_session()

    def clear_active_session(self) -> Dict[str, Any]:
        session = self.get_active_session()
        session["messages"] = []
        session["title"] = "New Chat"
        session["updated_at"] = _now_iso()
        self._save()
        return session

    def truncate_active_from(self, message_index: int) -> None:
        session = self.get_active_session()
        if message_index < 0:
            message_index = 0
        session["messages"] = session["messages"][:message_index]
        if not session["messages"]:
            session["title"] = "New Chat"
        session["updated_at"] = _now_iso()
        self._save()

    def append_turn(
        self,
        question: str,
        assistant_payload: Dict[str, Any],
        pbix_file: str = "",
    ) -> int:
        """Append a user+assistant turn to the active session and return user message index."""
        session = self.get_active_session()
        messages = session.setdefault("messages", [])
        user_index = len(messages)

        if user_index == 0 or session.get("title") == "New Chat":
            session["title"] = _make_title(question)
        if pbix_file:
            session["pbix_file"] = pbix_file

        messages.append({"role": "user", "content": question})
        messages.append(
            {
                "role": "assistant",
                "content": assistant_payload.get("answer_text", ""),
                "python_code": assistant_payload.get("python_code", ""),
                "query_language": assistant_payload.get("query_language", "python"),
                "result": assistant_payload.get("result"),
                "default_view": assistant_payload.get("default_view", "numbers"),
                "follow_ups": assistant_payload.get("follow_ups", []),
                "used_provider": assistant_payload.get("used_provider", ""),
                "used_model": assistant_payload.get("used_model", ""),
                "fallback_note": assistant_payload.get("fallback_note", ""),
                "dictionary_job_id": assistant_payload.get("dictionary_job_id", ""),
                "error": assistant_payload.get("error"),
            }
        )
        session["updated_at"] = _now_iso()

        # Move updated session to the top of the list.
        self.sessions = [session] + [s for s in self.sessions if s["id"] != session["id"]]
        self._save()
        return user_index

    def list_summaries(self) -> List[Dict[str, Any]]:
        summaries = []
        for s in self.sessions:
            summaries.append(
                {
                    "id": s["id"],
                    "title": s.get("title", "New Chat"),
                    "pbix_file": s.get("pbix_file", ""),
                    "updated_at": s.get("updated_at", ""),
                    "message_count": len(s.get("messages", [])),
                }
            )
        return summaries

    def get_llm_history(self, chat_id: Optional[str] = None) -> List[Dict[str, str]]:
        session = self.get_session(chat_id)
        if not session:
            return []
        history: List[Dict[str, str]] = []
        for msg in session.get("messages", []):
            entry = {
                "role": msg.get("role", "user"),
                "content": msg.get("content", ""),
            }
            if msg.get("python_code"):
                entry["code"] = msg["python_code"]
            history.append(entry)
        return history
