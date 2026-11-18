"""Intent routing decisions kept separate from flow execution."""

from dataclasses import dataclass
from typing import Any

from app.agent.interpreter import Interpretation
from app.agent.parser import ParsedInput


@dataclass(frozen=True)
class DispatchDecision:
	kind: str
	intent: str
	entities: dict[str, Any]


def dispatch(parsed: ParsedInput, interpreted: Interpretation, current_step: str | None) -> DispatchDecision:
	if parsed.understood:
		return DispatchDecision("current_step", parsed.intent or "unclear", parsed.entities)
	if interpreted.intent == "unclear":
		return DispatchDecision("unclear", "unclear", {})
	if current_step and interpreted.intent in {"policy_question", "greeting", "account_info", "warranty"}:
		return DispatchDecision("side_question", interpreted.intent, interpreted.entities)
	return DispatchDecision("new_topic", interpreted.intent, interpreted.entities)


__all__ = ["DispatchDecision", "dispatch"]