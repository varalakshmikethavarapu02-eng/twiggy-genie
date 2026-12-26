import { useEffect, useRef, useState } from "react";
import { ApiError, chat, getCart, getProfile, isRecord } from "./api";
import type { CartResponse, GenieChatResponse, LanguageChoice, OrderSummary, StructuredResult, ToolActivity, UserProfile } from "./api";
import { readTheme, storeTheme } from "./app/theme";
import AppShell from "./app/AppShell";
import AuthScreen from "./features/auth/AuthScreen";
import OnboardingScreen from "./features/onboarding/OnboardingScreen";
import ProfileScreen from "./features/profile/ProfileScreen";
import HomeScreen from "./features/discovery/HomeScreen";
import RestaurantMenu from "./features/discovery/RestaurantMenu";
import CartScreen from "./features/cart/CartScreen";
import OrdersScreen from "./features/orders/OrdersScreen";
import GenieWorkspace from "./features/genie/GenieWorkspace";

interface Message {
  id: string;
  role: "user" | "assistant";
  text: string;
  activity?: ToolActivity[];
  results?: StructuredResult[];
}

interface Preview {
  has_live_confirmation: boolean;
}

const conversationKey = (email: string) => `twiggy-genie:conversation:${email.toLowerCase()}`;
const stripConfirmation = (value: unknown): unknown => {
  if (Array.isArray(value)) return value.map(stripConfirmation);
  if (!isRecord(value)) return value;
  return Object.fromEntries(Object.entries(value).filter(([key]) => key !== "confirmation_id").map(([key, nested]) => [key, stripConfirmation(nested)]));
};

