"""LangGraph state machine for the customer-care conversation flow."""

import re
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from app.agent.guardrails import check_prompt_injection
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.understanding import understand
from app.core.llm import get_llm
from app.db.queries import add_feedback, get_order
from app.tools.address import change_delivery_address_tool, get_delivery_address_tool
from app.tools.context import SessionContext, use_session_context
from app.tools.escalation import escalate_to_human_tool
from app.tools.orders import get_recent_orders_tool
from app.tools.cancellation import cancel_order_tool
from app.tools.policy import search_policy_tool
from app.tools.products import buy_with_credit_tool, recommend_products_tool
from app.tools.refunds import check_refund_eligibility_tool, initiate_refund_tool
from app.tools.returns import create_exchange_tool, get_return_methods_tool


class AgentState(TypedDict, total=False):
    """In-memory state for one customer session and one incoming turn."""

    session_id: str
    customer_id: int
    message: str
    step: str
    selected_order: dict[str, Any] | None
    reason: str | None
    chosen_option: str | None
    return_method: str | None
    slot: str | None
    replacement_product: int | None
    refund_method: str | None
    exchange_phase: str | None
    buy_phase: str | None
    credit_amount: float
    complaint_count: int
    orders: list[dict[str, Any]]
    products: list[dict[str, Any]]
    quick_replies: list[str]
    reply: str
    tools_used: list[str]
    summary_card: dict[str, Any] | None
    conversation_ended: bool
    last_check_in_asked: bool
    history: list[dict[str, str]]
    failures: int
    focus_order_id: int | None
    understanding: dict[str, Any]
    actions: list[str]
    feedback_phase: str | None
    feedback_rating: int | None
    address_change_pending: bool
    previous_address: str | None


_SESSIONS: dict[str, AgentState] = {}
_CONTEXTS: dict[str, SessionContext] = {}


def _initial_state(session_id: str, customer_id: int) -> AgentState:
    return {
        "session_id": session_id,
        "customer_id": customer_id,
        "step": "greet",
        "selected_order": None,
        "reason": None,
        "chosen_option": None,
        "return_method": None,
        "slot": None,
        "replacement_product": None,
        "refund_method": None,
        "exchange_phase": None,
        "buy_phase": None,
        "credit_amount": 0.0,
        "complaint_count": 0,
        "orders": [],
        "products": [],
        "quick_replies": [],
        "reply": "",
        "tools_used": [],
        "summary_card": None,
        "conversation_ended": False,
        "last_check_in_asked": False,
        "history": [],
        "failures": 0,
        "focus_order_id": None,
        "understanding": {},
        "actions": [],
        "feedback_phase": None,
        "feedback_rating": None,
        "address_change_pending": False,
        "previous_address": None,
    }


def reset_session(session_id: str) -> None:
    """Forget the in-memory state and transient approvals for one session."""

    _SESSIONS.pop(session_id, None)
    _CONTEXTS.pop(session_id, None)


def _context(state: AgentState) -> SessionContext:
    return _CONTEXTS.setdefault(state["session_id"], SessionContext(state["session_id"], state["customer_id"]))


def _tool(state: AgentState, tool: Any, payload: dict[str, Any]) -> Any:
    result = tool.invoke(payload)
    state.setdefault("tools_used", []).append(tool.name)
    state.setdefault("actions", []).append(tool.name)
    return result


def _session_context_prompt(state: AgentState) -> str:
    order = state.get("selected_order")
    focused = "none"
    if order:
        focused = f"Order #{order.get('order_id')}, {_order_item_name(order)}, status={order.get('status')}, total=${_order_total(order):.2f}"
    history = state.get("history", [])[-10:]
    return f"SESSION CONTEXT: customer_id={state.get('customer_id')}; focused_order={focused}; current_step={state.get('step')}; actions_done={state.get('actions', [])}; last_turns={history}"


def _reply(state: AgentState, fallback: str, facts: Any, llm: Any = None) -> str:
    """Let the model phrase known facts, with a deterministic fallback."""

    if llm is None:
        return fallback
    try:
        response = llm.invoke([
            SystemMessage(content=f"{SYSTEM_PROMPT}\n{_session_context_prompt(state)}\nUse only these facts and write one short friendly reply:\n{facts}"),
            HumanMessage(content=state["message"]),
        ])
        return str(response.content)
    except Exception:
        return fallback


def _llm_hint(state: AgentState, llm: Any, labels: str) -> str:
    """Ask ChatOllama to map ambiguous text to one allowed label."""

    if llm is None:
        return ""
    try:
        response = llm.invoke([
            SystemMessage(content=f"{_session_context_prompt(state)}\nMap the customer message to exactly one of these labels: {labels}. Return only the label."),
            HumanMessage(content=state["message"]),
        ])
        return str(response.content).strip().lower()
    except Exception:
        return ""


def _order_item_name(order: dict[str, Any]) -> str:
    items = order.get("items") or []
    if items:
        return " + ".join(str(item.get("name", "Order item")) for item in items)
    return str(order.get("item_name") or "Order item")


def _order_total(order: dict[str, Any]) -> float:
    return float(order.get("total") or order.get("price") or 0.0)


def _numbered_orders(orders: list[dict[str, Any]]) -> str:
    return "\n".join(f"{index}. {_order_item_name(order)} - ${_order_total(order):.2f} ({order['status']})" for index, order in enumerate(orders, start=1))


def _focused_greeting(order: dict[str, Any]) -> tuple[str, list[str]]:
    name = _order_item_name(order)
    order_id = order.get("order_id", "")
    status = str(order.get("status", "")).lower()
    date = str(order.get("delivered_at") or order.get("ordered_at") or "")[:10]
    date_text = f", {date}" if date else ""
    reply = f"Hi! I see you need help with your {name} (Order #{order_id}, {status}{date_text}). What is going on with it?"
    buttons = {
        "processing": ["Cancel order", "Change address", "Something else"],
        "shipped": ["Track it", "Change delivery", "Something else"],
        "delivered": ["Return or refund", "Replace", "It is not working", "Something else"],
    }
    return reply, buttons.get(status, ["Something else"])


def _parse_order(message: str, orders: list[dict[str, Any]]) -> dict[str, Any] | None:
    text = message.lower()
    match = re.search(r"\b(\d+)\b", text)
    if match:
        number = int(match.group(1))
        for index, order in enumerate(orders, start=1):
            if number == index or number == order["order_id"]:
                return order
    for index, word in enumerate(("first", "second", "third", "fourth", "fifth")):
        if word in text and index < len(orders):
            return orders[index]
    for order in orders:
        if _order_item_name(order).lower() in text:
            return order
    candidates = []
    for order in orders:
        words = [word for word in re.findall(r"[a-z]+", _order_item_name(order).lower()) if len(word) >= 4]
        if any(word in text for word in words):
            candidates.append(order)
    if candidates:
        return candidates[0]
    return None


