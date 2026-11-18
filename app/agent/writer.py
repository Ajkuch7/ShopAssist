"""Fact-grounded response writing with deterministic templates."""

from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage


def write_reply(goal: str, facts: Any, fallback: str, llm: Any = None) -> str:
	if llm is None:
		return fallback
	try:
		response = llm.invoke([SystemMessage(content=f"Write at most three short sentences for this goal: {goal}. Use only these tool facts: {facts}. Never invent IDs, amounts, dates, fees, or timelines."), HumanMessage(content=goal)])
		text = str(response.content).strip()
		return text if text else fallback
	except Exception:
		return fallback


__all__ = ["write_reply"]