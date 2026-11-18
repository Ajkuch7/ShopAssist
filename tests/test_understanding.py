"""Regression coverage for customer-language understanding and product focus."""

import pytest

from app.agent.graph import reset_session, run_turn
from app.db.seed import seed_database


@pytest.fixture(autouse=True)
def seeded_database() -> None:
    seed_database()


def conversation(session_id: str, *messages: str, focus: int | None = 1005) -> list[dict]:
    reset_session(session_id)
    return [run_turn(message, session_id, 1, focus_order_id=focus) for message in messages]


def test_vague_complaint_asks_about_focused_product() -> None:
    result = conversation("understand-vague", "hello", "its not good")[-1]
    assert "what seems wrong" in result["reply"].lower()
    assert "Damaged or broken" in result["quick_replies"]
    assert result["orders"] == []


@pytest.mark.parametrize("message", ["doesnt fit", "too smal", "size is wrong", "damged", "not wrking", "brokn", "kharab hai", "bekar"])
def test_typos_and_mixed_language_map_to_safe_reason(message: str) -> None:
    result = conversation(f"understand-{message}", "hello", message)[-1]
    assert "What went wrong" not in result["reply"]
    assert "eligible" in result["reply"].lower() or "return" in result["reply"].lower()
    assert result["conversation_ended"] is False


def test_focused_start_has_product_only_greeting() -> None:
    result = conversation("understand-focus", "hello")[-1]
    assert "Trail Shoes" in result["reply"]
    assert "which order" not in result["reply"].lower()
    assert result["orders"] == []
    assert result["focus"] == {"order_id": 1005}


def test_unclear_message_stays_in_current_product_flow() -> None:
    result = conversation("understand-unclear", "hello", "hmm no")[-1]
    assert result["conversation_ended"] is False
    assert "specialist" not in result["reply"].lower()
    assert result["orders"] == []
