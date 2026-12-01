"""Customer order tools."""

from datetime import timedelta

from langchain_core.tools import tool

from app.db.queries import get_recent_orders
from app.tools.common import run_audited


@tool("get_recent_orders")
def get_recent_orders_tool() -> list[dict[str, object]]:
	"""List the customer's five most recent orders."""

	def operation(context):
		return [
			{
				"order_id": order.order_id,
				"items": [{"name": order.item_name or "Order item", "quantity": 1, "price": order.amount}],
				"total": order.amount,
				"status": order.status,
				"payment_status": order.payment_status,
				"payment_method": order.payment_method,
				"address": order.address,
				"ordered_at": order.order_date.isoformat(),
				"delivered_at": order.delivered_at.isoformat() if order.delivered_at else None,
				"estimated_delivery_date": (order.order_date + timedelta(days=3)).date().isoformat(),
			}
			for order in get_recent_orders(context.customer_id)
		]

	return run_audited("get_recent_orders", {}, operation)