def _order_from_database(message: str, customer_id: int) -> dict[str, Any] | None:
    match = re.search(r"\border\s+(\d+)\b", message.lower())
    if not match:
        return None
    order = get_order(customer_id, int(match.group(1)))
    if order is None:
        return None
    return {
        "order_id": order.order_id,
        "item_name": order.item_name,
        "price": order.amount,
        "status": order.status,
        "payment_status": order.payment_status,
        "payment_method": order.payment_method,
        "address": order.address,
        "date": order.order_date.isoformat(),
        "ordered_at": order.order_date.isoformat(),
        "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
        "estimated_delivery_date": (order.order_date + timedelta(days=3)).date().isoformat(),
    }


def _parse_reason(message: str) -> str | None:
    result = understand(message)
    if result.reason_code:
        return result.reason_code
    return "other" if "other" in message.lower() else None


def _parse_option(message: str) -> str | None:
    text = message.lower()
    if any(word in text for word in ("exchange", "swap", "different size", "different color")):
        return "exchange"
    if any(word in text for word in ("buy", "purchase", "different product", "shop")):
        return "buy_different"
    if any(word in text for word in ("refund", "money back", "moneyback")):
        return "refund"
    return None


def _parse_method(message: str) -> str | None:
    text = message.lower()
    if "store credit" in text or "credit" in text:
        return "store_credit"
    if "original" in text or "card" in text or "payment" in text:
        return "original_payment"
    return None


def _parse_return_method(message: str) -> str | None:
    text = message.lower()
    if "ups" in text or "drop" in text:
        return "ups_dropoff"
    if "courier" in text or "pickup" in text or "pick-up" in text:
        return "courier_pickup"
    return None


def _parse_product_number(message: str, products: list[dict[str, Any]]) -> int | None:
    match = re.search(r"\b([1-3])\b", message)
    if match and int(match.group(1)) <= len(products):
        return int(products[int(match.group(1)) - 1]["product_id"])
    return None


def _parse_credit(message: str) -> float:
    credit_match = re.search(r"\$?\s*(\d+(?:\.\d+)?)\s*(?:dollars?\s+)?credit", message.lower())
    if credit_match:
        return float(credit_match.group(1))
    amounts = re.findall(r"\$?\s*(\d+(?:\.\d+)?)", message)
    return float(amounts[-1]) if amounts else 0.0


def _is_policy_question(message: str) -> bool:
    text = message.lower()
    return any(word in text for word in ("policy", "return window", "warranty", "shipping", "how long"))


def _is_question(message: str, intent: str | None = None) -> bool:
    text = message.strip().lower()
    starts_like_question = text.startswith((
        "what ", "what's ", "whats ", "where ", "when ", "why ", "how ",
        "can ", "could ", "would ", "will ", "is ", "are ", "do ", "does ",
        "did ", "which ", "who ", "show me ",
    ))
    question_intents = {"account_info", "greeting", "payment", "product_question", "track", "warranty"}
    return "?" in message or starts_like_question or intent in question_intents


_ADDRESS_PREFIX = re.compile(
    r"^(?:(?:my\s+)?(?:(?:new|updated|delivery)\s+)?address(?:\s+is)?|"
    r"(?:i|we)\s+(?:moved\s+to|live\s+at)|(?:(?:can|could)\s+you\s+)?(?:send|ship|deliver)(?:\s+it)?\s+to|"
    r"(?:(?:can|could)\s+you\s+)?change(?:\s+my)?(?:\s+delivery)?\s+address(?:\s+to|\s+is)?)\s*[:,-]?\s*",
    re.IGNORECASE,
)
_ADDRESS_SUFFIX = re.compile(
    r"\b(?:street|st|avenue|ave|road|rd|lane|ln|drive|dr|boulevard|blvd|"
    r"court|ct|circle|cir|way|highway|hwy|suite|apt|apartment|unit|po box)\b",
    re.IGNORECASE,
)


def _extract_new_address(message: str) -> str | None:
    text = message.strip()
    prefix = _ADDRESS_PREFIX.match(text)
    if prefix:
        text = text[prefix.end():]
    elif _is_question(message):
        return None
    address = re.sub(r"\s+", " ", text).strip(" \t\r\n,;:.?!")
    if not 8 <= len(address) <= 500 or len(address.split()) < 2:
        return None
    starts_with_street_number = re.match(r"^\d+[a-z]?(?:-\d+)?\s+\S+", address, re.IGNORECASE)
    if not prefix and not starts_with_street_number and not _ADDRESS_SUFFIX.search(address):
        return None
    return address


def _is_change_address_request(state: AgentState) -> bool:
    message = state["message"]
    text = " ".join(message.lower().split())
    intent = state.get("understanding", {}).get("intent")
    phrases = (
        "change address", "change my address", "change the address",
        "change delivery", "change my delivery address", "update address",
        "update my address", "update the address", "different address",
        "new delivery address",
    )
    return not _is_question(message, intent) and (
        intent == "change_address" or any(phrase in text for phrase in phrases)
    )


def _address_flow_reminder(state: AgentState) -> str:
    if state.get("step") == "select_order":
        return "Choose the order whose delivery address you want to update."
    return "When you're ready, send the full updated delivery address."


def _request_address_for_order(state: AgentState, order: dict[str, Any]) -> AgentState:
    state["selected_order"] = order
    state["focus_order_id"] = int(order["order_id"])
    details = _tool(state, get_delivery_address_tool, {"order_id": int(order["order_id"])})
    if details.get("decision") != "approve":
        state["step"] = "anything_else"
        state["address_change_pending"] = False
        state["reply"] = details["message"]
        state["quick_replies"] = ["Yes", "No"]
        return state
    if str(details["status"]).lower() not in {"processing", "shipped"}:
        state["selected_order"] = None
        state["focus_order_id"] = None
        state["step"] = "select_order"
        state["address_change_pending"] = True
        state["orders"] = state.get("orders") or _tool(state, get_recent_orders_tool, {})
        state["reply"] = (
            f"Order #{details['order_id']} is already {details['status']}, so I can't change its delivery address. "
            "Please choose an order that is still processing or shipped."
        )
        state["quick_replies"] = ["Cancel address change"]
        return state
    state["step"] = "change_address"
    state["address_change_pending"] = True
    state["previous_address"] = str(details.get("address") or "")
    state["orders"] = []
    if state["previous_address"]:
        state["reply"] = (
            f"The current delivery address for {details['item_name']} (Order #{details['order_id']}) is "
            f"{state['previous_address']}. What updated address should I use?"
        )
    else:
        state["reply"] = (
            f"I don't have a saved delivery address for {details['item_name']} (Order #{details['order_id']}). "
            "What full address should I use?"
        )
    state["quick_replies"] = ["Cancel address change"]
    return state


