"""Customer-scoped database operations used by tools."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db.models import AuditLog, Customer, EscalationCase, Feedback, Order, Product, Refund, ReturnRequest
from app.db.session import session_scope


def get_recent_orders(customer_id: int, limit: int = 5) -> list[Order]:
	with session_scope() as session:
		return list(session.scalars(select(Order).where(Order.customer_id == customer_id).order_by(Order.order_date.desc()).limit(limit)).all())


def get_demo_customers() -> list[Customer]:
	with session_scope() as session:
		return list(session.scalars(select(Customer).order_by(Customer.id)).all())


def get_order(customer_id: int, order_id: int) -> Order | None:
	with session_scope() as session:
		return session.scalar(select(Order).where(Order.order_id == order_id, Order.customer_id == customer_id))


def get_delivery_address(customer_id: int, order_id: int) -> dict[str, object] | None:
	with session_scope() as session:
		order = session.scalar(select(Order).where(Order.order_id == order_id, Order.customer_id == customer_id))
		customer = session.get(Customer, customer_id)
		if order is None or customer is None:
			return None
		return {
			"order_id": order.order_id,
			"item_name": order.item_name,
			"status": order.status,
			"address": order.address or customer.address,
		}


def update_delivery_address(customer_id: int, order_id: int, address: str) -> dict[str, object]:
	updated_address = address.strip()
	if not updated_address or len(updated_address) > 500:
		return {"decision": "deny", "message": "Please provide a delivery address between 1 and 500 characters."}
	with session_scope() as session:
		order = session.scalar(select(Order).where(Order.order_id == order_id, Order.customer_id == customer_id))
		if order is None:
			return {"decision": "deny", "message": "I could not find that order for this customer."}
		if order.status.lower() not in {"processing", "shipped"}:
			return {"decision": "deny", "message": f"The address for this {order.status} order can no longer be changed."}
		customer = session.get(Customer, customer_id)
		if customer is None:
			return {"decision": "deny", "message": "I could not find this customer account."}
		order.address = updated_address
		customer.address = updated_address
		session.flush()
		return {
			"decision": "approve",
			"order_id": order.order_id,
			"item_name": order.item_name,
			"status": order.status,
			"address": updated_address,
		}


def create_refund(customer_id: int, order_id: int, method: str) -> Refund:
	with session_scope() as session:
		order = session.scalar(select(Order).where(Order.order_id == order_id, Order.customer_id == customer_id))
		if order is None:
			raise ValueError("Order not found")
		refund_method = method
		if method == "original_payment":
			refund_method = order.payment_method if order.payment_method in {"card", "upi"} else "cash" if order.payment_method == "cod" else method
		refund = Refund(order_id=order_id, customer_id=customer_id, amount=order.amount, method=refund_method, created_at=datetime.now(timezone.utc).replace(tzinfo=None))
		order.refunded = True
		session.add(refund)
		session.flush()
		return refund


def create_return_request(customer_id: int, order_id: int, replacement_product_id: int, return_method: str, slot: str, fee: float, ship_date: datetime) -> ReturnRequest:
	with session_scope() as session:
		order = session.scalar(select(Order).where(Order.order_id == order_id, Order.customer_id == customer_id))
		if order is None:
			raise ValueError("Order not found")
		request = ReturnRequest(order_id=order_id, customer_id=customer_id, replacement_product_id=replacement_product_id, return_method=return_method, slot=slot, fee=fee, replacement_ship_date=ship_date)
		session.add(request)
		session.flush()
		return request


def get_product(product_id: int) -> Product | None:
	with session_scope() as session:
		return session.get(Product, product_id)


def create_mock_order(customer_id: int, product: Product) -> Order:
	with session_scope() as session:
		latest = session.scalar(select(func.max(Order.order_id))) or 1000
		now = datetime.now(timezone.utc).replace(tzinfo=None)
		order = Order(order_id=int(latest) + 1, customer_id=customer_id, category=product.category, amount=product.price, status="processing", item_name=product.name, order_date=now)
		session.add(order)
		session.flush()
		return order


def add_escalation(customer_id: int, summary: str) -> EscalationCase:
	with session_scope() as session:
		case = EscalationCase(customer_id=customer_id, summary=summary)
		session.add(case)
		session.flush()
		return case


def add_feedback(customer_id: int, session_id: str, order_id: int | None, rating: int, comment: str = "", issue_type: str = "", resolved: bool = False) -> Feedback:
	with session_scope() as session:
		feedback = Feedback(customer_id=customer_id, session_id=session_id, order_id=order_id, rating=rating, comment=comment, issue_type=issue_type, resolved=resolved)
		session.add(feedback)
		session.flush()
		return feedback


def add_audit_log(session_id: str, customer_id: int, tool_name: str, input_text: str, output_text: str, rule_code: str | None = None) -> None:
	with session_scope() as session:
		session.add(AuditLog(session_id=session_id, customer_id=customer_id, tool_name=tool_name, input=input_text, output=output_text, rule_code=rule_code))