import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  BrowserRouter,
  Link,
  Navigate,
  Route,
  Routes,
  useLocation,
  useNavigate,
  useParams,
} from "react-router-dom";
import ChatWidget from "./components/ChatWidget.jsx";
import { productImageForCategory } from "./productImages.js";
import {
  addToCart,
  advanceOrder,
  checkout,
  getCart,
  getCustomers,
  getOrder,
  getOrders,
  getProduct,
  getProducts,
  resetSession,
  sendMessage,
  startChat,
  updateCart,
} from "./api.js";

const api = {
  addToCart,
  advanceOrder,
  checkout,
  getCart,
  getCustomers,
  getOrder,
  getOrders,
  getProduct,
  getProducts,
  resetSession,
  sendMessage,
  startChat,
  updateCart,
};

const ShopContext = createContext(null);
const useShop = () => useContext(ShopContext);
const freshSession = () => `web-${crypto.randomUUID()}`;

function Header() {
  const s = useShop();
  const count = s.cart.items.reduce((n, i) => n + i.quantity, 0);
  return (
    <header className="store-header">
      <Link className="brand" to="/">
        <span className="brand-mark">SS</span>
        <div>
          <p className="eyebrow">EVERYDAY GOODS / CUSTOMER CARE</p>
          <h1>ShopAssist Market</h1>
        </div>
      </Link>
      <nav>
        <Link to="/">Shop</Link>
        <Link to="/orders">My orders</Link>
        <Link to="/cart">Cart ({count})</Link>
        <label className="header-customer">
          <span>Customer</span>
          <select
            value={s.customerId}
            onChange={(e) => s.setCustomerId(Number(e.target.value))}
          >
            {s.customers.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
        <button className="quiet-button" onClick={() => s.openChat()}>
          Need help?
        </button>
      </nav>
    </header>
  );
}

function State({ loading, error, empty, children }) {
  if (loading) return <div className="page-state">Loading…</div>;
  if (error) return <div className="page-state error-state">{error}</div>;
  if (empty) return <div className="page-state">Nothing here yet.</div>;
  return children;
}

function Home() {
  const s = useShop();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [category, setCategory] = useState("");
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(null);
  useEffect(() => {
    const c = new AbortController();
    setLoading(true);
    api
      .getProducts({ category, q }, c.signal)
      .then(setItems)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [category, q]);
  const add = async (p) => {
    setBusy(p.product_id);
    try {
      await api.addToCart(s.customerId, p.product_id, 1);
      await s.refreshCart();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(null);
    }
  };
  return (
    <main className="shop-page">
      <div className="catalog-toolbar">
        <div>
          <p className="eyebrow">The current edit</p>
          <h2>Useful things, beautifully simple.</h2>
        </div>
        <div className="filters">
          <input
            aria-label="Search products"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search"
          />
          <select
            aria-label="Category"
            value={category}
            onChange={(e) => setCategory(e.target.value)}
          >
            <option value="">All categories</option>
            <option value="electronics">Electronics</option>
            <option value="headphones">Headphones</option>
            <option value="footwear">Footwear</option>
          </select>
        </div>
      </div>
      <State loading={loading} error={error} empty={!items.length}>
        <div className="product-grid">
          {items.map((p) => (
            <article className="catalog-card" key={p.product_id}>
              <Link className="catalog-image" to={`/products/${p.product_id}`}>
                <img
                  src={productImageForCategory(p.category)}
                  alt={p.name}
                  loading="lazy"
                />
                <span>{String(p.product_id).padStart(2, "0")}</span>
              </Link>
              <div className="catalog-meta">
                <div>
                  <h3>
                    <Link to={`/products/${p.product_id}`}>{p.name}</Link>
                  </h3>
                  <p>{p.description}</p>
                  <small>
                    ★ {p.rating} · {p.stock} in stock
                  </small>
                </div>
                <strong>${p.price}</strong>
              </div>
              <button
                className="text-button"
                disabled={busy === p.product_id || !p.stock}
                onClick={() => add(p)}
              >
                {busy === p.product_id
                  ? "Adding…"
                  : p.stock
                    ? "Add to cart →"
                    : "Out of stock"}
              </button>
            </article>
          ))}
        </div>
      </State>
    </main>
  );
}

function ProductDetail() {
  const { id } = useParams();
  const s = useShop();
  const [p, setP] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    const c = new AbortController();
    api
      .getProduct(id, c.signal)
      .then(setP)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [id]);
  const add = async () => {
    try {
      await api.addToCart(s.customerId, p.product_id, 1);
      await s.refreshCart();
    } catch (e) {
      setError(e.message);
    }
  };
  return (
    <main className="detail-page">
      <Link className="back-link" to="/">
        ← Back to shop
      </Link>
      <State loading={loading} error={error} empty={!p}>
        {p && (
          <div className="detail-layout">
            <div className="detail-image">
              <img src={productImageForCategory(p.category)} alt={p.name} />
            </div>
            <div>
              <p className="eyebrow">{p.category}</p>
              <h2>{p.name}</h2>
              <p>{p.description}</p>
              <strong className="detail-price">${p.price}</strong>
              <p>
                ★ {p.rating} · {p.stock} in stock
              </p>
              <button
                className="primary-button"
                disabled={!p.stock}
                onClick={add}
              >
                {p.stock ? "Add to cart" : "Out of stock"}
              </button>
            </div>
          </div>
        )}
      </State>
    </main>
  );
}

function Cart() {
  const s = useShop();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const change = async (item, quantity) => {
    setBusy(true);
    setError("");
    try {
      await api.updateCart(s.customerId, item.product_id, quantity);
      await s.refreshCart();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <main className="shop-page narrow">
      <p className="eyebrow">Your basket</p>
      <h2>Ready when you are.</h2>
      {error && <div className="error-state">{error}</div>}
      <State empty={!s.cart.items.length}>
        <div className="cart-layout">
          <div>
            {s.cart.items.map((i) => (
              <article className="cart-row" key={i.product_id}>
                <div className="cart-thumb">{i.name.slice(0, 1)}</div>
                <div className="cart-name">
                  <strong>{i.name}</strong>
                  <span>${i.price}</span>
                </div>
                <div className="quantity">
                  <button
                    disabled={busy}
                    onClick={() => change(i, i.quantity - 1)}
                  >
                    −
                  </button>
                  <span>{i.quantity}</span>
                  <button
                    disabled={busy || i.quantity >= i.stock}
                    onClick={() => change(i, i.quantity + 1)}
                  >
                    +
                  </button>
                </div>
                <strong>${i.line_total.toFixed(2)}</strong>
                <button
                  className="remove"
                  disabled={busy}
                  onClick={() => change(i, 0)}
                >
                  Remove
                </button>
              </article>
            ))}
          </div>
          <aside className="order-summary">
            <h3>Order summary</h3>
            <div>
              <span>Subtotal</span>
              <strong>${s.cart.subtotal.toFixed(2)}</strong>
            </div>
            <Link className="primary-button" to="/checkout">
              Checkout
            </Link>
          </aside>
        </div>
      </State>
    </main>
  );
}

function Checkout() {
  const s = useShop();
  const navigate = useNavigate();
  const customer = s.customers.find((c) => c.id === s.customerId);
  const [address, setAddress] = useState(customer?.address || "");
  const [payment, setPayment] = useState("card");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => setAddress(customer?.address || ""), [customer]);
  const submit = async (e) => {
    e.preventDefault();
    setLoading(true);
    setError("");
    try {
      const order = await api.checkout({
        customer_id: s.customerId,
        address,
        payment_method: payment,
        idempotency_key: crypto.randomUUID(),
      });
      await s.refreshCart();
      navigate(`/confirmation/${order.order_id}`, { state: { order } });
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };
  return (
    <main className="shop-page narrow">
      <h2>Checkout</h2>
      {error && <div className="error-state">{error}</div>}
      <State empty={!s.cart.items.length}>
        <form className="checkout-layout" onSubmit={submit}>
          <div>
            <label>
              Delivery address
              <textarea
                required
                value={address}
                onChange={(e) => setAddress(e.target.value)}
              />
            </label>
            <fieldset>
              <legend>Payment method</legend>
              {[
                ["card", "Card"],
                ["upi", "UPI"],
                ["cod", "Cash on delivery"],
              ].map(([value, label]) => (
                <label key={value}>
                  <input
                    type="radio"
                    name="payment"
                    value={value}
                    checked={payment === value}
                    onChange={(e) => setPayment(e.target.value)}
                  />
                  {label}
                </label>
              ))}
            </fieldset>
          </div>
          <aside className="order-summary">
            <h3>Payment summary</h3>
            <strong>${s.cart.subtotal.toFixed(2)}</strong>
            <button
              className="primary-button"
              disabled={loading || !address.trim()}
            >
              {loading ? "Placing order…" : "Place order"}
            </button>
          </aside>
        </form>
      </State>
    </main>
  );
}

function Confirmation() {
  const { orderId } = useParams();
  const s = useShop();
  const location = useLocation();
  const [order, setOrder] = useState(location.state?.order || null);
  const [loading, setLoading] = useState(!location.state?.order);
  const [error, setError] = useState("");
  useEffect(() => {
    if (location.state?.order) return;
    const c = new AbortController();
    api
      .getOrder(s.customerId, orderId, c.signal)
      .then(setOrder)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [location.state, s.customerId, orderId]);
  if (loading)
    return (
      <main className="confirmation">
        <div className="page-state">Loading order…</div>
      </main>
    );
  if (error)
    return (
      <main className="confirmation">
        <div className="page-state error-state">{error}</div>
      </main>
    );
  if (!order)
    return (
      <main className="confirmation">
        <div className="page-state">Order not found.</div>
      </main>
    );
  return (
    <main className="confirmation">
      <div className="success-mark">✓</div>
      <p className="eyebrow">Thank you</p>
      <h2>Order placed successfully</h2>
      <p>Order #{order.order_id}</p>
      <div className="confirmation-grid">
        {order.items.map((i) => (
          <div key={i.product_id}>
            <span>
              {i.name} × {i.quantity}
            </span>
            <strong>${(i.price * i.quantity).toFixed(2)}</strong>
          </div>
        ))}
      </div>
      <div className="confirmation-total">
        <strong>Total</strong>
        <b>${order.total.toFixed(2)}</b>
      </div>
      <p className={order.payment_status === "paid" ? "paid" : "cod"}>
        {order.payment_status === "paid"
          ? "Payment successful"
          : "Pay on delivery"}
      </p>
      <p>Estimated delivery: {order.estimated_delivery_date}</p>
      <div className="confirmation-actions">
        <Link className="primary-button" to="/orders">
          View my orders
        </Link>
        <button
          className="secondary-button"
          onClick={() => s.openChat(order.order_id)}
        >
          Need help? Chat with ShopAssist
        </button>
      </div>
    </main>
  );
}

function Developer({ order, onChanged }) {
  const [status, setStatus] = useState("processing");
  const [days, setDays] = useState(0);
  const [error, setError] = useState("");
  const advance = async () => {
    setError("");
    try {
      await api.advanceOrder(
        status === "delivered"
          ? {
              order_id: order.order_id,
              to_status: "delivered",
              delivered_days_ago: days,
            }
          : { order_id: order.order_id, to_status: status },
      );
      onChanged();
    } catch (e) {
      setError(e.message);
    }
  };
  return (
    <aside className="developer-panel">
      <strong>Developer: order lifecycle</strong>
      <div>
        <select
          aria-label="Order status"
          value={status}
          onChange={(e) => setStatus(e.target.value)}
        >
          <option>processing</option>
          <option>shipped</option>
          <option>delivered</option>
        </select>
        {status === "delivered" && (
          <label>
            Days ago{" "}
            <input
              type="number"
              min="0"
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
            />
          </label>
        )}
        <button onClick={advance}>Advance</button>
      </div>
      {error && <small>{error}</small>}
    </aside>
  );
}

function Orders() {
  const s = useShop();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const load = useCallback(() => {
    const c = new AbortController();
    setLoading(true);
    api
      .getOrders(s.customerId, c.signal)
      .then(setItems)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message);
      })
      .finally(() => {
        if (!c.signal.aborted) setLoading(false);
      });
    return () => c.abort();
  }, [s.customerId]);
  useEffect(() => {
    const abort = load();
    return abort;
  }, [load]);
  return (
    <main className="shop-page narrow">
      <h2>My orders</h2>
      <State loading={loading} error={error} empty={!items.length}>
        <div className="orders-list">
          {items.map((o) => (
            <article className="order-row" key={o.order_id}>
              <div>
                <span>Order #{o.order_id}</span>
                <h3>{o.items.map((i) => i.name).join(", ")}</h3>
              </div>
              <span className={`status-badge ${o.status}`}>{o.status}</span>
              <strong>${o.total.toFixed(2)}</strong>
              <button
                className="secondary-button"
                onClick={() => s.openChat(o.order_id, o.items?.[0]?.name)}
              >
                Get help
              </button>
              {import.meta.env.VITE_DEV_MODE === "true" && (
                <Developer order={o} onChanged={load} />
              )}
            </article>
          ))}
        </div>
      </State>
    </main>
  );
}