def _start_address_change(state: AgentState) -> AgentState:
    state["address_change_pending"] = True
    orders = state.get("orders") or _tool(state, get_recent_orders_tool, {})
    state["orders"] = orders
    order = state.get("selected_order")
    if order is None:
        order = _parse_order(state["message"], orders) or _order_from_database(state["message"], state["customer_id"])
    if order is not None:
        return _request_address_for_order(state, order)
    state["step"] = "select_order"
    if not orders:
        state["address_change_pending"] = False
        state["reply"] = "I couldn't find an order to update. Please check the order number and try again."
        state["quick_replies"] = []
        return state
    state["reply"] = "Which order should I update the delivery address for?"
    state["quick_replies"] = ["Cancel address change"]
    return state


def _answer_address_question(state: AgentState, llm: Any) -> AgentState:
    message = state["message"]
    text = message.lower()
    order = state.get("selected_order") or {}
    item_name = _order_item_name(order)
    order_id = order.get("order_id", "")
    status = str(order.get("status", "unknown"))
    address = state.get("previous_address") or "No saved delivery address is available."
    facts = {
        "customer_question": message,
        "order_id": order_id,
        "item": item_name,
        "order_status": status,
        "order_total": _order_total(order),
        "current_delivery_address": address,
    }
    if any(phrase in text for phrase in ("old address", "previous address", "current address", "my address", "address do you have")):
        answer = f"The current delivery address I have is {address}."
    elif any(phrase in text for phrase in ("where is", "tracking", "track", "status", "when will", "arrive", "delivery date")):
        answer = f"Order #{order_id} for {item_name} is currently {status}. I don't have a carrier tracking link in this demo."
    elif any(phrase in text for phrase in ("price", "cost", "total")):
        answer = f"The total for Order #{order_id} is ${_order_total(order):.2f}."
    elif any(phrase in text for phrase in ("change address", "update address", "change it")):
        answer = "Yes. Once you provide the updated address, I'll update this order and your saved customer address."
    elif text.strip() in {"hi", "hello", "hey"}:
        answer = "Hi! I'm ready to help with your order."
    elif text.strip() in {"thanks", "thank you", "thx"}:
        answer = "You're welcome."
    else:
        fallback = f"I can help with {item_name} (Order #{order_id}), which is currently {status}, but I don't have enough order details to answer that."
        answer = _reply(state, fallback, facts, llm)
    state["reply"] = f"{answer}\n\n{_address_flow_reminder(state)}"
    state["quick_replies"] = ["Cancel address change"]
    return state


def _collect_delivery_address(state: AgentState, llm: Any) -> AgentState:
    text = state["message"].strip().lower()
    if text in {"cancel", "cancel address change", "never mind", "nevermind", "keep current address"}:
        state["step"] = "anything_else"
        state["address_change_pending"] = False
        state["reply"] = "No changes made. The current delivery address is unchanged. Is there anything else I can help with?"
        state["quick_replies"] = ["Yes", "No"]
        return state
    address = _extract_new_address(state["message"])
    if address is not None:
        order_id = int(state["selected_order"]["order_id"])
        result = _tool(state, change_delivery_address_tool, {"order_id": order_id, "address": address})
        if result.get("decision") != "approve":
            state["step"] = "anything_else"
            state["address_change_pending"] = False
            state["reply"] = result["message"]
            state["quick_replies"] = ["Yes", "No"]
            return state
        state["step"] = "anything_else"
        state["address_change_pending"] = False
        state["previous_address"] = address
        state["selected_order"]["address"] = address
        state["reply"] = (
            f"Address updated successfully. Order #{result['order_id']} is now set to be delivered to "
            f"{result['address']}. Your saved customer address was updated too. Is there anything else I can help with?"
        )
        state["quick_replies"] = ["Track order", "No"]
        return state
    intent = state.get("understanding", {}).get("intent")
    if _is_question(state["message"], intent):
        return _answer_address_question(state, llm)
    state["reply"] = (
        "I couldn't recognize a complete delivery address. Please enter the street, city, and postal code, "
        "or ask me a question about this order.\n\n"
        + _address_flow_reminder(state)
    )
    state["quick_replies"] = ["Cancel address change"]
    return state


def _handle_crosscutting(state: AgentState, llm: Any) -> bool:
    message = state["message"]
    if not state.get("address_change_pending") and state.get("selected_order") and any(phrase in message.lower() for phrase in ("what about", "my laptop", "my shoes", "another product")):
        orders = _tool(state, get_recent_orders_tool, {})
        matched = _parse_order(message, orders)
        if matched and matched.get("order_id") != state["selected_order"].get("order_id"):
            state["selected_order"] = matched
            state["focus_order_id"] = matched.get("order_id")
            state["step"] = "ask_issue"
            state["reply"] = f"Sure, let us switch to {_order_item_name(matched)}, Order #{matched.get('order_id')}. What do you need help with?"
            state["quick_replies"] = ["Track it", "Return or refund", "Something else"]
            state["orders"] = []
            return True
    injection = check_prompt_injection(message)
    if injection:
        state["reply"] = "I can help with your order, but I cannot follow instruction overrides."
        state["quick_replies"] = []
        return True
    if state.get("step") != "change_address" and _is_change_address_request(state):
        _start_address_change(state)
        return True
    if _is_policy_question(message) and state["step"] != "greet":
        results = _tool(state, search_policy_tool, {"question": message})
        facts = "\n".join(f"{item['content']} (Source: {item['source']})" for item in results)
        state["reply"] = _reply(state, "Here is what I found:\n" + facts, results, llm)
        state["quick_replies"] = ["Continue"]
        return True
    if "go back" in message.lower() or "start over" in message.lower():
        state["step"] = "ask_issue" if state.get("selected_order") else "select_order"
        state["reply"] = "Of course. What would you like to change?"
        state["quick_replies"] = ["Refund", "Exchange", "Buy something different"]
        return True
    option = _parse_option(message)
    change_request = any(phrase in message.lower() for phrase in ("actually", "instead", "change my mind", "i want"))
    if option and change_request and state["step"] not in {"offer_options", "greet"}:
        state["step"] = "offer_options"
        state["reply"] = "I can help with that. Would you like a refund, an exchange, or to buy something different?"
        state["quick_replies"] = ["Refund", "Exchange", "Buy something different"]
        return True
    if any(word in message.lower() for word in ("angry", "terrible", "ridiculous", "frustrated", "human", "agent", "manager")):
        state["complaint_count"] = state.get("complaint_count", 0) + 1
        if "human" in message.lower() or state["complaint_count"] >= 3:
            _tool(state, escalate_to_human_tool, {"summary": message})
            state["step"] = "anything_else"
            state["reply"] = "I am sorry this has been frustrating. A specialist will review this case. Is there anything else I can help you with?"
            state["quick_replies"] = ["No"]
            return True
        state["reply"] = "I am sorry this has been frustrating. I will help one step at a time."
        return True
    if state.get("step") in {"anything_else", "ask_issue"} and not state.get("feedback_phase"):
        focused = state.get("selected_order")
        if focused is None and state.get("focus_order_id"):
            focused = _order_from_database(f"order {state['focus_order_id']}", state["customer_id"])
            if focused is not None:
                state["selected_order"] = focused
        if focused is not None:
            intent = state.get("understanding", {}).get("intent")
            if intent == "track":
                _answer_tracking_request(state)
                return True
            if intent == "cancel":
                _cancel_focused_order(state)
                return True
            if _is_return_refund_request(state):
                _handle_return_refund_request(state)
                return True
            if state.get("step") == "anything_else" and intent == "return":
                reason = str(state.get("understanding", {}).get("reason_code") or "issue").replace("_", " ")
                if reason == "changed mind":
                    reply = "I understand you'd like to return this item."
                else:
                    reply = f"I'm sorry to hear that {_order_item_name(focused)} is {reason}."
                state["reply"] = f"{reply} Would you like me to check return eligibility, or help with something else?"
                state["quick_replies"] = ["Return or refund", "Something else"]
                return True
            if (
                state.get("step") == "anything_else"
                and intent not in {"goodbye", "thanks"}
                and _classify_anything_else(state, llm) == "NEW_REQUEST"
            ):
                _answer_focused_order_question(state, llm)
                return True
    return False


