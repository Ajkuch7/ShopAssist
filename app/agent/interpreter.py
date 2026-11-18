"""Strict internal LLM interpretation for text the deterministic parser misses."""

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from langchain_core.messages import HumanMessage, SystemMessage


Intent = Literal["track", "cancel", "return_refund", "exchange", "damaged", "wrong_item", "missing_item", "payment_issue", "change_address", "product_help", "compare_products", "coupon", "account_info", "warranty", "policy_question", "feedback", "greeting", "thanks", "goodbye", "human_request", "off_topic", "unclear"]


class Interpretation(BaseModel):
	model_config = ConfigDict(extra="forbid")
	intent: Intent = "unclear"
	entities: dict[str, Any] = Field(default_factory=dict)
	confidence: float = Field(default=0, ge=0, le=1)


def interpret(message: str, llm: Any = None) -> Interpretation:
	if llm is None:
		return Interpretation()
	try:
		response = llm.invoke([
			SystemMessage(content="Return JSON only matching {intent, entities, confidence}. Unknown or ambiguous requests must use intent unclear and confidence 0. Allowed intents: track, cancel, return_refund, exchange, damaged, wrong_item, missing_item, payment_issue, change_address, product_help, compare_products, coupon, account_info, warranty, policy_question, feedback, greeting, thanks, goodbye, human_request, off_topic, unclear."),
			HumanMessage(content=message),
		])
		payload = json.loads(str(response.content))
		result = Interpretation.model_validate(payload)
		return result if result.confidence >= 0.65 else Interpretation()
	except (ValueError, TypeError, ValidationError, json.JSONDecodeError):
		return Interpretation()


__all__ = ["Interpretation", "interpret"]