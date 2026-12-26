import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import AppRedesign from "./AppRedesign";
import * as api from "./api";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    login: vi.fn(),
    signup: vi.fn(),
    getProfile: vi.fn(),
    updateProfile: vi.fn(),
    getCart: vi.fn(),
    chat: vi.fn(),
    updateCartQuantity: vi.fn(),
    removeCartItem: vi.fn(),
    listRestaurants: vi.fn(),
  };
});

const emptyCart: api.CartResponse = {
  restaurant_id: null,
  restaurant_name: null,
  restaurant_is_open: null,
  items: [],
  item_count: 0,
  subtotal: 0,
  active_diet: "veg",
  active_allergens: [],
};

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.history.replaceState({}, "", "/");
  vi.mocked(api.login).mockResolvedValue({ access_token: "hidden-token", token_type: "bearer" });
  vi.mocked(api.getProfile).mockResolvedValue({
    id: 1,
    name: "Sam",
    email: "sam@example.com",
    address: null,
    city: null,
    latitude: null,
    longitude: null,
    diet: "veg",
    allergens: [],
    default_budget: null,
    onboarding_completed: true,
    created_at: "2026-01-01T00:00:00Z",
  });
  vi.mocked(api.getCart).mockResolvedValue(emptyCart);
  vi.mocked(api.chat).mockReset();
  vi.mocked(api.listRestaurants).mockResolvedValue({ items: [], total: 0 });
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => vi.resetAllMocks());

async function signIn() {
  fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sam@example.com" } });
  fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse-battery" } });
  await act(async () => {
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await new Promise((resolve) => setTimeout(resolve, 0));
  });
  const genieButton = screen.getAllByRole("button").find((button) => button.className.startsWith("top-nav-item") && button.textContent?.includes("Genie"));
  if (!genieButton) throw new Error("Genie navigation is missing");
  fireEvent.click(genieButton);
  expect(screen.getByRole("heading", { name: "Genie" })).toBeInTheDocument();
}

