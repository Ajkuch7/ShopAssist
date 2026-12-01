"""Customer delivery-address tools."""

from langchain_core.tools import tool

from app.db.queries import get_delivery_address, update_delivery_address
from app.tools.common import run_audited


@tool("get_delivery_address")
def get_delivery_address_tool(order_id: int) -> dict[str, object]:
	"""Get the current delivery address for one of the customer's orders."""

	def operation(context):
		details = get_delivery_address(context.customer_id, order_id)
		if details is None:
			return {"decision": "deny", "message": "I could not find that order for this customer."}
		return {"decision": "approve", **details}

	return run_audited("get_delivery_address", {"order_id": order_id}, operation)


@tool("change_delivery_address")
def change_delivery_address_tool(order_id: int, address: str) -> dict[str, object]:
	"""Update the address on an eligible order and the customer's saved address."""

	def operation(context):
		return update_delivery_address(context.customer_id, order_id, address)

	return run_audited("change_delivery_address", {"order_id": order_id, "address": address}, operation)


__all__ = ["change_delivery_address_tool", "get_delivery_address_tool"]
