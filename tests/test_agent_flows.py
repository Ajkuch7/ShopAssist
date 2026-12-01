"""Regression scenarios for focused, tool-backed agent decisions."""

import pytest

from app.agent.graph import reset_session, run_turn
from app.db.models import Order, Refund
from app.db.seed import seed_database
from app.db.session import session_scope


@pytest.fixture(autouse=True)
def seeded_database() -> None:
    seed_database()


def chat(session_id: str, *messages: str, focus: int | None = None) -> list[dict]:
    reset_session(session_id)
    turns = []
    for index, message in enumerate(messages):
        turns.append(run_turn(message, session_id, 1, focus_order_id=focus if index == 0 else None))
    return turns


def test_shipped_order_return_request_never_relists_orders() -> None:
    turns = chat("agent-shipped", "hello", "first", "can you refund my money", "start a return once delivered")
    assert all(not turn["orders"] for turn in turns)
    assert all("which order" not in turn["reply"].lower() for turn in turns[2:])
    assert "cannot be refunded or returned yet" in turns[2]["reply"]
    assert "noted" in turns[3]["reply"]
    assert turns[-1]["conversation_ended"] is False


def test_focused_start_is_product_only() -> None:
    result = chat("agent-focus", "hello", focus=1005)[-1]
    assert "Trail Shoes" in result["reply"]
    assert not result["orders"]
    assert "which order" not in result["reply"].lower()


def test_focused_tracking_answers_delivery_question_and_track_button() -> None:
    turns = chat("agent-track", "hello", "when will my delivery come", "Track it", focus=1005)
    assert "within the next 2-3 days" in turns[1]["reply"]
    assert "live carrier tracking" in turns[2]["reply"]
    assert all(turn["focus"] == {"order_id": 1005} for turn in turns)
    assert all("still helping with this order" not in turn["reply"].lower() for turn in turns[1:])


def test_focused_return_request_explains_shipped_order_and_eta() -> None:
    turns = chat("agent-return-shipped", "hello", "Return or refund", focus=1005)
    assert "cannot be refunded or returned yet" in turns[-1]["reply"]
    assert "next 2-3 days" in turns[-1]["reply"]
    assert turns[-1]["focus"] == {"order_id": 1005}


def test_focused_product_issue_clarifies_before_starting_a_return() -> None:
    turns = chat("agent-return-clarify", "hello", "first", "defective")
    assert "would you like me to check return eligibility" in turns[-1]["reply"].lower()
    assert "check_refund_eligibility" not in turns[-1]["tools_used"]


def test_processing_return_request_confirms_before_cancel_and_refunds_to_card() -> None:
    with session_scope() as session:
        order = session.get(Order, 1005)
        order.status = "processing"
        order.payment_status = "paid"
        order.payment_method = "card"

    turns = chat("agent-processing-return", "hello", "Return or refund", "Cancel order", focus=1005)

    assert "Would you like me to cancel it?" in turns[1]["reply"]
    assert "refund" in turns[1]["reply"].lower()
    assert "original card" in turns[2]["reply"]
    with session_scope() as session:
        refund = session.query(Refund).filter_by(order_id=1005).one()
        assert refund.method == "card"


def test_processing_cash_on_delivery_return_request_cancels_without_refund() -> None:
    with session_scope() as session:
        order = session.get(Order, 1005)
        order.status = "processing"
        order.payment_status = "pay_on_delivery"
        order.payment_method = "cod"

    turns = chat("agent-processing-return-cod", "hello", "Return or refund", "Cancel order", focus=1005)

    assert "no payment has been taken" in turns[1]["reply"].lower()
    assert "no payment was taken" in turns[2]["reply"].lower()
    with session_scope() as session:
        assert session.query(Refund).filter_by(order_id=1005).count() == 0


@pytest.mark.parametrize("payment_method", ["card", "upi"])
def test_delivered_return_refunds_to_original_payment_channel(payment_method: str) -> None:
    with session_scope() as session:
        order = session.get(Order, 1001)
        order.payment_status = "paid"
        order.payment_method = payment_method

    turns = chat(
        f"agent-delivered-return-{payment_method}",
        "hello",
        "Return or refund",
        "changed my mind",
        focus=1001,
    )

    assert "refund is confirmed" in turns[-1]["reply"].lower()
    with session_scope() as session:
        refund = session.query(Refund).filter_by(order_id=1001).one()
        assert refund.method == payment_method
    expected_destination = "original card" if payment_method == "card" else "original UPI payment"
    assert expected_destination in turns[-1]["reply"]


def test_other_follow_up_is_acknowledged_instead_of_repeating_generic_prompt() -> None:
    turns = chat(
        "agent-other-follow-up",
        "hello",
        "Return or refund",
        "changed my mind",
        "something else",
        focus=1001,
    )
    assert "what would you like help with" in turns[-1]["reply"].lower()
    assert "still helping with this order" not in turns[-1]["reply"].lower()


def test_vague_complaint_stays_with_focus() -> None:
    result = chat("agent-vague", "hello", "its not good", focus=1001)[-1]
    assert "what seems wrong" in result["reply"].lower()
    assert not result["orders"]
    assert "specialist" not in result["reply"].lower()


def test_product_word_switches_focus_without_listing_orders() -> None:
    result = chat("agent-switch", "hello", "what about my laptop?", focus=1005)[-1]
    assert "Everyday Laptop" in result["reply"]
    assert result["focus"] == {"order_id": 1001}
    assert not result["orders"]


def test_resolution_requests_rating_before_closing() -> None:
    turns = chat("agent-feedback", "hello", "second", "defective", "refund", "store credit", "no thanks", "5")
    assert "How was your experience" in turns[-2]["reply"]
    assert turns[-1]["conversation_ended"] is True


def test_combined_message_skips_redundant_option_question() -> None:
    replacement = chat("agent-replacement", "hello", "its broken, I want a replacement", focus=1001)[-1]
    refund = chat("agent-hinglish-refund", "hello", "kharab hai, paisa wapas", focus=1001)[-1]
    assert "replacement" in replacement["reply"].lower()
    assert "original payment" in refund["reply"].lower()