export default function AppRedesign() {
  const [auth, setAuth] = useState<{ token: string; email: string } | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [route, setRoute] = useState(() => window.location.hash.replace(/^#\/?/, "") || "login");
  const [theme, setTheme] = useState(readTheme);
  const [messages, setMessages] = useState<Message[]>([]);
  const [conversationId, setConversationId] = useState<string>();
  const [cart, setCart] = useState<CartResponse | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [lastOrder, setLastOrder] = useState<OrderSummary>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [language, setLanguage] = useState<LanguageChoice>("auto");
  const [orderRefresh, setOrderRefresh] = useState(0);
  const [listening, setListening] = useState(false);
  const [speakReplies, setSpeakReplies] = useState(false);
  const [weatherBusy, setWeatherBusy] = useState(false);
  const [weatherNote, setWeatherNote] = useState("");
  const recognitionRef = useRef<{ stop(): void } | null>(null);
  const normalizedRoute = (hash: string) => hash.replace(/^#\/?/, "").split("?")[0] || "login";
  const [authReady, setAuthReady] = useState(false);

  const navigate = (next: string, replace = false) => {
    const hash = `#/${next}`;
    if (window.location.hash === hash) {
      setRoute(next);
      return;
    }
    if (replace) window.history.replaceState({}, "", hash); else window.history.pushState({}, "", hash);
    setRoute(next);
  };

  const toggleTheme = () => setTheme((current) => {
    const next = current === "light" ? "dark" : "light";
    storeTheme(next);
    return next;
  });

  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  useEffect(() => {
    const sync = () => setRoute(normalizedRoute(window.location.hash));
    window.addEventListener("popstate", sync);
    window.addEventListener("hashchange", sync);
    return () => { window.removeEventListener("popstate", sync); window.removeEventListener("hashchange", sync); };
  }, []);

  useEffect(() => {
    if (!auth && route !== "login") navigate("login", true);
    else if (auth && profile && route === "login") navigate(profile.onboarding_completed ? "app" : "onboarding", true);
    else if (auth && profile && !profile.onboarding_completed && route !== "onboarding") navigate("onboarding", true);
  }, [auth, profile, route]);

  useEffect(() => {
    if (!auth) return;
    try { sessionStorage.setItem(conversationKey(auth.email), JSON.stringify({ messages, conversationId, lastOrder })); } catch { /* conversation storage is optional */ }
  }, [auth, messages, conversationId, lastOrder]);

  useEffect(() => {
    return () => {
      try { recognitionRef.current?.stop(); } catch { /* browser may already have released the recognition object */ }
      try { window.speechSynthesis?.cancel(); } catch { /* speech synthesis is optional */ }
    };
  }, []);

  async function refreshCart(token = auth?.token) {
    if (!token) return;
    try { setCart(await getCart(token)); } catch (caught) { setError(caught instanceof Error ? caught.message : "Could not load cart."); }
  }

  async function onAuthenticated(token: string, email: string) {
    const userProfile = await getProfile(token);
    try {
      localStorage.setItem("twiggy-genie:auth-token", token);
      localStorage.setItem("twiggy-genie:auth-email", email.trim().toLowerCase());
    } catch { /* browser storage can be disabled; the in-memory session still works */ }
    setError("");
    setProfile(userProfile);
    setAuth({ token, email });
    navigate(userProfile.onboarding_completed ? "app" : "onboarding", true);
    try {
      const saved = sessionStorage.getItem(conversationKey(email));
      const state = saved ? JSON.parse(saved) : undefined;
      setMessages(Array.isArray(state?.messages) ? state.messages : []);
      setConversationId(typeof state?.conversationId === "string" ? state.conversationId : undefined);
      setPreview(null);
      setLastOrder(isRecord(state?.lastOrder) ? state.lastOrder as OrderSummary : undefined);
    } catch { setMessages([]); setConversationId(undefined); setPreview(null); setLastOrder(undefined); }
    await refreshCart(token);
  }

  async function sendMessage(text: string, confirming = false) {
    const clean = text.trim();
    if (!auth || !clean || busy) return;
    setError("");
    if (!confirming) setPreview(null);
    setMessages((current) => [...current, { id: crypto.randomUUID(), role: "user", text: clean }]);
    setBusy(true);
    try {
      const instruction = language === "hi" ? "[Reply naturally in Hindi. User message follows.] " : language === "hinglish" ? "[Reply naturally in Hinglish. User message follows.] " : language === "en" ? "[Reply in English. User message follows.] " : "";
      const result: GenieChatResponse = await chat(auth.token, `${instruction}${clean}`, conversationId);
      setConversationId(result.conversation_id);
      setMessages((current) => [...current, {
        id: crypto.randomUUID(), role: "assistant", text: result.response,
        activity: result.tool_activity ?? [],
        results: (result.structured_results ?? []).map((item) => ({ ...item, data: stripConfirmation(item.data) })),
      }]);
      const previewResult = result.structured_results?.find((item) => item.tool === "preview_order");
      const previewData = previewResult && isRecord(previewResult.data) ? previewResult.data : undefined;
      const previewActivity = result.tool_activity?.some((item) => item.tool === "preview_order" && item.status === "completed");
      const unexpired = typeof previewData?.expires_at !== "string" || Date.parse(previewData.expires_at) > Date.now();
      if (previewActivity && typeof previewData?.confirmation_id === "string" && unexpired) setPreview({ has_live_confirmation: true });
      const didPlace = result.tool_activity?.some((item) => item.tool === "place_order" && item.status === "completed");
      if (didPlace) {
        const placed = result.structured_results?.map((item) => isRecord(item.data) && typeof item.data.id === "number" ? item.data as unknown as OrderSummary : undefined).find(Boolean);
        if (placed) setLastOrder(placed);
        setPreview(null);
        setOrderRefresh((value) => value + 1);
      }
      await refreshCart(auth.token);
      speak(result.response);
    } catch (caught) {
      const message = caught instanceof ApiError ? caught.message : caught instanceof Error ? caught.message : "Genie could not reply right now.";
      setError(message);
      setMessages((current) => [...current, { id: crypto.randomUUID(), role: "assistant", text: "I couldn't complete that just now. Please try again." }]);
    } finally { setBusy(false); }
  }

  function logout() {
    recognitionRef.current?.stop();
    window.speechSynthesis?.cancel();
    try {
      if (auth) sessionStorage.removeItem(conversationKey(auth.email));
      localStorage.removeItem("twiggy-genie:auth-token");
      localStorage.removeItem("twiggy-genie:auth-email");
    } catch { /* auth state is cleared in memory even when storage is unavailable */ }
    setAuth(null); setProfile(null); setMessages([]); setConversationId(undefined); setCart(null); setPreview(null); setLastOrder(undefined); setError(""); navigate("login", true);
  }

  function languageTag(): string {
    if (language === "hi" || language === "hinglish") return "hi-IN";
    return "en-IN";
  }

  function speak(text: string) {
    if (!speakReplies || !("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = languageTag();
    window.speechSynthesis.speak(utterance);
  }

  function startVoice() {
    const voiceWindow = window as unknown as { SpeechRecognition?: RecognitionConstructor; webkitSpeechRecognition?: RecognitionConstructor };
    const Constructor = voiceWindow.SpeechRecognition ?? voiceWindow.webkitSpeechRecognition;
    if (!Constructor) {
      setError("Speech recognition is not available in this browser. You can still type your order.");
      return;
    }
    try {
      const instance = new Constructor();
      instance.lang = languageTag();
      instance.continuous = false;
      instance.interimResults = false;
      instance.onresult = (event) => {
        const transcript = event.results[0]?.[0]?.transcript?.trim();
        if (transcript) void sendMessage(transcript);
      };
      instance.onerror = (event) => {
        setError(event.error === "not-allowed" ? "Microphone access was blocked. Allow it in your browser settings or type instead." : event.error === "no-speech" ? "I didn't hear anything. Try again or type your request." : "Voice input had a problem. Please try again or type your request.");
      };
      instance.onend = () => setListening(false);
      recognitionRef.current = instance;
      setListening(true);
      instance.start();
    } catch {
      setListening(false);
      setError("The microphone could not start. Check browser permissions and try again.");
    }
  }

  function toggleSpeak() {
    if (!("speechSynthesis" in window)) {
      setError("Spoken replies are not available in this browser.");
      return;
    }
    setSpeakReplies((current) => !current);
  }

  function getWeatherSuggestion() {
    if (!navigator.geolocation) {
      setError("Location is not available in this browser. Weather suggestions are optional.");
      return;
    }
    setWeatherBusy(true);
    navigator.geolocation.getCurrentPosition(async (position) => {
      try {
        const params = new URLSearchParams({ latitude: String(position.coords.latitude), longitude: String(position.coords.longitude), current: "temperature_2m,precipitation,weather_code", timezone: "auto" });
        const response = await fetch(`https://api.open-meteo.com/v1/forecast?${params}`);
        if (!response.ok) throw new Error("Weather service unavailable");
        const weather = await response.json();
        const current = weather.current;
        if (typeof current?.temperature_2m !== "number" || typeof current?.weather_code !== "number") throw new Error("Weather data unavailable");
        const rainy = [51,53,55,56,57,61,63,65,66,67,80,81,82].includes(current.weather_code);
        const stormy = [95,96,99].includes(current.weather_code);
        const clear = [0,1].includes(current.weather_code);
        const condition = rainy ? "rainy" : stormy ? "stormy" : clear ? "clear" : "weather conditions available";
        setWeatherNote(`${condition} · ${current.temperature_2m}°C`);
        await sendMessage(`Open-Meteo current conditions: ${condition}, ${current.temperature_2m}°C. Suggest a suitable meal; don't assume more than these readings.`);
      } catch { setError("Current weather couldn't be loaded. You can still ask Genie for a meal idea."); }
      finally { setWeatherBusy(false); }
    }, (geoError) => {
      setWeatherBusy(false);
      setError(geoError.code === geoError.PERMISSION_DENIED ? "Location permission was declined. Weather suggestions are optional." : "Location wasn't available. You can still ask Genie for a meal idea.");
    }, { enableHighAccuracy: false, timeout: 10_000, maximumAge: 300_000 });
  }

  useEffect(() => {
    if (!auth) return;
    let active = true;
    getCart(auth.token)
      .then((nextCart) => { if (active) setCart(nextCart); })
      .catch((caught) => { if (active) setError(caught instanceof Error ? caught.message : "Could not load your cart from the backend."); });
    return () => { active = false; };
  }, [auth?.token, route]);

  useEffect(() => {
    let token: string | null = null;
    let email: string | undefined;
    try {
      token = localStorage.getItem("twiggy-genie:auth-token");
      email = localStorage.getItem("twiggy-genie:auth-email")?.trim().toLowerCase();
    } catch {
      setAuthReady(true);
      return;
    }
    if (!token || !email) {
      setAuthReady(true);
      return;
    }
    let active = true;
    getProfile(token)
      .then((userProfile) => {
        if (!active) return;
        setProfile(userProfile);
        setAuth({ token, email });
        try {
          const saved = sessionStorage.getItem(conversationKey(email));
          const state = saved ? JSON.parse(saved) : undefined;
          setMessages(Array.isArray(state?.messages) ? state.messages : []);
          setConversationId(typeof state?.conversationId === "string" ? state.conversationId : undefined);
          setLastOrder(isRecord(state?.lastOrder) ? state.lastOrder as OrderSummary : undefined);
        } catch { /* conversation restoration is optional */ }
      })
      .catch((caught) => {
        if (!active) return;
        // Only credentials rejected by the API are invalid. A network outage
        // should not silently destroy a session that may still be valid.
        if (caught instanceof ApiError && [401, 403].includes(caught.status)) {
          try {
            localStorage.removeItem("twiggy-genie:auth-token");
            localStorage.removeItem("twiggy-genie:auth-email");
          } catch { /* storage may be unavailable */ }
          setAuth(null);
          setProfile(null);
        } else {
          setError("Your saved session could not be verified. Sign in again; the saved session has been kept on this device.");
        }
      })
      .finally(() => { if (active) setAuthReady(true); });
    return () => { active = false; };
  }, []);

  if (!authReady) return <main className="phase-page" aria-live="polite"><span>Restoring your session…</span></main>;
  if (!auth) return <AuthScreen onAuthenticated={onAuthenticated} theme={theme} onToggleTheme={toggleTheme} notice={error} />;
  if (!profile) return <main className="phase-page" aria-live="polite"><span>Loading your profile…</span></main>;
  if (route === "onboarding") return <OnboardingScreen token={auth.token} profile={profile} theme={theme} onToggleTheme={toggleTheme} onComplete={(updated) => { setProfile(updated); navigate("app", true); }} />;

  const restaurantId = route.startsWith("restaurant/") ? route.slice("restaurant/".length) : undefined;

  return <AppShell route={route} cartCount={cart?.item_count ?? 0} profileName={profile.name} theme={theme} onNavigate={(next) => navigate(next)} onTheme={toggleTheme} onLogout={logout}>
    {route === "app" && <HomeScreen token={auth.token} profile={profile} onRestaurant={(id) => navigate(`restaurant/${id}`)} onGenie={() => navigate("genie")} />}
    {restaurantId && <RestaurantMenu token={auth.token} restaurantId={restaurantId} profile={profile} cart={cart} onCart={(updated) => { setCart(updated); setPreview(null); }} onBack={() => navigate("app")} onCartPage={() => navigate("cart")} />}
    {route === "cart" && <CartScreen token={auth.token} cart={cart} profile={profile} onCart={(updated) => { setCart(updated); setPreview(null); }} onOrderPlaced={(order) => { setLastOrder(order as unknown as OrderSummary); setCart(null); setPreview(null); setOrderRefresh((value) => value + 1); void refreshCart(auth.token); navigate("orders"); }} onDiscover={() => navigate("app")} />}
    {route === "orders" && <OrdersScreen token={auth.token} refreshKey={orderRefresh} onDiscover={() => navigate("app")} />}
    {route === "genie" && <GenieWorkspace cart={cart} lastOrder={lastOrder} messages={messages.map((message) => ({ id: message.id, role: message.role, text: message.text, activity: message.activity, results: message.results }))} busy={busy} error={error} previewAvailable={Boolean(preview?.has_live_confirmation)} language={language} onLanguage={setLanguage} onSend={(text) => void sendMessage(text)} onConfirm={() => void sendMessage("I confirm", true)} onDismissError={() => setError("")} onTrackCart={() => navigate("cart")} listening={listening} speakReplies={speakReplies} weatherBusy={weatherBusy} weatherNote={weatherNote} onStartVoice={startVoice} onToggleSpeak={toggleSpeak} onWeather={getWeatherSuggestion} />}
    {route === "profile" && <ProfileScreen token={auth.token} profile={profile} theme={theme} onToggleTheme={toggleTheme} onBack={() => navigate("app")} onSaved={setProfile} />}
  </AppShell>;
}

interface SpeechRecognitionEventLike extends Event { results: ArrayLike<ArrayLike<{ transcript: string }>> }
interface SpeechRecognitionErrorLike extends Event { error: string }
interface RecognitionLike { lang: string; continuous: boolean; interimResults: boolean; onresult: ((event: SpeechRecognitionEventLike) => void) | null; onerror: ((event: SpeechRecognitionErrorLike) => void) | null; onend: (() => void) | null; start(): void; stop(): void }
interface RecognitionConstructor { new (): RecognitionLike }
