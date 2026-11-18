"""HTTP request and response schemas."""

from typing import Any

from pydantic import BaseModel, Field


class OrderItemCard(BaseModel):
	product_id: int | None = None
	name: str
	quantity: int = Field(ge=1)
	price: float = Field(ge=0)


class OrderCard(BaseModel):
	order_id: int
	items: list[OrderItemCard]
	total: float = Field(ge=0)
	status: str
	payment_status: str
	ordered_at: str
	delivered_at: str | None = None
	estimated_delivery_date: str | None = None
	address: str | None = None


class ChatRequest(BaseModel):
	"""A customer chat message."""

	session_id: str = Field(min_length=1)
	customer_id: int = Field(gt=0)
	message: str | None = Field(default=None, min_length=1)
	button: dict[str, Any] | None = None
	focus: dict[str, Any] | None = None


class ChatResponse(BaseModel):
	"""Complete customer-facing state-machine turn."""

	reply: str
	quick_replies: list[str]
	orders: list[OrderCard]
	products: list[dict[str, Any]]
	summary_card: dict[str, Any] | None
	tools_used: list[str]
	conversation_ended: bool
	buttons: list[dict[str, Any]] = Field(default_factory=list)
	cards: list[dict[str, Any]] = Field(default_factory=list)
	focus: dict[str, Any] | None = None
	flow_state: dict[str, Any] = Field(default_factory=dict)
	debug: dict[str, Any] = Field(default_factory=dict)


class ChatStartRequest(BaseModel):
	"""Identity for starting a new in-memory chat session."""

	session_id: str = Field(min_length=1)
	customer_id: int = Field(gt=0)
	focus: dict[str, Any] | None = None


class ResetRequest(BaseModel):
	"""Session identifier to clear."""

	session_id: str = Field(min_length=1)


class CustomerResponse(BaseModel):
	id: int
	name: str
	address: str = ""


class HealthResponse(BaseModel):
	"""API and dependency health status."""

	status: str
	ollama: str
	database: str
	detail: str | None = None
