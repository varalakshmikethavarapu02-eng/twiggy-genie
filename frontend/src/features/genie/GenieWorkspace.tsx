import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import ReactMarkdown from "react-markdown";
import type { CartResponse, LanguageChoice, OrderSummary, ToolActivity } from "../../api";

export interface GenieMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  activity?: ToolActivity[];
  results?: Array<{ tool: string; data: unknown }>;
}

interface GenieWorkspaceProps {
  cart: CartResponse | null;
  lastOrder?: OrderSummary;
  messages: GenieMessage[];
  busy: boolean;
  error: string;
  previewAvailable: boolean;
  language: LanguageChoice;
  onLanguage: (language: LanguageChoice) => void;
  onSend: (text: string) => void;
  onConfirm: () => void;
  onDismissError: () => void;
  onTrackCart: () => void;
  listening: boolean;
  speakReplies: boolean;
  weatherBusy: boolean;
  weatherNote: string;
  onStartVoice: () => void;
  onToggleSpeak: () => void;
  onWeather: () => void;
}

function activityLabel(tool: string): string {
  const labels: Record<string, string> = {
    search_restaurants: "Searched restaurants",
    search_dishes: "Searched dishes",
    get_restaurant_menu: "Loaded restaurant menu",
    get_menu: "Loaded restaurant menu",
    get_cart: "Checked your cart",
    add_to_cart: "Updated your cart",
    update_cart: "Updated your cart",
    preview_order: "Prepared checkout preview",
    place_order: "Placed your order",
    track_order: "Checked order status",
  };
  return labels[tool] ?? tool.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

function resultSummary(result: { tool: string; data: unknown }): string | null {
  if (result.tool === "preview_order") return "A checkout preview is shown below.";
  if (result.tool === "place_order") return "The confirmed order is shown below.";
  if (result.tool === "track_order") return "The latest order status is included in Genie’s reply.";
  if (result.tool === "get_cart" || result.tool === "add_to_cart" || result.tool === "update_cart") return "Your live cart panel has been refreshed.";
  if (result.tool.includes("menu") || result.tool.includes("restaurant") || result.tool.includes("dish")) return "Live catalog results are reflected in Genie’s reply.";
  return null;
}

export default function GenieWorkspace({ cart, lastOrder, messages, busy, error, previewAvailable, language, onLanguage, onSend, onConfirm, onDismissError, onTrackCart, listening, speakReplies, weatherBusy, weatherNote, onStartVoice, onToggleSpeak, onWeather }: GenieWorkspaceProps) {
  const [draft, setDraft] = useState("");
  const [groupInfo, setGroupInfo] = useState(false);
  const [mobileCartOpen, setMobileCartOpen] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!draft.trim() || busy) return;
    onSend(draft);
    setDraft("");
  }

  return <div className="genie-workspace">
    <section className="genie-conversation" aria-label="Genie conversation">
      <header className="genie-header"><div><p className="eyebrow">AI FOOD ASSISTANT</p><h1>Genie</h1></div><div className="genie-header-actions"><button type="button" className="genie-quiet-button" onClick={() => setGroupInfo(true)}>Group order</button><span className="genie-status"><i /> Ready</span><button type="button" className="genie-mobile-cart-toggle" aria-expanded={mobileCartOpen} onClick={() => setMobileCartOpen((open) => !open)}>Cart · {cart?.item_count ?? 0}</button></div></header>
      {mobileCartOpen && <aside className="genie-mobile-cart"><CartContents cart={cart} onTrackCart={onTrackCart} /></aside>}
      <div className="genie-messages" aria-live="polite">
        {messages.length === 0 && <div className="genie-empty"><span>✦</span><h2>What would you like to eat?</h2><p>Ask for suggestions, add dishes, check your cart or preview an order.</p><div className="genie-suggestions">{["Suggest a spicy vegetarian dinner under ₹300", "Show my cart", "Find Jain-friendly restaurants nearby"].map((suggestion) => <button type="button" key={suggestion} onClick={() => onSend(suggestion)}>{suggestion}</button>)}</div></div>}
        {lastOrder && <div className="genie-order-toast" role="status">Order #{lastOrder.id} is in! {lastOrder.restaurant_name ? `From ${lastOrder.restaurant_name}.` : ""}</div>}
        {messages.map((message) => <article className={`genie-message ${message.role}`} key={message.id}>
          {message.role === "assistant" && <span className="genie-message-mark" aria-label="Genie">G</span>}
          <div className="genie-message-content">
            <div className="genie-message-bubble">{message.role === "assistant" ? <ReactMarkdown>{message.text}</ReactMarkdown> : <p>{message.text}</p>}</div>
            {message.activity && message.activity.length > 0 && <details className="genie-activity-card">
              <summary><span>Activity</span><span>{message.activity.length} {message.activity.length === 1 ? "step" : "steps"}</span></summary>
              <ul>{message.activity.map((item, index) => <li className={`trace-${item.status}`} key={`${item.tool}-${index}`}><i aria-hidden="true">{item.status === "completed" ? "✓" : item.status === "error" ? "!" : item.status === "confirmation_required" ? "⌑" : "·"}</i><span>{activityLabel(item.tool)}</span><small>{item.status.replaceAll("_", " ")}</small></li>)}</ul>
              {message.results?.map((result, index) => {
                const summary = resultSummary(result);
                return summary ? <p className="genie-activity-result" key={`${result.tool}-${index}`}>{summary}</p> : null;
              })}
            </details>}
            {message.results?.map((result, index) => {
              const data = result.data && typeof result.data === "object" ? result.data as Record<string, unknown> : {};
              const items = Array.isArray(data.items) ? data.items as Array<Record<string, unknown>> : [];
              if (result.tool === "preview_order") return <section className="genie-result-card preview-card" key={`${result.tool}-${index}`}><h3>Order preview</h3><p>This is only a preview. Nothing has been ordered yet.</p>{typeof data.restaurant_name === "string" && <strong>{data.restaurant_name}</strong>}{items.map((item, itemIndex) => <div className="genie-result-line" key={`${String(item.dish_id ?? itemIndex)}`}><span>{String(item.dish_name ?? "Item")} × {String(item.quantity ?? 1)}</span>{typeof item.line_total === "number" && <strong>₹{item.line_total.toFixed(2)}</strong>}</div>)}{typeof data.total === "number" && <div className="genie-result-total"><span>Total</span><strong>₹{data.total.toFixed(2)}</strong></div>}</section>;
              if (result.tool === "place_order" && typeof data.id === "number") return <section className="genie-result-card order-card" key={`${result.tool}-${index}`}><h3>Order #{data.id} is in!</h3><p>{typeof data.restaurant_name === "string" ? data.restaurant_name : "Your order"}{typeof data.status === "string" ? ` · ${data.status}` : ""}</p></section>;
              return null;
            })}
          </div>
        </article>)}
        {busy && <article className="genie-message assistant"><span className="genie-message-mark" aria-hidden="true">G</span><div className="genie-thinking" role="status">Genie is thinking<span aria-hidden="true">•••</span></div></article>}
        <div ref={endRef} />
      </div>
      {previewAvailable && <div className="genie-confirm"><div><strong>Order preview ready</strong><small>Nothing is placed until you confirm.</small></div><button type="button" className="button button-primary" disabled={busy} onClick={onConfirm}>Confirm &amp; place order</button></div>}
      {error && <p className="genie-error" role="alert">{error}<button type="button" aria-label="Dismiss error" onClick={onDismissError}>×</button></p>}
      {weatherNote && <p className="genie-weather-note" role="status">Weather context used: {weatherNote}</p>}
      <form className="genie-composer" onSubmit={submit}>
        <label className="sr-only" htmlFor="genie-language">Conversation language</label><select id="genie-language" aria-label="Conversation language" value={language} onChange={(event) => onLanguage(event.target.value as LanguageChoice)}><option value="auto">Auto</option><option value="en">English</option><option value="hi">हिन्दी</option><option value="hinglish">Hinglish</option></select>
        <textarea aria-label="Your message" value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); submit(event as unknown as FormEvent); } }} placeholder="Tell Genie what you want…" rows={2} disabled={busy} />
        <button type="button" className={listening ? "mic-button mic-listening" : "mic-button"} aria-label={listening ? "Listening" : "Speak your request"} onClick={onStartVoice} disabled={busy}>{listening ? "●" : "🎙"}{listening && <span className="mic-wave" />}</button><button type="submit" className="send-button" aria-label="Send message" disabled={busy || !draft.trim()}>↑</button>
        <div className="genie-composer-tools"><button type="button" className="genie-quiet-button" onClick={onToggleSpeak} aria-pressed={speakReplies}>{speakReplies ? "Spoken replies on" : "Spoken replies off"}</button><button type="button" className="genie-quiet-button" onClick={onWeather} disabled={weatherBusy}>{weatherBusy ? "Getting weather…" : "Weather meal idea"}</button></div>
      </form>
    </section>
    <aside className="genie-cart"><CartContents cart={cart} onTrackCart={onTrackCart} /></aside>
    {groupInfo && <div className="genie-modal-backdrop" onClick={() => setGroupInfo(false)}><section className="genie-group-modal" role="dialog" aria-modal="true" aria-labelledby="group-order-title" onClick={(event) => event.stopPropagation()}><button type="button" className="genie-modal-close" aria-label="Close" onClick={() => setGroupInfo(false)}>×</button><span aria-hidden="true">♧</span><h2 id="group-order-title">Shared carts are coming soon</h2><p>We haven’t enabled shared carts yet, so each person’s cart remains private. You can still plan together and let one person place the order.</p><div><strong>For now:</strong><span>Everyone chooses their own dishes.</span><span>Owner reviews the combined preview and confirms once.</span></div><button type="button" className="button button-primary" onClick={() => setGroupInfo(false)}>Got it</button></section></div>}
  </div>;
}

function CartContents({ cart, onTrackCart }: { cart: CartResponse | null; onTrackCart: () => void }) {
  return <><header><div><p className="eyebrow">LIVE CART</p><h2>Your cart <span>{cart?.item_count ?? 0}</span></h2></div><button type="button" onClick={onTrackCart}>View cart</button></header>{!cart?.items.length ? <div className="genie-cart-empty"><span aria-hidden="true">◇</span><strong>No items yet</strong><small>Add a dish and it will appear here.</small></div> : <><div className="genie-cart-items">{cart.items.map((item) => <article key={item.dish_id}><div><strong>{item.dish_name}</strong><small>{item.quantity} × ₹{item.unit_price.toFixed(2)}</small></div><strong>₹{item.line_total.toFixed(2)}</strong></article>)}</div><div className="genie-cart-total"><span>Subtotal</span><strong>₹{cart.subtotal.toFixed(2)}</strong></div></>}</>;
}