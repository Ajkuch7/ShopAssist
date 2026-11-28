"""LangGraph state machine for the customer-care conversation flow."""

import re
from copy import deepcopy
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from app.agent.guardrails import check_prompt_injection
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.understanding import understand
from app.core.llm import get_llm
from app.db.queries import add_feedback, get_order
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
    return {"order_id": order.order_id, "item_name": order.item_name, "price": order.amount, "status": order.status, "date": order.order_date.isoformat()}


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


def _handle_crosscutting(state: AgentState, llm: Any) -> bool:
    message = state["message"]
    if state.get("selected_order") and any(phrase in message.lower() for phrase in ("what about", "my laptop", "my shoes", "another product")):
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
    if len(words) <= 2 and not any(character.isdigit() for character in message):
        if message.strip().lower() not in {"hi", "ok", "yes", "sure"}:
            vowels = sum(character in "aeiou" for character in text)
            if len(message.strip()) < 12 or vowels == 0:
                return "UNCLEAR"
    label = _llm_hint(state, llm, "DONE, NEW_REQUEST, UNCLEAR")
    return label.upper() if label.upper() in {"DONE", "NEW_REQUEST", "UNCLEAR"} else "NEW_REQUEST"


def _extract_intent(message: str) -> str:
	text = message.lower()
	for intent, word in (("cancel", "cancel"), ("track", "track"), ("exchange", "exchange"), ("refund", "refund"), ("return", "return"), ("buy", "buy"), ("policy", "policy")):
		if word in text:
			return intent
	return "other"


def _handle(state: AgentState, llm: Any) -> AgentState:
    if _handle_crosscutting(state, llm):
        return state
    step = state["step"]
    message = state["message"]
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
            state["reply"] = "Which order or product should I help with?"
            state["quick_replies"] = ["Track an order", "Return or refund", "Product help"]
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
            result = _tool(state, cancel_order_tool, {"order_id": state["selected_order"]["order_id"]})
            state["step"] = "anything_else"
            state["summary_card"] = result
            if result["decision"] == "approve" and result.get("refund_id"):
                state["reply"] = f"Your order was cancelled. Refund {result['refund_id']} is confirmed. The timeline is {result['timeline']}. Is there anything else I can help you with?"
            elif result["decision"] == "approve":
                state["reply"] = "Your order was cancelled. No payment was taken for this Cash on Delivery order. Is there anything else I can help you with?"
            else:
                state["reply"] = result["message"] + " Is there anything else I can help you with?"
            state["quick_replies"] = ["Yes", "No"]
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
            state["reply"] = f"Your refund {result.get('refund_id', '')} is confirmed. The timeline is {result.get('timeline', 'as provided by the rules')}. Is there anything else I can help you with?"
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
    steps = ("greet", "select_order", "ask_issue", "check_eligibility", "offer_options", "refund", "exchange", "buy_different", "anything_else")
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
        and result.get("understanding", {}).get("intent") == "unclear"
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