export default function StoreApp() {
  const [customers, setCustomers] = useState([]);
  const [customerId, setCustomerId] = useState(1);
  const [cart, setCart] = useState({ items: [], subtotal: 0 });
  const [chatOpen, setChatOpen] = useState(false);
  const [focus, setFocus] = useState(null);
  const [messages, setMessages] = useState([]);
  const [orders, setOrders] = useState([]);
  const [products, setProducts] = useState([]);
  const [summary, setSummary] = useState(null);
  const [quick, setQuick] = useState([]);
  const [tools, setTools] = useState([]);
  const [typing, setTyping] = useState(false);
  const [ended, setEnded] = useState(false);
  const [chatError, setChatError] = useState("");
  const [session, setSession] = useState(freshSession);
  const refreshCart = useCallback(
    async (signal) => {
      const c = await api.getCart(customerId, signal);
      setCart(c);
    },
    [customerId],
  );
  const refreshOrders = useCallback(async () => {
    setOrders(await api.getOrders(customerId));
  }, [customerId]);
  useEffect(() => {
    const c = new AbortController();
    api
      .getCustomers(c.signal)
      .then(setCustomers)
      .catch((e) => {
        if (e.name !== "AbortError") setChatError(e.message);
      });
    refreshCart(c.signal).catch(() => {});
    refreshOrders().catch(() => {});
    return () => c.abort();
  }, [customerId, refreshCart, refreshOrders]);
  const apply = (r) => {
    setMessages((x) => [
      ...x,
      {
        role: "bot",
        text: r.reply,
        timestamp: new Date(),
        orders: r.orders || [],
      },
    ]);
    setOrders(r.orders || []);
    setProducts(r.products || []);
    setSummary(r.summary_card || null);
    setFocus(r.focus || null);
    setQuick(r.quick_replies || []);
    setTools(r.tools_used || []);
    setEnded(Boolean(r.conversation_ended));
  };
  const openChat = useCallback(
    async (orderId, productName = "") => {
      setChatOpen(true);
      setEnded(false);
      setProducts([]);
      setSummary(null);
      setTyping(true);
      setChatError("");
      try {
        const r = await api.startChat(
          session,
          customerId,
          orderId ? { order_id: orderId } : null,
        );
        setMessages([
          {
            role: "bot",
            text: r.reply,
            timestamp: new Date(),
            orders: r.orders || [],
          },
        ]);
        setOrders(r.orders || []);
        setQuick(r.quick_replies || []);
        setFocus(
          orderId
            ? {
                ...(r.focus || {}),
                order_id: orderId,
                name:
                  productName ||
                  orders.find((order) => order.order_id === orderId)?.items?.[0]
                    ?.name,
              }
            : null,
        );
      } catch (e) {
        setChatError(e.message);
      } finally {
        setTyping(false);
      }
    },
    [session, customerId],
  );
  const submit = useCallback(
    async (input) => {
      const button = typeof input === "string" ? null : input;
      const m = String(button?.value || input || "").trim();
      if (!m || typing) return;
      setMessages((x) => [
        ...x,
        { role: "customer", text: m, timestamp: new Date() },
      ]);
      setTyping(true);
      setChatError("");
      setQuick([]);
      try {
        apply(await api.sendMessage(session, customerId, m, button));
        await refreshOrders();
        await refreshCart();
      } catch (e) {
        setChatError(e.message);
      } finally {
        setTyping(false);
      }
    },
    [typing, ended, session, customerId, apply, refreshOrders, refreshCart],
  );
  const newChat = useCallback(async () => {
    await api.resetSession(session).catch(() => {});
    const next = freshSession();
    setSession(next);
    setMessages([]);
    setProducts([]);
    setSummary(null);
    setQuick([]);
    setTools([]);
    setFocus(null);
    setEnded(false);
    setTyping(true);
    try {
      const r = await api.startChat(next, customerId);
      setMessages([
        {
          role: "bot",
          text: r.reply,
          timestamp: new Date(),
          orders: r.orders || [],
        },
      ]);
      setOrders(r.orders || []);
      setQuick(r.quick_replies || []);
      setFocus(null);
    } catch (e) {
      setChatError(e.message);
    } finally {
      setTyping(false);
    }
  }, [session, customerId]);
  const value = useMemo(
    () => ({
      customers,
      customerId,
      setCustomerId,
      cart,
      refreshCart,
      openChat,
    }),
    [customers, customerId, cart, refreshCart, openChat],
  );
  return (
    <ShopContext.Provider value={value}>
      <BrowserRouter>
        <Header />
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/products/:id" element={<ProductDetail />} />
          <Route path="/cart" element={<Cart />} />
          <Route path="/checkout" element={<Checkout />} />
          <Route path="/confirmation/:orderId" element={<Confirmation />} />
          <Route path="/orders" element={<Orders />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
        {chatOpen && (
          <ChatWidget
            close={() => setChatOpen(false)}
            messages={messages}
            orders={orders}
            products={products}
            summaryCard={summary}
            quickReplies={quick}
            toolsUsed={tools}
            typing={typing}
            ended={ended}
            error={chatError}
            customers={customers}
            customerId={customerId}
            onCustomerChange={setCustomerId}
            onSubmit={submit}
            onNewChat={newChat}
            focus={focus}
            onClearFocus={newChat}
          />
        )}{" "}
        {!chatOpen && (
          <button className="chat-launcher" onClick={() => openChat()}>
            <span className="launcher-spark">✦</span>
            <span>Need a hand?</span>
            <b>↗</b>
          </button>
        )}
      </BrowserRouter>
    </ShopContext.Provider>
  );
}
