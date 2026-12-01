"""Deterministic-first understanding for customer support messages."""

import json
import re
from difflib import get_close_matches
from typing import Any, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, ConfigDict, Field, ValidationError


Intent = Literal[
    "complaint", "return", "refund", "replace", "exchange", "cancel", "track",
    "change_address", "product_question", "warranty", "payment", "other_order",
    "greeting", "thanks", "answer_to_pending", "goodbye", "human_request", "unclear",
]
ReasonCode = Literal[
    "damaged", "defective", "wrong_item", "not_as_described", "size_fit",
    "changed_mind", "late_delivery", "other",
]
Want = Literal["refund", "replacement", "exchange", "nothing_yet"]
Mood = Literal["neutral", "upset", "angry", "happy"]


class Understanding(BaseModel):
    """Internal interpretation; never render this object directly."""

    model_config = ConfigDict(extra="forbid")
    intent: Intent = "unclear"
    reason_code: ReasonCode | None = None
    wants: Want | None = None
    mood: Mood = "neutral"
    summary: str = ""
    confidence: float = Field(default=0, ge=0, le=1)


_REASON_ALIASES = {
    "damaged": ("damaged", "damge", "damged", "dammaged", "physical damage"),
    "defective": ("defective", "broken", "brokn", "not working", "not wrking", "doesnt work", "doesn't work", "kharab", "bekar"),
    "wrong_item": ("wrong item", "wrong product", "sent the wrong"),
    "not_as_described": ("not as described", "bad quality", "poor quality", "different than described"),
    "size_fit": ("doesnt fit", "doesn't fit", "too small", "too smal", "too large", "size is wrong", "size wrong", "fit"),
    "changed_mind": ("changed my mind", "change my mind", "dont want", "don't want", "wapas karna hai"),
    "late_delivery": ("late delivery", "late", "delayed"),
}
_REASON_WORDS = tuple(alias for aliases in _REASON_ALIASES.values() for alias in aliases)


def _fuzzy_reason(text: str) -> str | None:
    normalized = " ".join(text.lower().split())
    for code, aliases in _REASON_ALIASES.items():
        if any(alias in normalized for alias in aliases):
            return code
    words = re.findall(r"[a-z]+", normalized)
    for word in words:
        match = get_close_matches(word, _REASON_WORDS, n=1, cutoff=0.78)
        if match:
            for code, aliases in _REASON_ALIASES.items():
                if match[0] in aliases:
                    return code
    return None


def _understand_fast(message: str) -> Understanding:
    text = " ".join(message.strip().lower().split())
    if not text:
        return Understanding(summary="The customer sent an empty message.")
    if any(phrase in text for phrase in (
        "change address", "change my address", "change the address",
        "change delivery", "change my delivery address", "update address",
        "update my address", "update the address", "different address",
        "new delivery address",
    )):
        return Understanding(intent="change_address", summary="The customer wants to update a delivery address.", confidence=0.95)
    if any(phrase in text for phrase in (
        "track", "tracking", "where is my order", "where's my order",
        "delivery come", "delivery will come", "delivery arrive", "delivery date", "delivery status",
        "order status", "expected delivery", "when will my order", "when will my delivery", "when my delivery",
        "when will it arrive", "when will it come", "when is my delivery", "eta",
    )):
        return Understanding(intent="track", summary="The customer is asking about order delivery or tracking.", confidence=0.95)
    if text in {"cancel", "cancel it"} or any(phrase in text for phrase in ("cancel order", "cancel my order", "cancel this order")):
        return Understanding(intent="cancel", summary="The customer wants to cancel an order.", confidence=0.95)
    reason = _fuzzy_reason(text)
    wants = None
    if any(word in text for word in ("refund", "money back", "wapas")):
        wants = "refund"
    elif any(word in text for word in ("replacement", "replace", "new one")):
        wants = "replacement"
    elif any(word in text for word in ("exchange", "swap")):
        wants = "exchange"
    if text in {"hi", "hello", "hey", "namaste"}:
        return Understanding(intent="greeting", mood="happy", summary="The customer is greeting us.", confidence=1)
    if text in {"thanks", "thank you", "thx"}:
        return Understanding(intent="thanks", mood="happy", summary="The customer is thanking us.", confidence=1)
    if text in {"no", "no thanks", "no thank you", "bye", "goodbye", "that's all", "thats all"}:
        return Understanding(intent="goodbye", summary="The customer is ready to finish.", confidence=1)
    if any(word in text for word in ("human", "agent", "person", "manager")):
        return Understanding(intent="human_request", mood="upset", summary="The customer wants human help.", confidence=1)
    if reason:
        intent = "exchange" if wants == "exchange" else "return"
        return Understanding(intent=intent, reason_code=reason, wants=wants, mood="upset" if reason in {"damaged", "defective"} else "neutral", summary=f"The customer says the product is {reason.replace('_', ' ')}.", confidence=0.95)
    if any(word in text for word in ("not good", "bad", "not happy", "hmm", "meh")):
        return Understanding(intent="complaint", mood="upset", summary="The customer is unhappy with the product.", confidence=0.9)
    if wants:
        return Understanding(intent="return", wants=wants, summary="The customer wants to resolve an order issue.", confidence=0.8)
    if any(word in text for word in ("payment", "paid", "card", "upi", "cash on delivery", "cod")):
        return Understanding(intent="payment", summary="The customer is asking about payment.", confidence=0.8)
    if any(word in text for word in ("warranty", "battery", "price", "delivery", "arrive", "size")):
        return Understanding(intent="product_question", summary="The customer has a question about the product or order.", confidence=0.8)
    return Understanding(summary="The customer's request is unclear.")


def understand(message: str, focused_product: dict[str, Any] | None = None, focused_order: dict[str, Any] | None = None, history: list[dict[str, str]] | None = None, pending_question: str | None = None, llm: Any = None) -> Understanding:
    """Understand every turn, using fast matching before the internal LLM."""

    fast = _understand_fast(message)
    if fast.confidence >= 0.78 or llm is None:
        return fast
    context = {"message": message, "product": focused_product, "order": focused_order, "history": (history or [])[-6:], "pending_question": pending_question}
    try:
        response = llm.invoke([
            SystemMessage(content="Return JSON only matching {intent, reason_code, wants, mood, summary, confidence}. Use intent unclear and confidence 0 for uncertainty. Never use goodbye unless the message is an explicit farewell."),
            HumanMessage(content=json.dumps(context, default=str)),
        ])
        result = Understanding.model_validate(json.loads(str(response.content)))
        return result if result.confidence >= 0.65 else Understanding(summary="The customer's request is unclear.")
    except (ValueError, TypeError, ValidationError, json.JSONDecodeError):
        return Understanding(summary="The customer's request is unclear.")


__all__ = ["Understanding", "understand"]
