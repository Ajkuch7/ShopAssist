"""Customer-scoped store operations and mock checkout."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.models import Cart, CartItem, Order, OrderItem, Product
from app.db.session import session_scope


def product_dict(product: Product) -> dict:
	return {"product_id": product.product_id, "name": product.name, "category": product.category, "price": product.price, "description": product.description, "rating": product.rating, "key_features": product.key_features, "stock": product.stock}


def list_products(category: str | None = None, q: str | None = None, max_price: float | None = None) -> list[dict]:
	with session_scope() as session:
		statement = select(Product)
		if category:
			statement = statement.where(Product.category == category)
		if q:
			query = f"%{q.lower()}%"
			statement = statement.where(func.lower(Product.name).like(query) | func.lower(Product.description).like(query))
		if max_price is not None:
			statement = statement.where(Product.price <= max_price)
		return [product_dict(product) for product in session.scalars(statement.order_by(Product.product_id)).all()]


def get_product(product_id: int) -> dict | None:
	with session_scope() as session:
		product = session.get(Product, product_id)
		return product_dict(product) if product else None


def _cart(session, customer_id: int) -> Cart:
	cart = session.scalar(select(Cart).where(Cart.customer_id == customer_id))
	if cart is None:
		cart = Cart(customer_id=customer_id)
		session.add(cart)
		session.flush()
	return cart


def get_cart(customer_id: int) -> dict:
	with session_scope() as session:
		cart = session.scalar(select(Cart).where(Cart.customer_id == customer_id))
		if cart is None:
			return {"customer_id": customer_id, "items": [], "subtotal": 0.0}
		items = []
		subtotal = 0.0
		for item in session.scalars(select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.id)).all():
			product = session.get(Product, item.product_id)
			if product:
				line = product.price * item.quantity
				subtotal += line
				items.append({**product_dict(product), "quantity": item.quantity, "line_total": line})
		return {"customer_id": customer_id, "items": items, "subtotal": subtotal}


def add_cart(customer_id: int, product_id: int, quantity: int) -> dict:
	if quantity < 1:
		raise ValueError("Quantity must be at least 1")
	with session_scope() as session:
		product = session.get(Product, product_id)
		if product is None:
			raise ValueError("Product not found")
		cart = _cart(session, customer_id)
		item = session.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id))
		new_quantity = quantity if item is None else item.quantity + quantity
		if new_quantity > product.stock:
			raise ValueError(f"Only {product.stock} units of {product.name} are available")
		if item is None:
			session.add(CartItem(cart_id=cart.id, customer_id=customer_id, product_id=product_id, quantity=new_quantity))
		else:
			item.quantity = new_quantity
	return get_cart(customer_id)


def update_cart(customer_id: int, product_id: int, quantity: int) -> dict:
	with session_scope() as session:
		cart = session.scalar(select(Cart).where(Cart.customer_id == customer_id))
		if cart is None:
			return get_cart(customer_id)
		item = session.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.product_id == product_id))
		if item is None:
			return get_cart(customer_id)
		if quantity <= 0:
			session.delete(item)
		else:
			product = session.get(Product, product_id)
			if product is None or quantity > product.stock:
				raise ValueError(f"Only {product.stock if product else 0} units are available")
			item.quantity = quantity
	return get_cart(customer_id)


def clear_cart(customer_id: int) -> None:
	with session_scope() as session:
		cart = session.scalar(select(Cart).where(Cart.customer_id == customer_id))
		if cart:
			session.query(CartItem).where(CartItem.cart_id == cart.id).delete(synchronize_session=False)


def checkout(customer_id: int, address: str, payment_method: str, idempotency_key: str) -> dict:
	if not address.strip():
		raise ValueError("Address is required")
	if payment_method not in {"card", "upi", "cod"}:
		raise ValueError("Payment method must be card, upi or cod")
	with session_scope() as session:
		existing = session.scalar(select(Order).where(Order.idempotency_key == idempotency_key))
		if existing:
			return order_detail(session, existing)
		cart = session.scalar(select(Cart).where(Cart.customer_id == customer_id))
		if cart is None:
			raise ValueError("Your cart is empty")
		cart_items = session.scalars(select(CartItem).where(CartItem.cart_id == cart.id).order_by(CartItem.id)).all()
		if not cart_items:
			raise ValueError("Your cart is empty")
		total = 0.0
		lines = []
		for cart_item in cart_items:
			product = session.get(Product, cart_item.product_id)
			if product is None:
				raise ValueError("A product in your cart is no longer available")
			if cart_item.quantity > product.stock:
				raise ValueError(f"Insufficient stock for {product.name}")
			total += product.price * cart_item.quantity
			lines.append((product, cart_item.quantity))
		if get_settings().payment.simulate_failure:
			raise ValueError("Mock payment failed. Please try again.")
		payment_status = "pay_on_delivery" if payment_method == "cod" else "paid"
		latest = session.scalar(select(func.max(Order.order_id))) or 1000
		now = datetime.now(timezone.utc).replace(tzinfo=None)
		order = Order(order_id=int(latest) + 1, customer_id=customer_id, category=lines[0][0].category, amount=total, status="processing", payment_status=payment_status, payment_method=payment_method, address=address.strip(), idempotency_key=idempotency_key, item_name=lines[0][0].name if len(lines) == 1 else f"{len(lines)} items", order_date=now)
		session.add(order)
		session.flush()
		for product, quantity in lines:
			session.add(OrderItem(order_id=order.order_id, product_id=product.product_id, name=product.name, price=product.price, quantity=quantity))
			product.stock -= quantity
		session.query(CartItem).where(CartItem.cart_id == cart.id).delete(synchronize_session=False)
		return order_detail(session, order)


def order_detail(session, order: Order) -> dict:
	items = session.scalars(select(OrderItem).where(OrderItem.order_id == order.order_id).order_by(OrderItem.id)).all()
	return {"order_id": order.order_id, "items": [{"product_id": line.product_id, "name": line.name or "Order item", "price": float(line.price or 0), "quantity": max(int(line.quantity or 1), 1)} for line in items], "total": float(order.amount or 0), "status": order.status or "processing", "payment_status": order.payment_status or "paid", "ordered_at": order.order_date.isoformat() if order.order_date else None, "delivered_at": order.delivered_at.isoformat() if order.delivered_at else None, "estimated_delivery_date": (order.order_date + timedelta(days=3)).date().isoformat() if order.order_date else None, "address": order.address or ""}


def list_orders(customer_id: int) -> list[dict]:
	with session_scope() as session:
		orders = session.scalars(select(Order).where(Order.customer_id == customer_id).order_by(Order.order_date.desc())).all()
		return [order_detail(session, order) for order in orders]


def get_order(customer_id: int, order_id: int) -> dict | None:
	with session_scope() as session:
		order = session.scalar(select(Order).where(Order.customer_id == customer_id, Order.order_id == order_id))
		return order_detail(session, order) if order else None
