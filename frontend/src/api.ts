export type LanguageChoice = "auto" | "en" | "hi" | "hinglish";

export interface UserCredentials {
  name?: string;
  email: string;
  password: string;
}

export interface AuthResponse {
  access_token: string;
  token_type: "bearer";
}

export interface UserProfile {
  id: number;
  name: string;
  email: string;
  address: string | null;
  city: string | null;
  latitude: number | null;
  longitude: number | null;
  diet: DietPreference;
  allergens: string[];
  food_dislikes?: string[];
  default_budget: number | null;
  onboarding_completed: boolean;
  created_at: string;
}

export type DietPreference = "veg" | "jain" | "eggetarian" | "nonveg";

export interface UserProfileUpdate {
  name?: string;
  address?: string | null;
  city?: string | null;
  latitude?: number | null;
  longitude?: number | null;
  diet?: DietPreference;
  allergens?: string[];
  food_dislikes?: string[];
  default_budget?: number | null;
  onboarding_completed?: boolean;
}

export interface ToolActivity {
  tool: string;
  status: string;
}

export interface StructuredResult {
  tool: string;
  data: unknown;
}

export interface GenieChatResponse {
  conversation_id: string;
  response: string;
  tool_activity: ToolActivity[];
  structured_results: StructuredResult[];
}

export interface CartItem {
  dish_id: string;
  dish_name: string;
  veg_type: string;
  allergens: string[];
  unit_price: number;
  quantity: number;
  line_total: number;
}

export interface CartResponse {
  restaurant_id: string | null;
  restaurant_name: string | null;
  restaurant_is_open: boolean | null;
  items: CartItem[];
  item_count: number;
  subtotal: number;
  active_diet: string;
  active_allergens: string[];
}

export interface OrderSummary {
  id: number;
  status: string;
  restaurant_name?: string;
  total?: number;
  items?: Array<{ dish_name: string; quantity: number; line_total?: number }>;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function request<T>(
  path: string,
  token: string,
  init: RequestInit = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Authorization", `Bearer ${token}`);
  if (init.body) headers.set("Content-Type", "application/json");
  headers.set("Accept", "application/json");

  let response: Response;
  try {
    response = await fetch(path, { ...init, headers });
  } catch {
    throw new ApiError("Could not reach Twiggy Genie. Check that the backend is running.", 0);
  }

  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = typeof body?.detail === "string" ? body.detail : "The request could not be completed.";
    throw new ApiError(detail, response.status);
  }
  return body as T;
}

export async function login(credentials: UserCredentials): Promise<AuthResponse> {
  const response = await fetch("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ email: credentials.email, password: credentials.password }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(body?.detail || "Sign in failed. Check your details and try again.", response.status);
  }
  return body as AuthResponse;
}