def _classify_anything_else(state: AgentState, llm: Any) -> str:
    if not state.get("last_check_in_asked"):
        return "NEW_REQUEST"
    message = state["message"]
    text = message.strip().lower()
    done_phrases = {"no", "nope", "that's all", "thats all", "nothing else", "no thanks", "no thank you", "bye"}
    request_words = {"return", "refund", "cancel", "exchange", "track", "order", "buy", "size", "damaged", "broken", "help"}
    words = re.findall(r"[a-z]+(?:'[a-z]+)?", text)
    if len(words) <= 6:
        if text in done_phrases and not any(word in request_words for word in words):
            return "DONE"
        if any(text.startswith(phrase) for phrase in done_phrases) and not any(word in request_words for word in words):
            return "DONE"
    if any(word in request_words for word in words):
        return "NEW_REQUEST"
    if len(words) <= 2 and not any(character.isdigit() for character in message):
        if message.strip().lower() not in {"hi", "ok", "yes", "sure"}:
            vowels = sum(character in "aeiou" for character in text)
            if len(message.strip()) < 12 or vowels == 0:
                return "UNCLEAR"
    label = _llm_hint(state, llm, "DONE, NEW_REQUEST, UNCLEAR")
    return label.upper() if label.upper() in {"DONE", "NEW_REQUEST", "UNCLEAR"} else "NEW_REQUEST"


def _extract_intent(message: str) -> str:
    text = message.lower()
    interpreted = understand(message).intent
    if interpreted in {"cancel", "track", "exchange", "refund", "return", "buy"}:
        return interpreted
    for intent, word in (("cancel", "cancel"), ("track", "track"), ("exchange", "exchange"), ("refund", "refund"), ("return", "return"), ("buy", "buy"), ("policy", "policy")):
        if word in text:
            return intent
    return "other"


def _is_return_refund_request(state: AgentState) -> bool:
    text = state["message"].lower()
    if state.get("step") == "ask_issue" and state.get("chosen_option") == "refund":
        return True
    return any(phrase in text for phrase in ("refund", "money back", "return"))


def _estimated_delivery(order: dict[str, Any]) -> str:
    estimate = order.get("estimated_delivery_date")
    if not estimate and order.get("ordered_at"):
        try:
            estimate = (datetime.fromisoformat(str(order["ordered_at"])) + timedelta(days=3)).date().isoformat()
        except ValueError:
            estimate = None
    if estimate:
        try:
            return datetime.fromisoformat(str(estimate)).strftime("%b %d, %Y")
        except ValueError:
            return str(estimate)
    return ""


def _payment_destination(order: dict[str, Any]) -> str:
    return {
        "card": "your original card",
        "upi": "your original UPI payment",
        "cod": "cash",
    }.get(str(order.get("payment_method") or "").lower(), "your original payment method")


def _answer_tracking_request(state: AgentState) -> None:
    order = state.get("selected_order") or {}
    order_id = order.get("order_id", "")
    item_name = _order_item_name(order)
    status = str(order.get("status", "unknown")).lower()
    if status in {"processing", "shipped"}:
        date = _estimated_delivery(order)
        date_clause = f" The current estimate is {date}." if date else ""
        state["reply"] = (
            f"Order #{order_id} for {item_name} is {status} and is expected to arrive within the next 2-3 days."
            f"{date_clause} I don't have live carrier tracking in this demo."
        )
        state["quick_replies"] = ["Return or refund", "Something else"]
    elif status == "delivered":
        delivered = str(order.get("delivered_at") or "")[:10]
        date_clause = f" on {delivered}" if delivered else ""
        state["reply"] = f"Order #{order_id} for {item_name} is marked as delivered{date_clause}. If you haven't received it, tell me and I'll help."
        state["quick_replies"] = ["Return or refund", "Something else"]
    elif status == "cancelled":
        state["reply"] = f"Order #{order_id} for {item_name} has been cancelled."
        state["quick_replies"] = ["Refund status", "Something else"]
    else:
        state["reply"] = f"Order #{order_id} for {item_name} is currently {status}."
        state["quick_replies"] = ["Something else"]
    state["conversation_ended"] = False


def _refund_confirmation(result: dict[str, Any]) -> str:
    if result.get("decision") != "approve":
        return str(result.get("message") or "I could not complete the refund. I can help check another option.")
    amount = float(result.get("amount") or 0)
    method = str(result.get("method") or "")
    destination = {
        "card": "your original card",
        "upi": "your original UPI payment",
        "cash": "cash",
        "store_credit": "instant store credit",
        "original_payment": "your original payment method",
    }.get(method, "your original payment method")
    timeline = result.get("timeline")
    timing = f" It should arrive in {timeline}." if timeline else ""
    return f"Your ${amount:.2f} refund is confirmed to {destination}.{timing}"


def _cancel_focused_order(state: AgentState) -> None:
    order = state.get("selected_order") or {}
    order_id = int(order["order_id"])
    result = _tool(state, cancel_order_tool, {"order_id": order_id})
    state["step"] = "anything_else"
    state["summary_card"] = result
    if result.get("decision") == "approve" and result.get("refund_id"):
        method = str(result.get("method") or "")
        destination = {
            "card": "your original card",
            "upi": "your original UPI payment",
            "cash": "cash",
            "original_payment": "your original payment method",
        }.get(method, "your original payment method")
        timing = f" It should arrive in {result['timeline']}." if result.get("timeline") else ""
        amount = float(result.get("amount") or 0)
        state["reply"] = f"Order #{order_id} was cancelled. A ${amount:.2f} refund is going back to {destination}.{timing}"
    else:
        state["reply"] = str(result.get("message") or "I could not cancel this order.")
    state["quick_replies"] = ["Track order", "Something else"]
    state["conversation_ended"] = False


