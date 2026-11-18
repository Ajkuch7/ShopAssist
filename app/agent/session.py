"""Small in-memory conversation sessions shared by the hybrid agent."""

from copy import deepcopy
from typing import Any


def new_session(session_id: str, customer_id: int) -> dict[str, Any]:
	return {"session_id": session_id, "customer_id": customer_id, "focus_order_id": None, "active_flow": None, "current_step": "greeting", "collected": {}, "pending_confirmation": None, "history": [], "failures": 0, "last_check_in_asked": False}


class SessionStore:
	def __init__(self) -> None:
		self._sessions: dict[str, dict[str, Any]] = {}

	def get(self, session_id: str, customer_id: int) -> dict[str, Any]:
		return deepcopy(self._sessions.setdefault(session_id, new_session(session_id, customer_id)))

	def save(self, state: dict[str, Any]) -> None:
		state["history"] = list(state.get("history", []))[-10:]
		self._sessions[state["session_id"]] = deepcopy(state)

	def reset(self, session_id: str) -> None:
		self._sessions.pop(session_id, None)


__all__ = ["SessionStore", "new_session"]