import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";
import {
  ApiError,
  chat,
  getCart,
  isRecord,
  login,
  orderFromResult,
  removeCartItem,
  signup,
  updateCartQuantity,
} from "./api";
import type { CartResponse, GenieChatResponse, LanguageChoice, OrderSummary, StructuredResult, ToolActivity } from "./api";

type Message = {
  id: string;
  role: "user" | "assistant";
  text: string;
  activity?: ToolActivity[];
  results?: StructuredResult[];
};

type Preview = {
  restaurant_name?: string;
  items?: Array<{ dish_name?: string; quantity?: number; line_total?: number }>;
  subtotal?: number;
  delivery_fee?: number;
  total?: number;
  eta_minutes?: number;
  expires_at?: string;
  has_live_confirmation: boolean;
};

type SpeechRecognitionResultEvent = Event & {
  results: ArrayLike<ArrayLike<{ transcript: string }>>;
};

type SpeechRecognitionErrorEvent = Event & { error: string };

interface RecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionResultEvent) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEvent) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

interface RecognitionConstructor {
  new (): RecognitionLike;
}

const formatMoney = (amount?: number) =>
  typeof amount === "number"
    ? new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 2 }).format(amount)
    : "—";

const unwrap = (value: unknown): Record<string, unknown> | undefined => {
  if (!isRecord(value)) return;
  if (isRecord(value.result)) return value.result;
  return value;
};

function previewFrom(result: StructuredResult): Preview | undefined {
  if (result.tool !== "preview_order") return;
  const data = unwrap(result.data);
  if (!data) return;
  return {
    restaurant_name: typeof data.restaurant_name === "string" ? data.restaurant_name : undefined,
    items: Array.isArray(data.items) ? data.items as Preview["items"] : [],
    subtotal: typeof data.subtotal === "number" ? data.subtotal : undefined,
    delivery_fee: typeof data.delivery_fee === "number" ? data.delivery_fee : undefined,
    total: typeof data.total === "number" ? data.total : undefined,
    eta_minutes: typeof data.eta_minutes === "number" ? data.eta_minutes : undefined,
    expires_at: typeof data.expires_at === "string" ? data.expires_at : undefined,
    // The browser never receives or sends this capability to place the order.
    has_live_confirmation: typeof data.confirmation_id === "string" && data.confirmation_id.length > 0,
  };
}

function stripConfirmationCapability(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stripConfirmationCapability);
  if (!isRecord(value)) return value;
  return Object.fromEntries(
    Object.entries(value)
      .filter(([key]) => key !== "confirmation_id")
      .map(([key, nested]) => [key, stripConfirmationCapability(nested)]),
  );
}

function conversationStorageKey(email: string): string {
  return `twiggy-genie:conversation:${email.toLowerCase()}`;
}

function resultOrder(result: StructuredResult): OrderSummary | undefined {
  const direct = orderFromResult(result);
  if (direct) return direct;
  const nested = unwrap(result.data);
  if (!nested || typeof nested.id !== "number") return;
  return nested as unknown as OrderSummary;
}

function mealTime(now = new Date()): string {
  const hour = now.getHours();
  if (hour >= 5 && hour < 11) return "breakfast";
  if (hour >= 11 && hour < 16) return "lunch";
  if (hour >= 16 && hour < 19) return "a snack";
  return "dinner";
}

function languageTag(language: LanguageChoice): string {
  if (language === "hi" || language === "hinglish") return "hi-IN";
  return "en-IN";
}

function toolLabel(name: string): string {
  const labels: Record<string, string> = {
    search_restaurants: "Searching restaurants",
    get_menu: "Fetching menu",
    add_to_cart: "Adding item to cart",
    view_cart: "Checking your cart",
    preview_order: "Preparing order preview",
    place_order: "Placing confirmed order",
    track_order: "Checking order status",
    cancel_order: "Cancelling order",
  };
  return labels[name] ?? name.replaceAll("_", " ");
}

