"""Regression scenarios for focused, tool-backed agent decisions."""

import pytest

from app.agent.graph import reset_session, run_turn
from app.db.seed import seed_database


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