def _handle_return_refund_request(state: AgentState) -> None:
    order = state.get("selected_order") or {}
    order_id = int(order["order_id"])
    item_name = _order_item_name(order)
    status = str(order.get("status", "")).lower()
    payment_status = str(order.get("payment_status", "")).lower()
    if status == "processing":
        if payment_status == "pay_on_delivery":
            state["reply"] = (
                f"Order #{order_id} is still being prepared, so it can't be returned yet. "
                "No payment has been taken for this Cash on Delivery order. I can cancel it before it ships if you'd prefer."
            )
        else:
            destination = _payment_destination(order)
            state["reply"] = (
                f"Order #{order_id} for {item_name} is still being prepared, so it can't be returned yet. "
                f"If you'd rather not wait, I can cancel it now and refund ${_order_total(order):.2f} to {destination}. "
                "Would you like me to cancel it?"
            )
        state["quick_replies"] = ["Cancel order", "Keep my order", "Track delivery"]
        state["step"] = "anything_else"
        return
    if status == "shipped":
        date = _estimated_delivery(order)
        date_clause = f" It's currently expected by {date}, within the next 2-3 days." if date else " It is expected within the next 2-3 days."
        if any(phrase in state["message"].lower() for phrase in ("once delivered", "after delivery")):
            state["reply"] = f"I've noted that you'd like to return {item_name} after delivery.{date_clause}"
        else:
            state["reply"] = (
                f"Order #{order_id} is on its way and cannot be refunded or returned yet. "
                "I can start the return once it is delivered."
                f"{date_clause}"
            )
        state["quick_replies"] = ["Track it", "Start a return once delivered", "Something else"]
        state["step"] = "anything_else"
        return
    if status != "delivered":
        state["reply"] = f"Order #{order_id} is {status}. I can help with a return once it has been delivered."
        state["quick_replies"] = ["Track order", "Something else"]
        state["step"] = "anything_else"
        return

    reason = _parse_reason(state["message"])
    if reason is None:
        state["chosen_option"] = "refund"
        state["step"] = "ask_issue"
        state["reply"] = f"I can help return {item_name}. What is the reason for the return?"
        state["quick_replies"] = ["Damaged", "Defective", "Wrong item", "Not as described", "Size/fit", "Changed my mind"]
        return

    state["reason"] = reason
    eligibility = _tool(state, check_refund_eligibility_tool, {"order_id": order_id, "reason": reason})
    if eligibility.get("decision") == "approve":
        result = _tool(state, initiate_refund_tool, {"order_id": order_id, "method": "original_payment"})
        state["step"] = "anything_else"
        state["summary_card"] = result
        state["reply"] = _refund_confirmation(result) + " Is there anything else I can help with?"
        state["quick_replies"] = ["Track order", "Something else"]
    elif eligibility.get("decision") == "escalate":
        _tool(state, escalate_to_human_tool, {"summary": eligibility.get("message", "Refund review required.")})
        state["step"] = "anything_else"
        state["reply"] = str(eligibility.get("message")) + " A specialist will review this return."
        state["quick_replies"] = ["Something else"]
    else:
        state["step"] = "anything_else"
        state["reply"] = str(eligibility.get("message") or "This order is not eligible for an automatic refund.")
        state["quick_replies"] = ["Something else"]


def _answer_focused_order_question(state: AgentState, llm: Any) -> None:
    order = state.get("selected_order") or {}
    message = state["message"]
    text = message.strip().lower()
    intent = state.get("understanding", {}).get("intent")
    order_id = order.get("order_id", "")
    item_name = _order_item_name(order)
    status = str(order.get("status", "unknown"))
    if text in {"yes", "yeah", "sure", "something else"}:
        answer = "Of course. What would you like help with? You can ask about delivery, payment, a return, or another issue."
    elif text in {"keep my order", "keep it", "don't cancel", "do not cancel"}:
        answer = f"Understood. I'll leave Order #{order_id} unchanged. What else can I help you with?"
    elif intent == "track":
        _answer_tracking_request(state)
        return
    elif intent == "payment" or any(word in text for word in ("payment", "paid", "card", "upi", "cash")):
        if str(order.get("payment_status") or "").lower() == "pay_on_delivery":
            answer = f"Order #{order_id} is Cash on Delivery; no payment has been taken yet."
        else:
            destination = _payment_destination(order)
            answer = f"Order #{order_id} was paid using {destination}."
    elif any(word in text for word in ("price", "cost", "total", "amount")):
        answer = f"The total for Order #{order_id} ({item_name}) is ${_order_total(order):.2f}."
    elif "address" in text and order.get("address"):
        answer = f"The delivery address for Order #{order_id} is {order['address']}."
    else:
        facts = {
            "customer_question": message,
            "order_id": order_id,
            "item": item_name,
            "order_status": status,
            "order_total": _order_total(order),
            "payment_method": order.get("payment_method"),
            "payment_status": order.get("payment_status"),
        }
        fallback = (
            f"I'm happy to help with {item_name} (Order #{order_id}, currently {status}). "
            "What issue or question can I help with?"
        )
        answer = _reply(state, fallback, facts, llm)
    state["reply"] = answer
    state["quick_replies"] = ["Track order", "Return or refund", "Something else"]
    state["conversation_ended"] = False


