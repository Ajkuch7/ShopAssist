import pytest
from sqlalchemy import select

from app.db.models import Cart, CartItem, Order, OrderItem, Product, Refund
from app.db.seed import seed_database
from app.db.session import session_scope
from app.services.store import add_cart, checkout, get_cart, update_cart
from app.api.schemas import OrderCard


@pytest.fixture(autouse=True)
def seeded_database():
	seed_database()


def test_add_cart_and_update_quantity():
	cart = add_cart(1, 2, 2)
	assert cart["subtotal"] == 158
	cart = update_cart(1, 2, 1)
	assert cart["items"][0]["quantity"] == 1


def test_stock_validation():
	with pytest.raises(ValueError, match="Insufficient|Only"):
		add_cart(1, 3, 100)


def test_checkout_paid_and_clears_cart():
	add_cart(1, 2, 2)
	order = checkout(1, "24 Market Street", "upi", "double-click-test")
	assert order["payment_status"] == "paid"
	assert get_cart(1)["items"] == []
	with session_scope() as session:
		assert session.scalar(select(OrderItem.id).where(OrderItem.order_id == order["order_id"])) is not None


def test_idempotency_prevents_double_order():
	add_cart(1, 2, 1)
	first = checkout(1, "24 Market Street", "card", "same-key")
	add_cart(1, 2, 1)
	second = checkout(1, "24 Market Street", "card", "same-key")
	assert first["order_id"] == second["order_id"]
	with session_scope() as session:
		assert len(session.scalars(select(Order).where(Order.customer_id == 1, Order.idempotency_key == "same-key")).all()) == 1


def test_new_order_is_recent():
	add_cart(1, 2, 1)
	order = checkout(1, "24 Market Street", "cod", "recent-test")
	from app.db.queries import get_recent_orders
	assert get_recent_orders(1)[0].order_id == order["order_id"]


def test_cancel_processing_and_restore_stock():
	add_cart(1, 2, 1)
	order = checkout(1, "24 Market Street", "card", "cancel-test")
	from app.tools.context import SessionContext, use_session_context
	from app.tools.cancellation import cancel_order_tool
	with use_session_context(SessionContext("cancel-test", 1)):
		result = cancel_order_tool.invoke({"order_id": order["order_id"]})
	assert result["refund_id"]
	with session_scope() as session:
		assert session.get(Order, order["order_id"]).status == "cancelled"
		assert session.get(Product, 2).stock == 12
		assert session.scalar(select(Refund.id).where(Refund.order_id == order["order_id"])) is not None


def test_cancel_refused_for_shipped():
	from app.tools.context import SessionContext, use_session_context
	from app.tools.cancellation import cancel_order_tool
	with use_session_context(SessionContext("ship-test", 1)):
		result = cancel_order_tool.invoke({"order_id": 1005})
	assert result["rule_code"] == "ORDER_SHIPPED"


def test_customer_cannot_cancel_another_customer_order():
	from app.tools.context import SessionContext, use_session_context
	from app.tools.cancellation import cancel_order_tool
	with use_session_context(SessionContext("cross-customer", 1)):
		result = cancel_order_tool.invoke({"order_id": 1014})
	assert result["rule_code"] == "ORDER_NOT_FOUND"


def test_order_card_schema_keys() -> None:
	with session_scope() as session:
		order = session.scalar(select(Order).where(Order.customer_id == 1).limit(1))
	card = {
		"order_id": order.order_id,
		"items": [{"name": order.item_name or "Order item", "quantity": 1, "price": order.amount}],
		"total": order.amount,
		"status": order.status,
		"payment_status": getattr(order, "payment_status", "paid"),
		"ordered_at": order.order_date.isoformat(),
		"delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
	}
	validated = OrderCard.model_validate(card)
	assert set(validated.model_dump()) >= {"order_id", "items", "total", "status", "payment_status", "ordered_at", "delivered_at"}
