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
    }),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new ApiError(body?.detail || "Account creation failed.", response.status);
  }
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