function AuthScreen({ onAuthenticated }: { onAuthenticated: (token: string, email: string) => void }) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (mode === "signup") {
        await signup({ name, email, password });
      }
      const result = await login({ email, password });
      onAuthenticated(result.access_token, email.trim().toLowerCase());
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Sign in failed. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="auth-shell">
      <section className="auth-art" aria-label="Twiggy Genie welcome">
        <div className="brand brand-light"><span className="brand-mark">t</span><span>twiggy<span className="brand-genie">genie</span></span></div>
        <div className="auth-art-copy">
          <span className="eyebrow">GOOD FOOD, GOOD MOOD</span>
          <h1>Your next<br />great meal<br /><em>starts here.</em></h1>
          <p>Tell Genie what you’re craving. We’ll find the food, handle the details, and leave the final yes to you.</p>
        </div>
        <div className="food-stamp" aria-hidden="true"><span>fresh</span><strong>♥</strong><span>for you</span></div>
      </section>
      <section className="auth-form-side">
        <div className="auth-mobile-brand brand"><span className="brand-mark">t</span><span>twiggy<span className="brand-genie">genie</span></span></div>
        <div className="auth-card">
          <span className="eyebrow">YOUR FOOD COMPANION</span>
          <h2>{mode === "login" ? "Welcome back" : "Let’s get you started"}</h2>
          <p className="muted">{mode === "login" ? "Sign in and tell us what sounds good." : "Create your account and find your next favourite."}</p>
          <form onSubmit={submit} className="auth-fields">
            {mode === "signup" && (
              <label>Your name<input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} required /></label>
            )}
            <label>Email<input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required /></label>
            <label>Password<input type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} value={password} onChange={(event) => setPassword(event.target.value)} minLength={8} required /></label>
            {error && <p className="inline-error" role="alert">{error}</p>}
            <button className="button button-primary button-wide" type="submit" disabled={busy}>
              {busy ? "One moment…" : mode === "login" ? "Sign in" : "Create account"}<span aria-hidden="true">→</span>
            </button>
          </form>
          <p className="auth-switch">
            {mode === "login" ? "New to Twiggy?" : "Already have an account?"}{" "}
            <button type="button" className="text-button" onClick={() => { setMode(mode === "login" ? "signup" : "login"); setError(""); }}>
              {mode === "login" ? "Create account" : "Sign in"}
            </button>
          </p>
          <p className="auth-note"><span>●</span> Your details stay protected with Twiggy.</p>
        </div>
      </section>
    </main>
  );
}

function ToolActivityList({ activity }: { activity: ToolActivity[] }) {
  if (!activity.length) return null;
  return (
    <div className="activity-list" aria-label="Tool activity">
      {activity.map((item, index) => (
        <div className={`activity-item activity-${item.status}`} key={`${item.tool}-${index}`}>
          <span className="activity-dot" aria-hidden="true">{item.status === "completed" ? "✓" : item.status === "error" ? "!" : "·"}</span>
          <span>{toolLabel(item.tool)}{item.status === "completed" ? " complete" : item.status === "confirmation_required" ? " — waiting for your confirmation" : item.status === "error" ? " — needs attention" : ""}</span>
        </div>
      ))}
    </div>
  );
}

