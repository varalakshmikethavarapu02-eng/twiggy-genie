import { useEffect, useState } from "react";
import { listOrders } from "../../api";
import type { OrderResponse } from "../../api";

interface OrdersScreenProps {
  token: string;
  refreshKey: number;
  onDiscover: () => void;
}

export default function OrdersScreen({ token, refreshKey, onDiscover }: OrdersScreenProps) {
  const [orders, setOrders] = useState<OrderResponse[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  async function load() {
    setLoading(true); setError("");
    try { setOrders(await listOrders(token)); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Could not load orders."); }
    finally { setLoading(false); }
  }

  useEffect(() => { void load(); }, [token, refreshKey]);

  useEffect(() => {
    const active = orders.some((order) => !["DELIVERED", "CANCELLED"].includes(order.status));
    if (!active) return;
    const timer = window.setInterval(() => {
      listOrders(token)
        .then(setOrders)
        .catch((caught) => setError(caught instanceof Error ? caught.message : "Order status could not be refreshed."));
    }, 15_000);
    return () => window.clearInterval(timer);
  }, [orders, token]);

  return <div className="orders-page"><header className="screen-heading"><div><p className="eyebrow">ORDER HISTORY</p><h1>Your orders</h1></div></header>
    {loading && <div className="state-card" role="status">Loading orders…</div>}
    {!loading && error && <p className="form-error page-error" role="alert">{error}</p>}
    {!loading && !error && orders.length === 0 && <div className="empty-cart"><div className="empty-cart-mark" aria-hidden="true">◇</div><h2>No orders yet</h2><p>Your first meal is one browse away.</p><button type="button" className="button button-primary" onClick={onDiscover}>Find food</button></div>}
    <div className="order-list">{orders.map((order) => {
      const lifecycle = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
      const cancelled = order.status === "CANCELLED";
      const currentIndex = lifecycle.indexOf(order.status);
      const events = order.status_history.length ? order.status_history : [{ status: order.status, changed_at: order.placed_at, note: null }];
      return <article className="order-history-card" key={order.id}><header><div><p className="eyebrow">ORDER #{order.id}</p><h2>{order.restaurant_name}</h2></div><strong>₹{order.total.toFixed(2)}</strong></header><div className="order-status-line"><span className={`status-badge status-${order.status.toLowerCase().replaceAll("_", "-")}`}>{order.status.replaceAll("_", " ")}</span><span>{order.eta_minutes != null ? `${order.eta_minutes} min ETA` : new Date(order.placed_at).toLocaleString()}</span></div>
        <ol className="order-timeline" aria-label={`Order ${order.id} status timeline`}>{lifecycle.filter((status) => !cancelled || status !== "DELIVERED").map((status, index) => {
          const event = events.find((item) => item.status === status);
          const done = !cancelled && currentIndex >= index;
          return <li key={status} className={done ? "done" : ""}><span aria-hidden="true">{done ? "✓" : index + 1}</span><div><strong>{status.replaceAll("_", " ")}</strong><small>{event ? `${new Date(event.changed_at).toLocaleString()}${event.note ? ` · ${event.note}` : ""}` : "Not yet reached"}</small></div></li>;
        })}{cancelled && <li className="cancelled"><span aria-hidden="true">×</span><div><strong>Cancelled</strong><small>{events.find((item) => item.status === "CANCELLED")?.note ?? "Order cancelled"}</small></div></li>}</ol>
        <div className="order-items">{order.items.map((item) => <span key={item.dish_id}>{item.quantity} × {item.dish_name}</span>)}</div></article>;
    })}</div>
  </div>;
}
