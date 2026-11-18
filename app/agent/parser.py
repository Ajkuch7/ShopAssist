"""Deterministic first-pass parsing for customer messages and button taps."""

import re
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ParsedInput:
	intent: str | None = None
	entities: dict[str, object] = field(default_factory=dict)
	is_button: bool = False
	understood: bool = False


_YES = {"yes", "y", "ok", "okay", "confirm", "confirmed", "haan", "theek", "theek hai"}
_NO = {"no", "n", "nope", "nahi", "nahin", "bye", "goodbye", "that's all", "thats all", "no thanks"}
_INTENTS = {
	"track": ("track", "where is", "when will", "arrive"),
	"cancel": ("cancel",),
	"return_refund": ("refund", "return", "money back"),
	"exchange": ("exchange", "swap", "different size", "different color"),
	"damaged": ("damaged", "broken", "not working", "defective"),
	"wrong_item": ("wrong item", "wrong product"),
	"change_address": ("change address", "different address"),
	"policy_question": ("policy", "warranty", "shipping", "return window"),
	"human_request": ("human", "agent", "manager"),
	"greeting": ("hi", "hello", "hey"),
	}


def parse_input(message: str, button: dict[str, object] | None = None) -> ParsedInput:
	if button:
		action = str(button.get("action") or button.get("value") or "").strip().lower()
		return ParsedInput(action or None, {"value": button.get("value")}, True, bool(action))
	text = " ".join(str(message or "").strip().lower().split())
	if not text:
		return ParsedInput("unclear", {}, False, False)
	order_match = re.search(r"(?:order\s*#?\s*|#)(\d+)\b", text)
	if order_match:
		return ParsedInput("order_reference", {"order_ref": int(order_match.group(1))}, False, True)
	if text.isdigit():
		return ParsedInput("order_reference", {"order_ref": int(text)}, False, True)
	if text in _YES:
		return ParsedInput("yes", {}, False, True)
	if text in _NO:
		return ParsedInput("goodbye", {}, False, True)
	for intent, phrases in _INTENTS.items():
		if any(phrase in text for phrase in phrases):
			return ParsedInput(intent, {}, False, True)
	if text in {"first", "second", "third", "fourth", "fifth", "my last order", "last order"}:
		return ParsedInput("order_reference", {"order_word": text}, False, True)
	return ParsedInput()


__all__ = ["ParsedInput", "parse_input"]