function StructuredCards({ results, onTrack }: { results: StructuredResult[]; onTrack: (orderId: number) => void }) {
  return <div className="result-stack">{results.map((result, index) => {
    const data = unwrap(result.data);
    if (result.tool === "preview_order" && data) {
      const items = Array.isArray(data.items) ? data.items as Array<Record<string, unknown>> : [];
      return (
        <section className="preview-card" aria-label="Order preview" key={`${result.tool}-${index}`}>
          <div className="preview-head"><span className="preview-icon">▣</span><div><span className="eyebrow">REVIEW BEFORE CHECKOUT</span><h3>Order preview</h3></div><span className="preview-clock">⌁ {typeof data.eta_minutes === "number" ? `${data.eta_minutes} min` : "ETA ready"}</span></div>
          {typeof data.restaurant_name === "string" && <p className="preview-restaurant">{data.restaurant_name}</p>}
          <div className="preview-items">{items.map((item, itemIndex) => <div className="preview-line" key={`${String(item.dish_id ?? itemIndex)}-${itemIndex}`}><span>{String(item.dish_name ?? "Dish")} <small>× {String(item.quantity ?? 1)}</small></span><strong>{formatMoney(typeof item.line_total === "number" ? item.line_total : undefined)}</strong></div>)}</div>
          <div className="preview-totals"><span>Subtotal</span><span>{formatMoney(typeof data.subtotal === "number" ? data.subtotal : undefined)}</span><span>Delivery</span><span>{formatMoney(typeof data.delivery_fee === "number" ? data.delivery_fee : undefined)}</span><strong>Total</strong><strong>{formatMoney(typeof data.total === "number" ? data.total : undefined)}</strong></div>
          <div className="preview-safety"><span>✓</span><p>This is only a preview. Nothing has been ordered yet.</p></div>
        </section>
      );
    }

    if ((result.tool === "place_order" || result.tool === "track_order") && data && typeof data.id === "number") {
      const order = data as unknown as OrderSummary;
      return (
        <section className="order-card" key={`${result.tool}-${index}`}>
          <div className="order-card-mark">✓</div>
          <div className="order-card-main"><span className="eyebrow">{result.tool === "place_order" ? "ORDER CONFIRMED" : "ORDER STATUS"}</span><h3>{order.restaurant_name ?? `Order #${order.id}`}</h3><p>Order #{order.id} · {order.status.replaceAll("_", " ")}</p></div>
          {typeof order.total === "number" && <strong>{formatMoney(order.total)}</strong>}
          {result.tool === "place_order" && <button type="button" className="button button-small button-quiet" onClick={() => onTrack(order.id)}>Track order</button>}
        </section>
      );
    }

    if (result.tool === "search_restaurants" && data && Array.isArray(data.items)) {
      const items = data.items as Array<Record<string, unknown>>;
      return <div className="restaurant-results" key={`${result.tool}-${index}`}>
        {items.slice(0, 5).map((item) => <article className="restaurant-chip" key={String(item.id)}><span className="restaurant-art">{String(item.name ?? "F").slice(0, 1).toUpperCase()}</span><span><strong>{String(item.name ?? "Restaurant")}</strong><small>{String(item.cuisine ?? "")}{item.city ? ` · ${String(item.city)}` : ""}</small></span><span className="restaurant-rating">★ {typeof item.rating === "number" ? item.rating.toFixed(1) : "—"}</span></article>)}
      </div>;
    }

    if (result.tool === "get_menu" && data && Array.isArray(data.dishes)) {
      const dishes = data.dishes as Array<Record<string, unknown>>;
      return <div className="menu-results" key={`${result.tool}-${index}`}><span className="eyebrow">MENU PICKS</span>{dishes.slice(0, 6).map((dish) => <div className="menu-line" key={String(dish.id)}><span className={`veg-mark ${dish.veg_type === "veg" ? "veg" : "nonveg"}`} aria-label={String(dish.veg_type ?? "dish")} /><span className="menu-name"><strong>{String(dish.name)}</strong><small>{dish.jain_friendly ? "Jain friendly" : "Freshly prepared"}</small></span><strong>{formatMoney(typeof dish.price === "number" ? dish.price : undefined)}</strong></div>)}</div>;
    }

    return <div className="result-note" key={`${result.tool}-${index}`}>Live {toolLabel(result.tool).toLowerCase()} result received.</div>;
  })}</div>;
}