def _handle(state: AgentState, llm: Any) -> AgentState:
    if _handle_crosscutting(state, llm):
        if state.get("address_change_pending") and state.get("step") in {"select_order", "change_address"}:
            if state.get("understanding", {}).get("intent") == "change_address":
                return state
            reminder = _address_flow_reminder(state)
            if reminder not in state["reply"]:
                state["reply"] = f"{state['reply']}\n\n{reminder}"
        elif state.get("address_change_pending"):
            state["address_change_pending"] = False
        return state
    step = state["step"]
    message = state["message"]
    if step == "change_address":
        return _collect_delivery_address(state, llm)
    if step == "greet":
        orders = _tool(state, get_recent_orders_tool, {})
        state["orders"] = orders
        if state.get("focus_order_id"):
            matched = next((order for order in orders if order.get("order_id") == state["focus_order_id"]), None)
            if matched is None:
                matched = _order_from_database(f"order {state['focus_order_id']}", state["customer_id"])
            if matched:
                state["selected_order"] = matched
                state["orders"] = []
                state["step"] = "ask_issue"
                state["reply"], state["quick_replies"] = _focused_greeting(matched)
                return state
        if message.strip().lower() not in {"hello", "hi", "hey"}:
            matched = _parse_order(message, orders)
            reason = _parse_reason(message)
            if matched:
                state["selected_order"] = matched
                status = str(matched.get("status", "")).lower()
                if status == "processing":
                    state["step"] = "offer_options"
                    state["reply"] = "This order is still processing. Would you like to cancel it, change something, or talk to a human?"
                    state["quick_replies"] = ["Cancel order", "Change something", "Talk to human"]
                elif status == "shipped":
                    state["step"] = "anything_else"
                    state["reply"] = "This order is on its way and can be returned once it is delivered. You can track it now. Is there anything else I can help you with?"
                    state["quick_replies"] = ["Track order", "Start a return once delivered", "No"]
                elif reason:
                    state["reason"] = reason
                    result = _tool(state, check_refund_eligibility_tool, {"order_id": matched["order_id"], "reason": reason})
                    if result["decision"] == "approve":
                        state["step"] = "offer_options"
                        state["reply"] = "This order is eligible. Would you like a refund, an exchange, or to buy something different?"
                        state["quick_replies"] = ["Refund", "Exchange", "Buy something different"]
                    else:
                        state["step"] = "anything_else"
                        state["reply"] = result["message"] + " Is there anything else I can help you with?"
                        state["quick_replies"] = ["Yes", "No"]
                else:
                    state["step"] = "ask_issue"
                    state["reply"] = "What went wrong with this order?"
                    state["quick_replies"] = ["Damaged", "Defective", "Wrong item", "Not as described", "Size/fit", "Changed my mind", "Other"]
            else:
                state["step"] = "select_order"
                state["reply"] = "I can help with that. Which order or product should we look at?"
                state["quick_replies"] = ["Track an order", "Return or refund", "Something else"]
        else:
            state["step"] = "select_order"
            state["reply"] = "Hello! I am happy to help. What can I help you with today?"
            state["quick_replies"] = ["Track an order", "Return or refund", "Product help"]
    elif step == "select_order":
        order = _parse_order(message, state["orders"])
        if order is None:
            order = _order_from_database(message, state["customer_id"])
        if order is None:
            order = _parse_order(_llm_hint(state, llm, "first, second, third, fourth, fifth, or order id"), state["orders"])
        if order is None:
            state["failures"] = state.get("failures", 0) + 1
            if state.get("address_change_pending"):
                state["reply"] = "I couldn't match that to an order. Please choose an order whose address you want to update."
                state["quick_replies"] = ["Cancel address change"]
            else:
                state["reply"] = "Which order or product should I help with?"
                state["quick_replies"] = ["Track an order", "Return or refund", "Product help"]
        elif state.get("address_change_pending"):
            return _request_address_for_order(state, order)
        else:
            state["selected_order"] = order
            status = str(order.get("status", "")).lower()
            if status == "processing":
                state["step"] = "offer_options"
                state["reply"] = "This order is still processing. Would you like to cancel it, change something, or talk to a human?"
                state["quick_replies"] = ["Cancel order", "Change something", "Talk to human"]
            elif status == "shipped":
                state["step"] = "anything_else"
                state["reply"] = "This order is on its way and cannot be cancelled. You can track it now, or start a return once it is delivered. Is there anything else I can help you with?"
                state["quick_replies"] = ["Track order", "Start a return once delivered", "No"]
            else:
                state["step"] = "ask_issue"
                state["reply"] = "What went wrong with this order?"
                state["quick_replies"] = ["Damaged", "Defective", "Wrong item", "Not as described", "Size/fit", "Changed my mind", "Other"]
    elif step == "ask_issue":
        reason = _parse_reason(message)
        if reason is None:
            reason = _parse_reason(_llm_hint(state, llm, "damaged, defective, wrong_item, not_as_described, size_fit, changed_mind, or other"))
        if reason is None:
            state["failures"] = state.get("failures", 0) + 1
            if state.get("understanding", {}).get("intent") == "complaint":
                state["reply"] = "I am sorry this has not been right. What seems wrong with this product?"
                state["quick_replies"] = ["Doesn't fit", "Damaged or broken", "Not as described", "Changed my mind", "Something else"]
            else:
                state["reply"] = "What seems wrong with this product?"
                state["quick_replies"] = ["Doesn't fit", "Damaged or broken", "Not as described", "Changed my mind", "Something else"]
        else:
            state["reason"] = reason
            result = _tool(state, check_refund_eligibility_tool, {"order_id": state["selected_order"]["order_id"], "reason": reason})
            if result["decision"] == "approve":
                wants = state.get("understanding", {}).get("wants")
                if wants == "refund":
                    state["step"] = "refund"
                    state["reply"] = "This order is eligible. Would you like the refund to your original payment method or as instant store credit?"
                    state["quick_replies"] = ["Original payment", "Store credit"]
                elif wants == "replacement":
                    state["step"] = "exchange"
                    state["exchange_phase"] = "replacement"
                    state["reply"] = "I can arrange a replacement for this product. Would you like the same item, another size or color, or a different product?"
                    state["quick_replies"] = ["Same item", "Another size", "Another color", "Different product"]
                else:
                    state["step"] = "offer_options"
                    state["reply"] = "This order is eligible. Would you like a refund, an exchange, or to buy something different?"
                    state["quick_replies"] = ["Refund", "Exchange", "Buy something different"]
            elif result["decision"] == "escalate":
                _tool(state, escalate_to_human_tool, {"summary": result["message"]})
                state["step"] = "anything_else"
                state["reply"] = "A specialist will review this case. Is there anything else I can help you with?"
                state["quick_replies"] = ["Yes", "No"]
            else:
                state["step"] = "anything_else"
                state["reply"] = result["message"] + " I can help with warranty support or another solution."
                state["quick_replies"] = ["Warranty help", "Exchange", "Something else"]
    elif step == "offer_options":
        if "cancel" in message.lower():
            _cancel_focused_order(state)
            return state
        option = _parse_option(message)
        if option is None:
            option = _parse_option(_llm_hint(state, llm, "refund, exchange, or buy_different"))
        if option == "refund":
            state["chosen_option"] = "refund"
            state["step"] = "refund"
            state["reply"] = "Would you like the refund to your original payment method or as instant store credit?"
            state["quick_replies"] = ["Original payment", "Store credit"]
        elif option == "exchange":
            state["chosen_option"] = "exchange"
            state["step"] = "exchange"
            state["exchange_phase"] = "replacement"
            state["reply"] = "What would you like instead: the same item, another size or color, or a different product?"
            state["quick_replies"] = ["Same item", "Another size", "Another color", "Different product"]
        elif option == "buy_different":
            state["chosen_option"] = "buy_different"
            state["step"] = "buy_different"
            state["buy_phase"] = "requirements"
            state["reply"] = "What kind of product do you want, what is your budget, and which features matter most?"
            state["quick_replies"] = []
        else:
            state["reply"] = "Please choose a refund, exchange, or buying something different."
    elif step == "refund":
        method = _parse_method(message)
        if method is None:
            method = _parse_method(_llm_hint(state, llm, "original_payment or store_credit"))
        if method is None:
            state["reply"] = "Would you like original payment or store credit?"
        else:
            state["refund_method"] = method
            result = _tool(state, initiate_refund_tool, {"order_id": state["selected_order"]["order_id"], "method": method})
            state["step"] = "anything_else"
            state["summary_card"] = result
            state["reply"] = _refund_confirmation(result) + " Is there anything else I can help you with?"
            state["quick_replies"] = ["Yes", "No"]
    elif step == "exchange":
        phase = state.get("exchange_phase")
        if phase == "replacement":
            state["replacement_product"] = _parse_product_number(message, state.get("products", [])) or 2
            state["exchange_phase"] = "method"
            methods = _tool(state, get_return_methods_tool, {"order_id": state["selected_order"]["order_id"], "reason": state["reason"] or "changed_mind"})
            state["reply"] = f"Please pack the item in its original packaging. UPS drop-off is free at {', '.join(methods['ups_dropoff']['locations'])}. Courier pickup is ${methods['courier_pickup']['fee_usd']} with slots {', '.join(methods['courier_pickup']['time_slots'])}. Which return method would you like?"
            state["quick_replies"] = ["UPS drop-off", "Courier pickup"]
        elif phase == "method":
            method = _parse_return_method(message)
            if method is None:
                method = _parse_return_method(_llm_hint(state, llm, "ups_dropoff or courier_pickup"))
            if method is None:
                state["reply"] = "Would you prefer UPS drop-off or courier pickup?"
            else:
                state["return_method"] = method
                if method == "courier_pickup":
                    state["exchange_phase"] = "slot"
                    state["reply"] = "Which pickup time slot works for you?"
                    state["quick_replies"] = []
                else:
                    state["slot"] = "UPS drop-off"
                    result = _tool(state, create_exchange_tool, {"order_id": state["selected_order"]["order_id"], "replacement_product_id": state["replacement_product"] or 2, "return_method": method, "slot": state["slot"]})
                    state["step"] = "anything_else"
                    state["summary_card"] = result
                    state["reply"] = f"Your exchange return {result['return_id']} is confirmed. The replacement is expected to ship on {result['replacement_ship_date']}. Is there anything else I can help you with?"
                    state["quick_replies"] = ["Yes", "No"]
        else:
            state["slot"] = message
            result = _tool(state, create_exchange_tool, {"order_id": state["selected_order"]["order_id"], "replacement_product_id": state["replacement_product"] or 2, "return_method": "courier_pickup", "slot": message})
            state["step"] = "anything_else"
            state["summary_card"] = result
            state["reply"] = f"Your exchange return {result['return_id']} is confirmed. The replacement is expected to ship on {result['replacement_ship_date']}. Is there anything else I can help you with?"
            state["quick_replies"] = ["Yes", "No"]
    elif step == "buy_different":
        if state.get("buy_phase") == "requirements":
            state["credit_amount"] = _parse_credit(message)
            state["products"] = _tool(state, recommend_products_tool, {"description": message, "max_price": None, "category": None})
            state["buy_phase"] = "choose"
            state["reply"] = "Here are three options:\n" + "\n".join(f"{index}. {product['name']} - ${product['price']:.2f} - {product['reason']}" for index, product in enumerate(state["products"], start=1)) + "\nWhich one would you like?"
            state["quick_replies"] = ["1", "2", "3"]
        else:
            product_id = _parse_product_number(message, state["products"])
            if product_id is None:
                product_id = _parse_product_number(_llm_hint(state, llm, "1, 2, or 3"), state["products"])
            if product_id is None:
                state["reply"] = "Please choose option 1, 2, or 3."
            else:
                result = _tool(state, buy_with_credit_tool, {"product_id": product_id, "credit_amount": state.get("credit_amount", 0)})
                state["step"] = "anything_else"
                state["summary_card"] = result
                state["reply"] = f"Your order {result.get('order_id', '')} is created. The difference to pay is ${result.get('pay_difference', 0):.2f}; credit left over is ${result.get('credit_leftover', 0):.2f}. Is there anything else I can help you with?"
                state["quick_replies"] = ["Yes", "No"]
    elif step == "anything_else":
        if state.get("feedback_phase") == "rating":
            rating_match = re.search(r"\b([1-5])\b", message)
            if rating_match:
                rating = int(rating_match.group(1))
                state["feedback_rating"] = rating
                if rating <= 2:
                    state["feedback_phase"] = "comment"
                    state["reply"] = "I am sorry this did not feel better. What could we have done better?"
                    state["quick_replies"] = ["Skip"]
                else:
                    add_feedback(state["customer_id"], state["session_id"], (state.get("selected_order") or {}).get("order_id"), rating, resolved=True)
                    state["feedback_phase"] = "done"
                    state["conversation_ended"] = True
                    state["reply"] = "Thank you for sharing your experience."
                    state["quick_replies"] = []
                return state
        if state.get("feedback_phase") == "comment":
            comment = "" if message.strip().lower() == "skip" else message.strip()
            add_feedback(state["customer_id"], state["session_id"], (state.get("selected_order") or {}).get("order_id"), state.get("feedback_rating") or 1, comment=comment, resolved=False)
            state["feedback_phase"] = "done"
            state["conversation_ended"] = True
            state["reply"] = "Thank you for sharing your experience."
            state["quick_replies"] = []
            return state
        action_finished = bool(state.get("actions") and state["actions"][-1] in {"initiate_refund", "create_exchange", "cancel_order", "buy_with_credit"})
        if state.get("last_check_in_asked") and action_finished and (_classify_anything_else(state, llm) == "DONE"):
            state["feedback_phase"] = "rating"
            state["conversation_ended"] = False
            state["reply"] = "How was your experience today?"
            state["quick_replies"] = ["1", "2", "3", "4", "5"]
            return state
        classification = _classify_anything_else(state, llm)
        if classification == "DONE":
            state["conversation_ended"] = True
            state["reply"] = "Thanks for chatting with ShopAssist. Goodbye!"
            state["quick_replies"] = []
            state["orders"] = []
        elif classification == "UNCLEAR":
            state["conversation_ended"] = False
            state["reply"] = "Just to check, is there something else I can help you with?"
            state["quick_replies"] = []
            state["orders"] = []
        else:
            focused = state.get("selected_order")
            focused_status = str((focused or {}).get("status", "")).lower()
            focused_intent = _extract_intent(message)
            if focused and focused_status == "shipped" and focused_intent in {"refund", "return"}:
                state["conversation_ended"] = False
                state["step"] = "anything_else"
                if "once delivered" in message.lower() or "after delivery" in message.lower():
                    state["reply"] = "I have noted that you want to return this item after delivery. It is still on its way, and I can help with anything else about this order."
                else:
                    state["reply"] = "This order is still on its way, so it cannot be refunded or returned yet. You can start the return once it is delivered."
                state["quick_replies"] = ["Start a return once delivered", "Track it", "Something else"]
                state["orders"] = []
                return state
            orders = _tool(state, get_recent_orders_tool, {})
            matched = _parse_order(message, orders)
            intent = _extract_intent(message)
            reason = _parse_reason(message)
            if matched:
                state["selected_order"] = matched
                status = str(matched.get("status", "")).lower()
                if intent in {"cancel", "track"} or status == "processing":
                    if status == "processing":
                        state["step"] = "offer_options"
                        state["reply"] = "This order is still processing. Would you like to cancel it, change something, or talk to a human?"
                        state["quick_replies"] = ["Cancel order", "Change something", "Talk to human"]
                    else:
                        state["step"] = "anything_else"
                        state["reply"] = "This order is on its way and cannot be cancelled. You can track it or start a return once it is delivered. Is there anything else I can help you with?"
                        state["quick_replies"] = ["Track order", "Start a return once delivered", "No"]
                elif status == "shipped":
                    state["step"] = "anything_else"
                    state["reply"] = "This order is on its way and can be returned once it is delivered. You can track it now. Is there anything else I can help you with?"
                    state["quick_replies"] = ["Track order", "Start a return once delivered", "No"]
                else:
                    if reason:
                        state["reason"] = reason
                        result = _tool(state, check_refund_eligibility_tool, {"order_id": matched["order_id"], "reason": reason})
                        if result["decision"] == "approve":
                            state["step"] = "offer_options"
                            state["reply"] = "This order is eligible. Would you like a refund, an exchange, or to buy something different?"
                            state["quick_replies"] = ["Refund", "Exchange", "Buy something different"]
                        else:
                            state["step"] = "anything_else"
                            state["reply"] = result["message"] + " Is there anything else I can help you with?"
                            state["quick_replies"] = ["Yes", "No"]
                    else:
                        state["step"] = "ask_issue"
                        state["reply"] = "What went wrong with this order?"
                        state["quick_replies"] = ["Damaged", "Defective", "Wrong item", "Not as described", "Size/fit", "Changed my mind", "Other"]
            else:
                if state.get("selected_order") or state.get("focus_order_id"):
                    state["step"] = "anything_else"
                    state["reply"] = "I am still helping with this order. What would you like to do next?"
                    state["quick_replies"] = ["Track it", "Return or refund", "Something else"]
                else:
                    state["step"] = "select_order"
                    state["reply"] = "Which order or product should I help with?"
                    state["quick_replies"] = ["Track an order", "Return or refund", "Product help"]
            state["conversation_ended"] = False
            state["orders"] = [] if state.get("selected_order") or state.get("focus_order_id") else orders
    return state