describe("Twiggy Genie app", () => {
  it("routes new users through onboarding and requires explicit allergy confirmation", async () => {
    vi.mocked(api.getProfile).mockResolvedValueOnce({
      id: 2,
      name: "New User",
      email: "sam@example.com",
      address: null,
      city: null,
      latitude: null,
      longitude: null,
      diet: "veg",
      allergens: [],
      default_budget: null,
      onboarding_completed: false,
      created_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(api.updateProfile).mockResolvedValue({
      id: 2,
      name: "New User",
      email: "sam@example.com",
      address: null,
      city: null,
      latitude: null,
      longitude: null,
      diet: "veg",
      allergens: [],
      default_budget: null,
      onboarding_completed: true,
      created_at: "2026-01-01T00:00:00Z",
    });
    render(<AppRedesign />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sam@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse-battery" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("heading", { name: "A few things about you" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /review preferences/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("explicitly confirm");
    fireEvent.click(screen.getByLabelText(/i explicitly confirm that i have no known allergies/i));
    fireEvent.click(screen.getByRole("button", { name: /review preferences/i }));
    expect(await screen.findByRole("heading", { name: "Your preferences" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /confirm and save/i }));
    await waitFor(() => expect(api.updateProfile).toHaveBeenCalledWith("hidden-token", expect.objectContaining({
      allergens: [],
      onboarding_completed: true,
    })));
    expect(await screen.findByRole("heading", { name: /what are you craving/i })).toBeInTheDocument();
  });

  it("keeps onboarding incomplete when saving preferences fails", async () => {
    vi.mocked(api.getProfile).mockResolvedValueOnce({
      id: 3, name: "Sam", email: "sam@example.com", address: null, city: null,
      latitude: null, longitude: null, diet: "veg", allergens: [], default_budget: null,
      onboarding_completed: false, created_at: "2026-01-01T00:00:00Z",
    });
    vi.mocked(api.updateProfile).mockRejectedValueOnce(new Error("Save failed"));
    render(<AppRedesign />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sam@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse-battery" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await screen.findByRole("heading", { name: "A few things about you" });
    fireEvent.click(screen.getByLabelText(/i explicitly confirm that i have no known allergies/i));
    fireEvent.click(screen.getByRole("button", { name: /review preferences/i }));
    fireEvent.click(await screen.findByRole("button", { name: /confirm and save/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Save failed");
    expect(screen.getByRole("heading", { name: "A few things about you" })).toBeInTheDocument();
    expect(api.updateProfile).toHaveBeenCalledWith("hidden-token", expect.objectContaining({ onboarding_completed: true }));
  });

  it("toggles and persists the theme preference", async () => {
    render(<AppRedesign />);
    fireEvent.click(screen.getByRole("button", { name: "Switch to dark theme" }));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(window.localStorage.getItem("twiggy-genie:theme")).toBe("dark");
  });

  it("shows authentication errors and does not establish a session", async () => {
    vi.mocked(api.login).mockRejectedValueOnce(new api.ApiError("Incorrect email or password", 401));
    render(<AppRedesign />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sam@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong-password" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password");
    expect(api.getProfile).not.toHaveBeenCalled();
  });

  it("restores a saved session after reload and keeps it when profile verification is temporarily unavailable", async () => {
    window.localStorage.setItem("twiggy-genie:auth-token", "saved-token");
    window.localStorage.setItem("twiggy-genie:auth-email", "sam@example.com");
    vi.mocked(api.getProfile).mockRejectedValueOnce(new api.ApiError("backend unavailable", 0));
    const first = render(<AppRedesign />);
    expect(await screen.findByRole("status")).toHaveTextContent("could not be verified");
    expect(window.localStorage.getItem("twiggy-genie:auth-token")).toBe("saved-token");
    first.unmount();

    vi.mocked(api.getProfile).mockResolvedValueOnce({
      id: 1, name: "Sam", email: "sam@example.com", address: null, city: null, latitude: null, longitude: null,
      diet: "veg", allergens: [], food_dislikes: ["brinjal"], default_budget: null, onboarding_completed: true,
      created_at: "2026-01-01T00:00:00Z",
    });
    render(<AppRedesign />);
    expect(await screen.findByRole("heading", { name: /what are you craving/i })).toBeInTheDocument();
    expect(api.getProfile).toHaveBeenLastCalledWith("saved-token");
    expect(api.login).not.toHaveBeenCalled();
  });

  it("logs out explicitly and removes that account's conversation storage", async () => {
    render(<AppRedesign />);
    await signIn();
    expect(window.sessionStorage.getItem("twiggy-genie:conversation:sam@example.com")).not.toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Log out" }));
    expect(await screen.findByRole("heading", { name: "Welcome back" })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("twiggy-genie:conversation:sam@example.com")).toBeNull();
  });

  it("signs up through the existing API and makes password visibility controllable", async () => {
    vi.mocked(api.getProfile).mockResolvedValueOnce({
      id: 9, name: "Sam", email: "sam@example.com", address: null, city: null, latitude: null, longitude: null,
      diet: "veg", allergens: [], default_budget: null, onboarding_completed: false, created_at: "2026-01-01T00:00:00Z",
    });
    render(<AppRedesign />);
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Sam" } });
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sam@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse-battery" } });
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password");
    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(screen.getByLabelText("Password")).toHaveAttribute("type", "text");
    fireEvent.click(screen.getByRole("button", { name: /create account/i }));
    expect(await screen.findByRole("heading", { name: "A few things about you" })).toBeInTheDocument();
    expect(api.signup).toHaveBeenCalledWith({ name: "Sam", email: "sam@example.com", password: "correct-horse-battery" });
    expect(api.login).toHaveBeenCalledWith({ email: "sam@example.com", password: "correct-horse-battery" });
  });

  it("saves profile changes and returns to the same in-memory Genie session", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      conversation_id: "conversation-profile",
      response: "Keeping this conversation here.",
      tool_activity: [],
      structured_results: [],
    });
    vi.mocked(api.updateProfile).mockResolvedValue({
      id: 1,
      name: "Sam Updated",
      email: "sam@example.com",
      address: null,
      city: null,
      latitude: null,
      longitude: null,
      diet: "jain",
      allergens: [],
      default_budget: 250,
      onboarding_completed: true,
      created_at: "2026-01-01T00:00:00Z",
    });
    render(<AppRedesign />);
    await signIn();
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "Hello Genie" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("Keeping this conversation here.")).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: "Profile" })[0]);
    expect(await screen.findByRole("heading", { name: "Your profile" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Dietary preference"), { target: { value: "jain" } });
    fireEvent.click(screen.getByLabelText("I confirm I have no known allergies"));
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(api.updateProfile).toHaveBeenCalledWith("hidden-token", expect.objectContaining({ diet: "jain", allergens: [], default_budget: null })));
    fireEvent.click(await screen.findByRole("button", { name: /back to twiggy genie/i }));
    expect(await screen.findByRole("heading", { name: /what are you craving/i })).toBeInTheDocument();
    expect(api.chat).toHaveBeenCalledTimes(1);
  });

  it("uses authenticated Genie chat and displays tool activity", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      conversation_id: "conv-a",
      response: "I found a few lovely places.",
      tool_activity: [{ tool: "search_restaurants", status: "completed" }],
      structured_results: [],
    });
    render(<AppRedesign />);
    await signIn();
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "Find restaurants in Pune" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send message" }));
      // Let the async chat promise and its React state updates settle inside act.
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(screen.getByText("I found a few lovely places.")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Activity"));
    expect(screen.getByText("Searched restaurants")).toBeInTheDocument();
    expect(api.chat).toHaveBeenCalledWith("hidden-token", "Find restaurants in Pune", undefined);
  // Full auth + async chat render takes ~5.7s in this jsdom worker; the default
  // 5s limit races the completed DOM update even after avoiding per-key typing.
  }, 10_000);

  it("requires a separate confirmation click after showing a preview", async () => {
    vi.mocked(api.chat)
      .mockResolvedValueOnce({
        conversation_id: "conv-checkout",
        response: "Here is the exact preview. Please confirm if you want me to place it.",
        tool_activity: [{ tool: "preview_order", status: "completed" }],
        structured_results: [{
          tool: "preview_order",
          data: {
            confirmation_id: "must-never-display-this",
            expires_at: "2099-01-01T00:00:00+00:00",
            restaurant_name: "Green Spoon",
            items: [{ dish_id: "D1", dish_name: "Masala Dosa", quantity: 1, line_total: 240 }],
            subtotal: 240,
            delivery_fee: 20,
            total: 260,
          },
        }],
      })
      .mockResolvedValueOnce({
        conversation_id: "conv-checkout",
        response: "Your order is placed.",
        tool_activity: [{ tool: "place_order", status: "completed" }],
        structured_results: [{ tool: "place_order", data: { id: 81, status: "PLACED", total: 260, restaurant_name: "Green Spoon" } }],
      });

    render(<AppRedesign />);
    await signIn();
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "Preview my cart" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    const confirm = await screen.findByRole("button", { name: /confirm & place order/i });
    expect(screen.getByText("Order preview")).toBeInTheDocument();
    expect(screen.getByText("This is only a preview. Nothing has been ordered yet.")).toBeInTheDocument();
    expect(screen.queryByText("must-never-display-this")).not.toBeInTheDocument();
    expect(api.chat).toHaveBeenCalledTimes(1);

    fireEvent.click(confirm);
    await waitFor(() => expect(api.chat).toHaveBeenCalledTimes(2));
    expect(api.chat).toHaveBeenLastCalledWith("hidden-token", "I confirm", "conv-checkout");
    expect(await screen.findByText("Your order is placed.")).toBeInTheDocument();
    expect(screen.getByText("Order #81 is in!")).toBeInTheDocument();
  });

  it("explains that group ordering is not enabled without changing private carts", async () => {
    render(<AppRedesign />);
    await signIn();
    fireEvent.click(screen.getByRole("button", { name: /group order/i }));
    expect(screen.getByRole("dialog")).toHaveTextContent("We haven’t enabled shared carts yet");
    expect(screen.getByRole("dialog")).toHaveTextContent("Owner reviews the combined preview and confirms once");
  });

  it("shows a graceful message when voice recognition is unavailable", async () => {
    render(<AppRedesign />);
    await signIn();
    fireEvent.click(screen.getByRole("button", { name: "Speak your request" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Speech recognition is not available");
  });

  it("sends the selected Hindi preference with the user's request", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      conversation_id: "conv-hi",
      response: "Bilkul, main madad karti hoon.",
      tool_activity: [],
      structured_results: [],
    });
    render(<AppRedesign />);
    await signIn();
    fireEvent.change(screen.getByLabelText("Conversation language"), { target: { value: "hi" } });
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "Mujhe veg dosa chahiye" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));

    await waitFor(() => expect(api.chat).toHaveBeenCalledWith(
      "hidden-token",
      "[Reply naturally in Hindi. User message follows.] Mujhe veg dosa chahiye",
      undefined,
    ));
  });

  it("enters the dedicated Genie workspace on sign-in", async () => {
    render(<AppRedesign />);
    fireEvent.change(screen.getByLabelText("Email"), { target: { value: "sam@example.com" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "correct-horse-battery" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));
    const genieButton = await waitFor(() => {
      const button = screen.getAllByRole("button").find((candidate) => candidate.className.startsWith("top-nav-item") && candidate.textContent?.includes("Genie"));
      if (!button) throw new Error("Genie navigation is missing");
      return button;
    });
    fireEvent.click(genieButton);
    expect(screen.getByRole("heading", { name: "Genie" })).toBeInTheDocument();
  });

  it("opens the same working Genie workspace from Ask Genie and sidebar navigation", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      conversation_id: "conv-entry-points",
      response: "Here are meal ideas from your catalog.",
      tool_activity: [{ tool: "search_restaurants", status: "completed" }],
      structured_results: [],
    });
    render(<AppRedesign />);
    await signIn();
    fireEvent.click(screen.getAllByRole("button").find((button) => button.className.startsWith("top-nav-item") && button.textContent?.includes("Home")) as HTMLButtonElement);
    fireEvent.click(await screen.findByRole("button", { name: /Ask Genie/i }));
    expect(screen.getByRole("heading", { name: "Genie" })).toBeInTheDocument();
    expect(window.location.hash).toBe("#/genie");
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "Suggest dinner" } });
    fireEvent.click(screen.getByRole("button", { name: "Send message" }));
    expect(await screen.findByText("Here are meal ideas from your catalog.")).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button").find((button) => button.className.startsWith("top-nav-item") && button.textContent?.includes("Home")) as HTMLButtonElement);
    expect(await screen.findByRole("heading", { name: /what are you craving/i })).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button").find((button) => button.className.startsWith("top-nav-item") && button.textContent?.includes("Genie")) as HTMLButtonElement);
    expect(await screen.findByText("Here are meal ideas from your catalog.")).toBeInTheDocument();
    expect(window.location.hash).toBe("#/genie");
  });
});