function CartPanel({
  cart,
  token,
  busy,
  preview,
  onCart,
  onMutate,
  onError,
}: {
  cart: CartResponse | null;
  token: string;
  busy: boolean;
  preview: Preview | null;
  onCart: (cart: CartResponse) => void;
  onMutate: () => void;
  onError: (message: string) => void;
}) {
  async function changeQuantity(dishId: string, quantity: number) {
    onMutate();
    try {
      const updated = quantity <= 0 ? await removeCartItem(token, dishId) : await updateCartQuantity(token, dishId, quantity);
      onCart(updated);
    } catch (caught) {
      onError(caught instanceof Error ? caught.message : "Cart update failed.");
    }
  }

  return (
    <aside className="cart-panel" aria-label="Your cart">
      <div className="cart-title"><div><span className="eyebrow">READY WHEN YOU ARE</span><h2>Your cart <span>{cart?.item_count ?? 0}</span></h2></div><span className="cart-bag" aria-hidden="true">▱</span></div>
      {cart?.restaurant_name && <p className="cart-restaurant">{cart.restaurant_name}{cart.restaurant_is_open === false && <span className="closed-tag">Closed</span>}</p>}
      {!cart?.items?.length ? <div className="cart-empty"><div className="empty-dish" aria-hidden="true">◌</div><strong>Your cart is taking a little nap.</strong><p>Ask Genie to find something lovely.</p></div> : (
        <div className="cart-items">{cart.items.map((item) => <article className="cart-item" key={item.dish_id}>
          <span className={`veg-mark ${item.veg_type === "veg" ? "veg" : "nonveg"}`} aria-label={`${item.veg_type} dish`} />
          <div className="cart-item-info"><strong>{item.dish_name}</strong><small>{formatMoney(item.unit_price)} each</small></div>
          <div className="quantity-control"><button type="button" aria-label={`Remove one ${item.dish_name}`} disabled={busy} onClick={() => void changeQuantity(item.dish_id, item.quantity - 1)}>−</button><span>{item.quantity}</span><button type="button" aria-label={`Add one ${item.dish_name}`} disabled={busy} onClick={() => void changeQuantity(item.dish_id, item.quantity + 1)}>+</button></div>
        </article>)}</div>
      )}
      <div className="cart-summary">
        <div><span>Subtotal</span><strong>{formatMoney(cart?.subtotal ?? 0)}</strong></div>
        <div><span>Delivery</span><span>{preview ? formatMoney(preview.delivery_fee) : "Shown at preview"}</span></div>
        <div className="cart-total"><span>{preview ? "Preview total" : "Current total"}</span><strong>{preview ? formatMoney(preview.total) : formatMoney(cart?.subtotal ?? 0)}</strong></div>
        {!preview && <small>Final charges are confirmed in your order preview.</small>}
      </div>
      <div className="cart-footer"><span className="cart-secure">♧</span><span>Checkout stays in your hands. Genie always asks first.</span></div>
    </aside>
  );
}

function weatherLabel(code: number): string {
  if ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82].includes(code)) return "rainy";
  if ([71, 73, 75, 77, 85, 86].includes(code)) return "snowy";
  if ([95, 96, 99].includes(code)) return "stormy";
  if ([0, 1].includes(code)) return "clear";
  if ([2, 3, 45, 48].includes(code)) return "cloudy or foggy";
  return "weather conditions available";
}

