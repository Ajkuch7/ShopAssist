import { normalizeOrder, safeDate } from "../api.js";

function OrderCards({ orders, onSelect, disabled = false }) {
  if (!Array.isArray(orders) || !orders.length) return null;
  return <div className="order-cards">{orders.map((rawOrder, index) => {
    const order = normalizeOrder(rawOrder);
    const names = order.items.map((item) => item.name);
    const title = names.length > 1 ? `${names[0]} + ${names.length - 1} more` : names[0] || "Order item";
    const date = order.delivered_at !== "-" ? order.delivered_at : order.ordered_at;
    return <button className="order-card" key={order.order_id || `${title}-${index}`} disabled={disabled} onClick={() => onSelect(`Order ${order.order_id}`)}><div className={`order-image image-${index % 3}`}><span>{String(index + 1).padStart(2, "0")}</span></div><div className="order-card-copy"><strong>{title}</strong><span>${order.total.toFixed(2)}</span><small>{order.status} · {date}</small></div><b>→</b></button>;
  })}</div>;
}
export default OrderCards;