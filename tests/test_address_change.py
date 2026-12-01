import pytest
from sqlalchemy import select

from app.agent.graph import reset_session, run_turn
from app.db.models import Customer, Order
from app.db.seed import seed_database
from app.db.session import session_scope
from app.tools.address import change_delivery_address_tool, get_delivery_address_tool
from app.tools.context import SessionContext, use_session_context


@pytest.fixture(autouse=True)
def seeded_database() -> None:
    seed_database()


def begin_address_change(session_id: str) -> list[dict]:
    reset_session(session_id)
    turns = [
        run_turn("hello", session_id, 1),
        run_turn("I need to change my delivery address", session_id, 1),
        run_turn("Order 1005", session_id, 1),
    ]
    return turns


def test_address_change_shows_old_address_and_updates_order_and_customer() -> None:
    turns = begin_address_change("address-update")
    assert "24 Market Street, Seattle, WA 98101" in turns[-1]["reply"]
    assert "updated address" in turns[-1]["reply"].lower()

    result = run_turn("Could you change my address to 88 Cedar Road, Seattle, WA 98109?", "address-update", 1)

    assert "updated successfully" in result["reply"].lower()
    assert "88 Cedar Road, Seattle, WA 98109" in result["reply"]
    with session_scope() as session:
        order = session.scalar(select(Order).where(Order.order_id == 1005))
        customer = session.get(Customer, 1)
        assert order.address == "88 Cedar Road, Seattle, WA 98109"
        assert customer.address == "88 Cedar Road, Seattle, WA 98109"


def test_order_question_does_not_get_saved_as_address() -> None:
    begin_address_change("address-question")

    result = run_turn("What is the status of order 1005?", "address-question", 1)

    assert "currently shipped" in result["reply"].lower()
    assert "updated delivery address" in result["reply"].lower()
    assert result["flow_state"]["step"] == "change_address"
    with session_scope() as session:
        order = session.get(Order, 1005)
        customer = session.get(Customer, 1)
        assert order.address == ""
        assert customer.address == "24 Market Street, Seattle, WA 98101"

    previous_address = run_turn("What's my previous address?", "address-question", 1)
    assert "24 Market Street, Seattle, WA 98101" in previous_address["reply"]
    assert "updated delivery address" in previous_address["reply"].lower()


def test_delivered_order_address_is_not_changed() -> None:
    session_id = "address-delivered"
    reset_session(session_id)
    run_turn("hello", session_id, 1, focus_order_id=1001)

    result = run_turn("change address", session_id, 1)

    assert "already delivered" in result["reply"].lower()
    assert "processing or shipped" in result["reply"].lower()
    with session_scope() as session:
        order = session.get(Order, 1001)
        customer = session.get(Customer, 1)
        assert order.address == ""
        assert customer.address == "24 Market Street, Seattle, WA 98101"


def test_address_tools_cannot_access_another_customers_order() -> None:
    with use_session_context(SessionContext("address-owner", 1)):
        details = get_delivery_address_tool.invoke({"order_id": 1014})
        update = change_delivery_address_tool.invoke({"order_id": 1014, "address": "88 Cedar Road, Seattle, WA 98109"})

    assert details["decision"] == "deny"
    assert update["decision"] == "deny"
    with session_scope() as session:
        order = session.get(Order, 1014)
        customer = session.get(Customer, 2)
        assert order.address == ""
        assert customer.address == "88 Pine Avenue, Portland, OR 97205"