export async function signup(credentials: Required<UserCredentials>): Promise<void> {
  const response = await fetch("/api/auth/signup", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({
      name: credentials.name,
      email: credentials.email,
      password: credentials.password,
      diet: "veg",
      allergens: [],
      food_dislikes: [],
    }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(body?.detail || "Account creation failed.", response.status);
  }
}

export function getProfile(token: string): Promise<UserProfile> {
  return request<UserProfile>("/api/profile", token);
}

export function updateProfile(token: string, updates: UserProfileUpdate): Promise<UserProfile> {
  return request<UserProfile>("/api/profile", token, {
    method: "PATCH",
    body: JSON.stringify(updates),
  });
}

export function chat(
  token: string,
  message: string,
  conversationId?: string,
): Promise<GenieChatResponse> {
  return request<GenieChatResponse>("/api/genie/chat", token, {
    method: "POST",
    body: JSON.stringify({ message, ...(conversationId ? { conversation_id: conversationId } : {}) }),
  });
}

export function getCart(token: string): Promise<CartResponse> {
  return request<CartResponse>("/api/cart", token);
}

export function updateCartQuantity(token: string, dishId: string, quantity: number): Promise<CartResponse> {
  return request<CartResponse>(`/api/cart/items/${encodeURIComponent(dishId)}`, token, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
}

export function removeCartItem(token: string, dishId: string): Promise<CartResponse> {
  return request<CartResponse>(`/api/cart/items/${encodeURIComponent(dishId)}`, token, {
    method: "DELETE",
  });
}

export function orderFromResult(result: StructuredResult | undefined): OrderSummary | undefined {
  if (!result || (result.tool !== "place_order" && result.tool !== "track_order")) return;
  return isRecord(result.data) && typeof result.data.id === "number"
    ? (result.data as unknown as OrderSummary)
    : undefined;
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export interface RestaurantSummary {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  avg_prep_minutes?: number | null;
  distance_km?: number | null;
  travel_minutes?: number | null;
  eta_minutes?: number | null;
  eta_source: string;
}

export interface RestaurantListResponse {
  items: RestaurantSummary[];
  total: number;
}

export interface DishResponse {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  eta_minutes?: number | null;
}

export interface MenuResponse {
  restaurant: RestaurantSummary;
  dishes: DishResponse[];
}

export interface DishSearchItem {
  id: string;
  restaurant_id: string;
  restaurant_name: string | null;
  name: string;
  veg_type: string;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
}

export interface DishSearchResponse {
  items: DishSearchItem[];
  total: number;
}

export interface CheckoutPreviewResponse {
  confirmation_id: string;
  expires_at: string;
  restaurant_id: string;
  restaurant_name: string;
  items: Array<Record<string, unknown>>;
  subtotal: number;
  delivery_fee: number;
  total: number;
  applied_diet: string;
  applied_allergens: string[];
  prep_minutes: number;
  eta_minutes?: number | null;
}

export interface OrderResponse {
  id: number;
  restaurant_id: string;
  restaurant_name: string;
  status: string;
  subtotal: number;
  delivery_fee: number;
  total: number;
  delivery_address?: string | null;
  eta_minutes?: number | null;
  placed_at: string;
  updated_at: string;
  items: Array<{ dish_id: string; dish_name: string; quantity: number; line_total: number }>;
  status_history: Array<{ status: string; note?: string | null; changed_at: string }>;
}

export interface RestaurantFilters {
  q?: string;
  city?: string;
  cuisine?: string;
  veg?: boolean;
  diet?: DietPreference;
  min_rating?: number;
  max_price_band?: number;
  is_open?: boolean;
  sort_by?: "rating" | "eta" | "price_band" | "name" | "id";
  limit?: number;
  offset?: number;
}

export function listRestaurants(token: string, filters: RestaurantFilters = {}): Promise<RestaurantListResponse> {
  const params = new URLSearchParams();
  if (filters.q) params.set("q", filters.q);
  if (filters.city) params.set("city", filters.city);
  if (filters.cuisine) params.set("cuisine", filters.cuisine);
  if (filters.veg !== undefined) params.set("veg", String(filters.veg));
  if (filters.diet) params.set("diet", filters.diet);
  if (filters.min_rating !== undefined) params.set("min_rating", String(filters.min_rating));
  if (filters.max_price_band !== undefined) params.set("max_price_band", String(filters.max_price_band));
  if (filters.is_open !== undefined) params.set("is_open", String(filters.is_open));
  if (filters.sort_by) params.set("sort_by", filters.sort_by);
  if (filters.limit !== undefined) params.set("limit", String(filters.limit));
  if (filters.offset !== undefined) params.set("offset", String(filters.offset));
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return request<RestaurantListResponse>(`/api/restaurants${suffix}`, token);
}

export function getRestaurant(token: string, restaurantId: string): Promise<RestaurantSummary> {
  return request<RestaurantSummary>(`/api/restaurants/${encodeURIComponent(restaurantId)}`, token);
}

export function getRestaurantMenu(token: string, restaurantId: string, filters: { diet?: DietPreference; excludeAllergens?: string[] } = {}): Promise<MenuResponse> {
  const params = new URLSearchParams();
  if (filters.diet) params.set("diet", filters.diet);
  filters.excludeAllergens?.forEach((allergen) => params.append("exclude_allergens", allergen));
  const suffix = params.toString() ? `?${params.toString()}` : "";
  return request<MenuResponse>(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu${suffix}`, token);
}

export function addCartItem(token: string, dishId: string, quantity = 1, clearExisting = false): Promise<CartResponse> {
  return request<CartResponse>("/api/cart/items", token, {
    method: "POST",
    body: JSON.stringify({ dish_id: dishId, quantity, clear_existing: clearExisting }),
  });
}

export function clearCart(token: string): Promise<CartResponse> {
  return request<CartResponse>("/api/cart", token, { method: "DELETE" });
}

export function previewOrder(token: string, deliveryAddress?: string): Promise<CheckoutPreviewResponse> {
  return request<CheckoutPreviewResponse>("/api/orders/preview", token, {
    method: "POST",
    body: JSON.stringify(deliveryAddress ? { delivery_address: deliveryAddress } : {}),
  });
}

export function placeOrder(token: string, confirmationId: string, deliveryAddress?: string): Promise<OrderResponse> {
  return request<OrderResponse>("/api/orders", token, {
    method: "POST",
    body: JSON.stringify({ confirmation_id: confirmationId, ...(deliveryAddress ? { delivery_address: deliveryAddress } : {}) }),
  });
}

export function listOrders(token: string): Promise<OrderResponse[]> {
  return request<OrderResponse[]>("/api/orders", token);
}

export function advanceOrder(token: string, orderId: number): Promise<OrderResponse> {
  return request<OrderResponse>(`/api/orders/${orderId}/advance`, token, { method: "POST" });
}

export function cancelOrder(token: string, orderId: number): Promise<OrderResponse> {
  return request<OrderResponse>(`/api/orders/${orderId}/cancel`, token, { method: "POST" });
}

export function searchDishes(token: string, query: string): Promise<DishSearchResponse> {
  const params = new URLSearchParams({ q: query.trim(), limit: "120" });
  return request<DishSearchResponse>(`/api/dishes/search?${params}`, token);
}
