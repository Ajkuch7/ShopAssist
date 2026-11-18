"""REST API routes for browsing, carts, checkout, and orders."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.config import get_settings
from app.db.models import Order, Product
from app.db.session import session_scope
from app.services import store
from app.api.schemas import OrderCard

router = APIRouter()


class CartRequest(BaseModel):
	customer_id: int = Field(gt=0)
	product_id: int = Field(gt=0)
	quantity: int = Field(default=1)


class CheckoutRequest(BaseModel):
	customer_id: int = Field(gt=0)
	address: str
	payment_method: str
	idempotency_key: str = Field(min_length=1)


class AdvanceOrderRequest(BaseModel):
	order_id: int = Field(gt=0)
	to_status: str | None = None
	delivered_days_ago: int | None = Field(default=None, ge=0)


@router.get("/products")
def products(category: str | None = None, q: str | None = None, max_price: float | None = None):
	return store.list_products(category, q, max_price)


@router.get("/products/{product_id}")
def product_detail(product_id: int):
	product = store.get_product(product_id)
	if product is None:
		raise HTTPException(404, "Product not found")
	return product


@router.get("/cart/{customer_id}")
def cart(customer_id: int):
	return store.get_cart(customer_id)


@router.post("/cart/add")
def cart_add(request: CartRequest):
	try:
		return store.add_cart(request.customer_id, request.product_id, request.quantity)
	except ValueError as error:
		raise HTTPException(400, str(error)) from error


@router.post("/cart/update")
def cart_update(request: CartRequest):
	try:
		return store.update_cart(request.customer_id, request.product_id, request.quantity)
	except ValueError as error:
		raise HTTPException(400, str(error)) from error


@router.delete("/cart/{customer_id}")
def cart_clear(customer_id: int):
	store.clear_cart(customer_id)
	return {"status": "cleared"}


@router.post("/checkout", response_model=OrderCard)
def checkout(request: CheckoutRequest):
	try:
		return store.checkout(request.customer_id, request.address, request.payment_method.lower(), request.idempotency_key)
	except ValueError as error:
		raise HTTPException(400, str(error)) from error


@router.get("/orders/{customer_id}", response_model=list[OrderCard])
def customer_orders(customer_id: int):
	return store.list_orders(customer_id)


@router.get("/orders/{customer_id}/{order_id}", response_model=OrderCard)
def customer_order(customer_id: int, order_id: int):
	order = store.get_order(customer_id, order_id)
	if order is None:
		raise HTTPException(404, "Order not found")
	return order


@router.post("/dev/advance-order")
def advance_order(request: AdvanceOrderRequest):
	settings = get_settings()
	if not settings.dev.dev_mode:
		raise HTTPException(404, "Developer controls are disabled")
	with session_scope() as session:
		order = session.get(Order, request.order_id)
		if order is None:
			raise HTTPException(404, "Order not found")
		status = request.to_status.lower() if request.to_status else ("delivered" if request.delivered_days_ago is not None else None)
		if status not in {"processing", "shipped", "delivered"}:
			raise HTTPException(400, "Status must be processing, shipped or delivered")
		order.status = status
		if status == "delivered":
			days = request.delivered_days_ago if request.delivered_days_ago is not None else 0
			order.delivered_at = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
		elif request.delivered_days_ago is not None:
			raise HTTPException(400, "delivered_days_ago requires a delivered status")
		return {"order_id": order.order_id, "status": order.status, "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None}
