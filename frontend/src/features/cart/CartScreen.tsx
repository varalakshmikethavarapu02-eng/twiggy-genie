import { useEffect, useState } from "react";
import { clearCart, placeOrder, previewOrder, removeCartItem, updateCartQuantity } from "../../api";
import type { CartResponse, CheckoutPreviewResponse, OrderResponse, UserProfile } from "../../api";

interface CartScreenProps {
  token: string;
  cart: CartResponse | null;
  profile: UserProfile;
  onCart: (cart: CartResponse) => void;
  onOrderPlaced: (order: OrderResponse) => void;
  onDiscover: () => void;
}

export default function CartScreen({ token, cart, profile, onCart, onOrderPlaced, onDiscover }: CartScreenProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<CheckoutPreviewResponse | null>(null);

  useEffect(() => setPreview(null), [cart]);

  async function mutate(dishId: string, quantity: number) {
    setBusy(true); setError("");
    try {
      const updated = quantity <= 0 ? await removeCartItem(token, dishId) : await updateCartQuantity(token, dishId, quantity);
      onCart(updated);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Could not update cart."); }
    finally { setBusy(false); }
  }

  async function clear() {
    setBusy(true); setError("");
    try { onCart(await clearCart(token)); setPreview(null); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Could not clear cart."); }
    finally { setBusy(false); }
  }

  async function createPreview() {
    setBusy(true); setError("");
    try { setPreview(await previewOrder(token, profile.address ?? undefined)); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Could not preview checkout."); }
    finally { setBusy(false); }
  }

  async function confirm() {
    if (!preview) return;
    setBusy(true); setError("");
    try {
      const order = await placeOrder(token, preview.confirmation_id, profile.address ?? undefined);
      onOrderPlaced(order);
      setPreview(null);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Could not place order."); }
    finally { setBusy(false); }
  }

  return <div className="cart-page"><header className="screen-heading"><div><p className="eyebrow">YOUR ORDER</p><h1>Cart</h1></div>{cart?.items.length ? <button type="button" className="text-danger" disabled={busy} onClick={() => void clear()}>Clear cart</button> : null}</header>
    {error && <p className="form-error page-error" role="alert">{error}</p>}
    {!cart?.items.length ? <div className="empty-cart"><div className="empty-cart-mark" aria-hidden="true">◇</div><h2>Your cart is empty</h2><p>Browse restaurants and add something delicious.</p><button type="button" className="button button-primary" onClick={onDiscover}>Explore restaurants</button></div> : <div className="cart-layout"><section className="cart-items-card"><div className="cart-restaurant-line"><strong>{cart.restaurant_name}</strong><span>{cart.restaurant_is_open ? "Open" : "Closed"}</span></div>{cart.items.map((item) => <article className="cart-line" key={item.dish_id}><span className="cart-dish-mark" aria-hidden="true">{item.dish_name.slice(0, 1)}</span><div><strong>{item.dish_name}</strong><small>₹{item.unit_price.toFixed(2)} each</small></div><div className="quantity-control"><button type="button" aria-label={`Decrease ${item.dish_name}`} disabled={busy} onClick={() => void mutate(item.dish_id, item.quantity - 1)}>−</button><span>{item.quantity}</span><button type="button" aria-label={`Increase ${item.dish_name}`} disabled={busy} onClick={() => void mutate(item.dish_id, item.quantity + 1)}>+</button></div><strong>₹{item.line_total.toFixed(2)}</strong></article>)}</section>
      <aside className="checkout-card"><p className="eyebrow">BILL DETAILS</p><div><span>Subtotal</span><strong>₹{cart.subtotal.toFixed(2)}</strong></div>{preview && <><div><span>Delivery</span><strong>₹{preview.delivery_fee.toFixed(2)}</strong></div><div className="checkout-total"><span>Total</span><strong>₹{preview.total.toFixed(2)}</strong></div>{preview.eta_minutes != null && <p>Estimated arrival: {preview.eta_minutes} min</p>}</>}<button type="button" className="button button-primary button-wide" disabled={busy || !cart.restaurant_is_open} onClick={() => preview ? void confirm() : void createPreview()}>{busy ? "Updating…" : preview ? "Place order" : "Review order"}</button>{preview && <><p className="preview-confirmation">Please confirm. This preview expires at {new Date(preview.expires_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}.</p><button type="button" className="text-button" disabled={busy} onClick={() => setPreview(null)}>Edit / cancel preview</button></>}</aside></div>}</div>;
}