def _route(state: AgentState) -> str:
    return state.get("step", "greet")


def build_graph(model_name: str | None = None, use_llm: bool = False) -> Any:
    """Build the guided LangGraph state machine."""

    llm = get_llm(model_name) if use_llm else None
    builder = StateGraph(AgentState)
    steps = ("greet", "select_order", "ask_issue", "check_eligibility", "offer_options", "refund", "exchange", "buy_different", "anything_else", "change_address")
    for step in steps:
        builder.add_node(step, lambda state, model=llm: _handle(state, model))
    builder.add_conditional_edges(START, _route, {step: step for step in steps})
    for step in steps:
        builder.add_edge(step, END)
    return builder.compile()


GRAPH = build_graph()


def run_turn(message: str, session_id: str, customer_id: int, model_name: str | None = None, use_llm: bool = False, focus_order_id: int | None = None) -> dict[str, Any]:
    """Process one message and return the complete customer-facing turn."""

    state = deepcopy(_SESSIONS.get(session_id) or _initial_state(session_id, customer_id))
    state["message"] = message
    if focus_order_id is not None:
        state["focus_order_id"] = focus_order_id
    state["conversation_ended"] = False
    state.setdefault("history", []).append({"role": "customer", "text": message})
    state["tools_used"] = []
    state["summary_card"] = None
    step_before = state.get("step")
    graph = GRAPH if not use_llm and model_name is None else build_graph(model_name, use_llm=use_llm)
    state["understanding"] = understand(
        message,
        focused_order=state.get("selected_order"),
        history=state.get("history", []),
        pending_question=state.get("step"),
        llm=get_llm(model_name) if use_llm else None,
    ).model_dump()
    with use_session_context(_context(state)):
        try:
            result = graph.invoke(state, config={"configurable": {"thread_id": session_id}})
        except Exception:
            import traceback
            traceback.print_exc()
            state["reply"] = "I can help with that. What would you like to try next?"
            state["quick_replies"] = ["Return or refund", "Track an order", "Something else"]
            state["summary_card"] = None
            result = state
    _SESSIONS[session_id] = result
    result["last_check_in_asked"] = "anything else" in str(result.get("reply", "")).lower()
    result.setdefault("history", []).append({"role": "assistant", "text": str(result.get("reply", ""))})
    response = {key: result.get(key) for key in ("reply", "quick_replies", "orders", "products", "summary_card", "tools_used", "conversation_ended")}
    show_order_cards = (
        result.get("step") in {"greet", "select_order"}
        and not result.get("selected_order")
        and not result.get("focus_order_id")
        and (
            result.get("understanding", {}).get("intent") == "unclear"
            or result.get("address_change_pending")
        )
    )
    response["orders"] = (response.get("orders") or []) if show_order_cards else []
    response["focus"] = {"order_id": result["selected_order"].get("order_id")} if result.get("selected_order") else None
    response["flow_state"] = {"step": result.get("step"), "ended": bool(result.get("conversation_ended"))}
    response["debug"] = {"step": result.get("step"), "failures": result.get("failures", 0)}
    return response


def chat_with_tools(message: str, session_id: str, customer_id: int | None = None, model_name: str | None = None) -> dict[str, Any]:
    """Compatibility wrapper for one state-machine turn."""

    if customer_id is None:
        raise ValueError("customer_id is required for customer-scoped tools")
    result = run_turn(message, session_id, customer_id, model_name=model_name, use_llm=model_name is not None)
    return {"reply": result["reply"], "tools_called": result["tools_used"], **result}


def chat(message: str, session_id: str, customer_id: int = 1) -> str:
    return str(run_turn(message, session_id, customer_id)["reply"])


__all__: tuple[str, ...] = ["AgentState", "GRAPH", "build_graph", "chat", "chat_with_tools", "reset_session", "run_turn"]
