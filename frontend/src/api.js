const API_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function request(path, options = {}) {
  const { signal, ...requestOptions } = options;
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      headers: {
        "Content-Type": "application/json",
        ...(requestOptions.headers || {}),
      },
      ...requestOptions,
      signal,
    });
  } catch (error) {
    if (error?.name === "AbortError") throw error;
    throw new ApiError(
      "The backend is unavailable. Start the FastAPI server and try again.",
      0,
    );
  }
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ApiError(
      body.detail || "The request could not be completed.",
      response.status,
    );
  }
  if (response.status === 204) return null;
  return response.json();
}

export const getCustomers = (signal) => request("/customers", { signal });
export const getProducts = (params = {}, signal) => {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== "" && value != null) query.set(key, value);
  });
  return request(`/products${query.size ? `?${query}` : ""}`, { signal });
};
export const getProduct = (id, signal) =>
  request(`/products/${id}`, { signal });
export const getCart = (customerId, signal) =>
  request(`/cart/${customerId}`, { signal });
export const addToCart = (customerId, productId, quantity = 1) =>
  request("/cart/add", {
    method: "POST",
    body: JSON.stringify({
      customer_id: customerId,
      product_id: productId,
      quantity,
    }),
  });
export const updateCart = (customerId, productId, quantity) =>
  request("/cart/update", {
    method: "POST",
    body: JSON.stringify({
      customer_id: customerId,
      product_id: productId,
      quantity,
    }),
  });
export const clearCart = (customerId) =>
  request(`/cart/${customerId}`, { method: "DELETE" });
export const checkout = (payload) =>
  request("/checkout", { method: "POST", body: JSON.stringify(payload) });
export const getOrders = async (customerId, signal) => {
  const result = await request(`/orders/${customerId}`, { signal });
  return Array.isArray(result) ? result.map(normalizeOrder) : [];
};
export const getOrder = async (customerId, orderId, signal) => {
  const result = await request(`/orders/${customerId}/${orderId}`, { signal });
  return normalizeOrder(result);
};
export const advanceOrder = (payload) =>
  request("/dev/advance-order", {
    method: "POST",
    body: JSON.stringify(payload),
  });
export const startChat = async (sessionId, customerId, focus = null) => {
  const result = await request("/chat/start", {
    method: "POST",
    body: JSON.stringify({
      session_id: sessionId,
      customer_id: customerId,
      ...(focus ? { focus } : {}),
    }),
  });
  return {
    ...result,
    orders: Array.isArray(result.orders)
      ? result.orders.map(normalizeOrder)
      : [],
  };
};
export const sendMessage = async (
  sessionId,
  customerId,
  message,
  button = null,
  focus = null,
) => {
  const result = await request("/chat", {
    method: "POST",
    body: JSON.stringify({
      session_id: sessionId,
      customer_id: customerId,
      ...(message ? { message } : {}),
      ...(button ? { button } : {}),
      ...(focus ? { focus } : {}),
    }),
  });
  return {
    ...result,
    orders: Array.isArray(result.orders)
      ? result.orders.map(normalizeOrder)
      : [],
  };
};
export const resetSession = (sessionId) =>
  request("/session/reset", {
    method: "POST",
    body: JSON.stringify({ session_id: sessionId }),
  });

export function safeDate(value) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "-" : date.toLocaleDateString();
}

export function normalizeOrder(order = {}) {
  const rawItems = Array.isArray(order.items) ? order.items : [];
  const items = rawItems.map((item, index) => ({
    product_id: item?.product_id ?? index,
    name: String(item?.name || "Order item"),
    quantity: Number(item?.quantity) > 0 ? Number(item.quantity) : 1,
    price: Number.isFinite(Number(item?.price)) ? Number(item.price) : 0,
  }));
  const total = Number(order.total);
  return {
    ...order,
    order_id: Number.isFinite(Number(order.order_id))
      ? Number(order.order_id)
      : 0,
    items,
    total: Number.isFinite(total) ? total : 0,
    status: String(order.status || "processing"),
    payment_status: String(order.payment_status || "paid"),
    ordered_at: safeDate(order.ordered_at || order.date),
    delivered_at: safeDate(order.delivered_at),
  };
}