export default function App() {
  const [auth, setAuth] = useState<{ token: string; email: string } | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [lastOrder, setLastOrder] = useState<OrderSummary>();
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [cartBusy, setCartBusy] = useState(false);
  const [error, setError] = useState("");
  const [language, setLanguage] = useState<LanguageChoice>("auto");
  const [listening, setListening] = useState(false);
  const [speakReplies, setSpeakReplies] = useState(false);
  const [groupInfo, setGroupInfo] = useState(false);
  const [weatherBusy, setWeatherBusy] = useState(false);
  const [weatherNote, setWeatherNote] = useState("");
  const [clock, setClock] = useState(() => new Date());
  const conversationEnd = useRef<HTMLDivElement>(null);
  const recognition = useRef<RecognitionLike | null>(null);

  const meal = useMemo(() => mealTime(clock), [clock]);

  useEffect(() => {
    const timer = window.setInterval(() => setClock(new Date()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    conversationEnd.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, busy]);

  useEffect(() => {
    if (!auth) return;
    try {
      sessionStorage.setItem(conversationStorageKey(auth.email), JSON.stringify({
        messages,
        conversationId,
        preview,
        lastOrder,
      }));
    } catch {
      // The server remains the authoritative conversation store if storage is unavailable.
    }
  }, [auth, conversationId, lastOrder, messages, preview]);

  useEffect(() => () => {
    recognition.current?.stop();
    window.speechSynthesis?.cancel();
  }, []);

  async function refreshCart(token = auth?.token) {
    if (!token) return;
    setCartBusy(true);
    try {
      setCart(await getCart(token));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not load your cart.");
    } finally {
      setCartBusy(false);
    }
  }

  async function onAuthenticated(token: string, email: string) {
    setAuth({ token, email });
    try {
      const saved = sessionStorage.getItem(conversationStorageKey(email));
      const state = saved ? JSON.parse(saved) : undefined;
      setMessages(Array.isArray(state?.messages) ? state.messages as Message[] : []);
      setConversationId(typeof state?.conversationId === "string" ? state.conversationId : undefined);
      setPreview(isRecord(state?.preview) ? state.preview as unknown as Preview : null);
      setLastOrder(isRecord(state?.lastOrder) ? state.lastOrder as unknown as OrderSummary : undefined);
    } catch {
      setMessages([]);
      setConversationId(undefined);
      setPreview(null);
      setLastOrder(undefined);
    }
    setError("");
    await refreshCart(token);
  }

  function speak(text: string) {
    if (!speakReplies || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = languageTag(language);
    window.speechSynthesis.speak(utterance);
  }

  async function sendMessage(text: string) {
    const clean = text.trim();
    if (!auth || !clean || busy) return;
    setError("");
    setDraft("");
    setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "user", text: clean }]);
    setBusy(true);
    try {
      const languageInstruction = language === "hi"
        ? "[Reply naturally in Hindi. User message follows.] "
        : language === "hinglish"
          ? "[Reply naturally in Hinglish, code-switching Hindi and English. User message follows.] "
          : language === "en"
            ? "[Reply in English. User message follows.] "
            : "";
      const result: GenieChatResponse = await chat(auth.token, `${languageInstruction}${clean}`, conversationId);
      setConversationId(result.conversation_id);
      setMessages((previous) => [...previous, {
        id: crypto.randomUUID(),
        role: "assistant",
        text: result.response,
        activity: result.tool_activity ?? [],
        results: (result.structured_results ?? []).map((item) => ({
          ...item,
          data: stripConfirmationCapability(item.data),
        })),
      }]);

      const didAdd = result.tool_activity?.some((item) => item.tool === "add_to_cart" && item.status === "completed");
      const didPlace = result.tool_activity?.some((item) => item.tool === "place_order" && item.status === "completed");
      const placeAttemptFinished = result.tool_activity?.some((item) => item.tool === "place_order" && item.status !== "confirmation_required");
      const previewResult = result.structured_results?.find((item) => item.tool === "preview_order" && result.tool_activity?.some((tool) => tool.tool === "preview_order" && tool.status === "completed"));
      if (previewResult) {
        const newPreview = previewFrom(previewResult);
        if (newPreview?.has_live_confirmation) setPreview(newPreview);
      }
      const placed = result.structured_results?.map(resultOrder).find((order) => order !== undefined);
      if (didPlace && placed) {
        setLastOrder(placed);
        setPreview(null);
      }
      if (placeAttemptFinished) setPreview(null);
      if (didAdd || didPlace || result.tool_activity?.some((item) => item.tool === "view_cart" && item.status === "completed")) {
        await refreshCart(auth.token);
      }
      speak(result.response);
    } catch (caught) {
      const message = caught instanceof ApiError
        ? caught.message
        : caught instanceof Error ? caught.message : "Genie could not reply right now.";
      setError(message);
      setMessages((previous) => [...previous, { id: crypto.randomUUID(), role: "assistant", text: "I couldn't complete that just now. Please try again." }]);
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    void sendMessage(draft);
  }

  function startVoice() {
    const voiceWindow = window as unknown as {
      SpeechRecognition?: RecognitionConstructor;
      webkitSpeechRecognition?: RecognitionConstructor;
    };
    const Constructor = voiceWindow.SpeechRecognition ?? voiceWindow.webkitSpeechRecognition;
    if (!Constructor) {
      setError("Speech recognition is not available in this browser. You can still type your order.");
      return;
    }
    try {
      const instance = new Constructor();
      instance.lang = languageTag(language);
      instance.continuous = false;
      instance.interimResults = false;
      instance.onresult = (event) => {
        const transcript = event.results[0]?.[0]?.transcript?.trim();
        if (transcript) void sendMessage(transcript);
      };
      instance.onerror = (event) => {
        const message = event.error === "not-allowed"
          ? "Microphone access was blocked. Allow it in your browser settings or type instead."
          : event.error === "no-speech"
            ? "I didn't hear anything. Try again or type your request."
            : "Voice input had a problem. Please try again or type your request.";
        setError(message);
      };
      instance.onend = () => setListening(false);
      recognition.current = instance;
      setError("");
      setListening(true);
      instance.start();
    } catch {
      setListening(false);
      setError("The microphone could not start. Check browser permissions and try again.");
    }
  }

  async function getWeatherSuggestion() {
    if (!navigator.geolocation) {
      setError("Location is not available in this browser. Weather suggestions are optional.");
      return;
    }
    setWeatherBusy(true);
    setError("");
    navigator.geolocation.getCurrentPosition(async (position) => {
      try {
        const params = new URLSearchParams({
          latitude: String(position.coords.latitude),
          longitude: String(position.coords.longitude),
          current: "temperature_2m,precipitation,weather_code",
          timezone: "auto",
        });
        const response = await fetch(`https://api.open-meteo.com/v1/forecast?${params}`);
        if (!response.ok) throw new Error("Weather service unavailable");
        const weather = await response.json();
        const current = weather.current;
        if (typeof current?.temperature_2m !== "number" || typeof current?.weather_code !== "number") {
          throw new Error("Weather data unavailable");
        }
        const condition = weatherLabel(current.weather_code);
        const precipitation = typeof current.precipitation === "number" ? current.precipitation : undefined;
        const note = `Open-Meteo current conditions: ${condition}, ${current.temperature_2m}°C${precipitation === undefined ? "" : `, precipitation ${precipitation} mm`}. Suggest a suitable ${meal} meal; don't assume more than these current readings.`;
        setWeatherNote(`${condition} · ${current.temperature_2m}°C${precipitation === undefined ? "" : ` · ${precipitation} mm rain`}`);
        await sendMessage(note);
      } catch {
        setError("Current weather couldn't be loaded. You can still ask Genie for a meal idea.");
      } finally {
        setWeatherBusy(false);
      }
    }, (geoError) => {
      setWeatherBusy(false);
      setError(geoError.code === geoError.PERMISSION_DENIED
        ? "Location permission was declined. Weather suggestions are optional."
        : "Location wasn't available. You can still ask Genie for a meal idea.");
    }, { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 });
  }

  async function updateCart(cartValue: CartResponse) {
    setCart(cartValue);
    setPreview(null);
  }

  function logout() {
    recognition.current?.stop();
    window.speechSynthesis?.cancel();
    if (auth) sessionStorage.removeItem(conversationStorageKey(auth.email));
    setAuth(null);
    setMessages([]);
    setConversationId(undefined);
    setCart(null);
    setPreview(null);
    setLastOrder(undefined);
    setError("");
  }

  if (!auth) return <AuthScreen onAuthenticated={(token, email) => void onAuthenticated(token, email)} />;

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="Twiggy Genie home"><span className="brand-mark">t</span><span>twiggy<span className="brand-genie">genie</span></span></a>
        <div className="topbar-center"><span className="status-pulse" /> Your food companion <span className="topbar-divider">·</span> a little help with {meal}</div>
        <div className="topbar-actions"><button type="button" className="group-entry" onClick={() => setGroupInfo(true)}><span>↗</span> Group order</button><button type="button" className="account-chip" onClick={logout} title={`Sign out ${auth.email}`}><span className="avatar">{auth.email.slice(0, 1).toUpperCase()}</span><span className="account-email">{auth.email}</span><span aria-hidden="true">⌄</span></button></div>
      </header>

      <main className="workspace" id="home">
        <section className="conversation-panel" aria-label="Chat with Twiggy Genie">
          <div className="conversation-heading"><div><span className="eyebrow">GOOD TO SEE YOU</span><h1>What sounds <em>delicious?</em></h1><p>Tell me what you’re craving. I’ll find it, and you stay in charge.</p></div><div className="genie-avatar" aria-hidden="true"><span>t</span><i>✦</i></div></div>
          {messages.length === 0 ? (
            <div className="welcome-stage">
              <div className="welcome-copy"><span className="welcome-spark">✳</span><div><strong>Hi there, hungry human.</strong><p>Try “Find me a cosy vegetarian dinner in Bangalore” or just tell me what you’re in the mood for.</p></div></div>
              <div className="suggestion-row">
                <button type="button" className="suggestion-card" onClick={() => setDraft(`Find me a lovely ${meal} option`)}><span className="suggestion-emoji">☀</span><span><strong>Feeling hungry?</strong><small>Ideas for {meal}</small></span><span className="suggestion-arrow">↗</span></button>
                <button type="button" className="suggestion-card" onClick={() => setDraft("Show me a few popular vegetarian restaurants nearby") }><span className="suggestion-emoji">⌕</span><span><strong>Explore nearby</strong><small>Browse restaurants</small></span><span className="suggestion-arrow">↗</span></button>
                <button type="button" className="suggestion-card" onClick={() => setDraft("I want something warm and comforting") }><span className="suggestion-emoji">♨</span><span><strong>Comfort food</strong><small>Follow your craving</small></span><span className="suggestion-arrow">↗</span></button>
              </div>
            </div>
          ) : (
            <div className="message-list" aria-live="polite">
              {messages.map((message) => <article className={`message message-${message.role}`} key={message.id}>
                {message.role === "assistant" && <div className="message-avatar">t</div>}
                <div className="message-content"><div className="message-bubble">{message.text}</div>{message.activity && <ToolActivityList activity={message.activity} />}{message.results && <StructuredCards results={message.results} onTrack={(orderId) => void sendMessage(`Use track_order for order_id ${orderId} and tell me its current status.`)} />}</div>
              </article>)}
              {busy && <article className="message message-assistant"><div className="message-avatar">t</div><div className="typing-bubble"><span /><span /><span /><small>Genie is thinking</small></div></article>}
              <div ref={conversationEnd} />
            </div>
          )}

          {preview?.has_live_confirmation && <div className="confirm-bar"><div><span className="confirm-check">✓</span><span><strong>Your preview is ready</strong><small>Review the details above. Nothing is placed until you confirm.</small></span></div><button className="button button-confirm" type="button" onClick={() => void sendMessage("I confirm")} disabled={busy}>Confirm & place order <span>→</span></button></div>}
          {lastOrder && <div className="order-toast" role="status"><span>✓</span><div><strong>Order #{lastOrder.id} is in!</strong><small>{lastOrder.status.replaceAll("_", " ")} · {lastOrder.restaurant_name ?? "Twiggy Genie"}</small></div><button className="text-button" onClick={() => void sendMessage(`Use track_order for order_id ${lastOrder.id} and tell me its current status.`)}>Track it</button></div>}

          <div className="composer-area">
            {error && <p className="composer-error" role="alert">{error}<button type="button" aria-label="Dismiss error" onClick={() => setError("")}>×</button></p>}
            {weatherNote && <div className="weather-note"><span>◉</span> Weather context used: {weatherNote}</div>}
            <form className="composer" onSubmit={handleSubmit}>
              <button type="button" className={`mic-button ${listening ? "mic-listening" : ""}`} aria-label={listening ? "Listening" : "Speak your request"} title="Speak your request" onClick={startVoice} disabled={busy || listening}><MicIcon />{listening && <span className="mic-wave" />}</button>
              <textarea aria-label="Your message" placeholder={listening ? "Listening…" : "Tell Genie what you’re craving…"} value={draft} onChange={(event) => setDraft(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void sendMessage(draft); } }} rows={1} disabled={busy} />
              <button type="submit" className="send-button" aria-label="Send message" disabled={busy || !draft.trim()}><span>↑</span></button>
            </form>
            <div className="composer-tools"><div className="language-tool"><span aria-hidden="true">文</span><label className="sr-only" htmlFor="language-choice">Conversation language</label><select id="language-choice" value={language} onChange={(event) => setLanguage(event.target.value as LanguageChoice)}><option value="auto">Auto language</option><option value="en">English</option><option value="hi">हिन्दी</option><option value="hinglish">Hinglish</option></select></div><button type="button" className={`text-tool ${speakReplies ? "tool-active" : ""}`} aria-pressed={speakReplies} onClick={() => { if (!("speechSynthesis" in window)) { setError("Spoken replies are not available in this browser."); return; } setSpeakReplies(!speakReplies); }}>◖ {speakReplies ? "Voice replies on" : "Read replies aloud"}</button><button type="button" className="text-tool weather-button" onClick={() => void getWeatherSuggestion()} disabled={weatherBusy || busy}>{weatherBusy ? "Checking weather…" : "Weather-aware idea"}</button><span className="composer-hint">Enter to send · Shift + Enter for a new line</span></div>
          </div>
        </section>
        <CartPanel cart={cart} token={auth.token} busy={cartBusy || busy} preview={preview} onCart={(updated) => void updateCart(updated)} onMutate={() => setPreview(null)} onError={setError} />
      </main>

      {groupInfo && <div className="modal-backdrop" role="presentation" onClick={() => setGroupInfo(false)}><section className="group-modal" role="dialog" aria-modal="true" aria-labelledby="group-title" onClick={(event) => event.stopPropagation()}><button type="button" aria-label="Close group-order information" className="modal-close" onClick={() => setGroupInfo(false)}>×</button><span className="group-illustration">◎</span><span className="eyebrow">GOOD THINGS ARE BETTER TOGETHER</span><h2 id="group-title">Group ordering is on our roadmap</h2><p>The current backend keeps carts private to each signed-in person. We haven’t enabled shared carts yet, so this button won’t expose or mix anyone’s order.</p><div className="group-flow"><strong>Our secure next step</strong><span>1. Owner creates a time-limited invite.</span><span>2. Each participant signs in and adds to a separate contribution cart.</span><span>3. Owner reviews the combined preview and confirms once.</span></div><button type="button" className="button button-primary button-wide" onClick={() => setGroupInfo(false)}>Got it</button></section></div>}
      <footer className="app-footer"><span>Made for the moments between “what should we eat?” and “that was delicious.”</span><span>Powered by Twiggy Genie <i>✦</i></span></footer>
    </div>
  );
}

function MicIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 14.2a3.2 3.2 0 0 0 3.2-3.2V5.8a3.2 3.2 0 1 0-6.4 0V11a3.2 3.2 0 0 0 3.2 3.2Z" /><path d="M6.8 10.7V11a5.2 5.2 0 0 0 10.4 0v-.3M12 16.2V20m-3.5 0h7" /></svg>;
}
