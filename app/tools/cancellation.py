"""Customer-scoped order cancellation tool."""

from datetime import datetime, timezone

from langchain_core.tools import tool
from sqlalchemy import select

from app.db.models import Order, OrderItem, Product, Refund
from app.db.session import session_scope
from app.rules.loader import get_rule
from app.tools.common import run_audited


@tool("cancel_order")
def cancel_order_tool(order_id: int) -> dict:
	"""Cancel a processing order, restore stock, and create a refund when applicable."""
	def operation(context):
		with session_scope() as session:
			order = session.scalar(select(Order).where(Order.order_id == order_id, Order.customer_id == context.customer_id))
			if order is None:
				return {"decision": "deny", "rule_code": "ORDER_NOT_FOUND", "message": "I could not find that order for this customer."}
			allowed = {str(status).lower() for status in get_rule("cancel_allowed_statuses")}
			if order.status.lower() not in allowed:
				if order.status.lower() == "shipped":
					return {"decision": "deny", "rule_code": "ORDER_SHIPPED", "message": "This order has shipped and cannot be cancelled. It is on its way; you can track it or start a return once it is delivered."}
				return {"decision": "deny", "rule_code": "CANCEL_NOT_ALLOWED", "message": f"This order is {order.status} and cannot be cancelled."}
			order.status = "cancelled"
			for item in session.scalars(select(OrderItem).where(OrderItem.order_id == order_id)).all():
				product = session.get(Product, item.product_id)
				if product:
					product.stock += item.quantity
			if order.payment_status == "pay_on_delivery":
				result = {"decision": "approve", "rule_code": "ORDER_CANCELLED_COD", "message": "Your processing order was cancelled. No payment was taken for this Cash on Delivery order.", "refund_id": None, "timeline": None}
			else:
				refund_method = order.payment_method if order.payment_method in {"card", "upi"} else "cash" if order.payment_method == "cod" else "original_payment"
				refund = Refund(order_id=order_id, customer_id=context.customer_id, amount=order.amount, method=refund_method, created_at=datetime.now(timezone.utc).replace(tzinfo=None))
				order.refunded = True
				session.add(refund)
				session.flush()
				timeline = "3-5 business days" if refund_method in {"card", "upi", "original_payment"} else None
				result = {"decision": "approve", "rule_code": "ORDER_CANCELLED", "message": "Your processing order was cancelled.", "refund_id": refund.id, "amount": refund.amount, "method": refund_method, "timeline": timeline}
			return result
	return run_audited("cancel_order", {"order_id": order_id}, operation)
