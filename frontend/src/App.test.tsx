import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "./App";
import * as api from "./api";

vi.mock("./api", async () => {
  const actual = await vi.importActual<typeof import("./api")>("./api");
  return {
    ...actual,
    login: vi.fn(),
    signup: vi.fn(),
    getCart: vi.fn(),
    chat: vi.fn(),
    updateCartQuantity: vi.fn(),
    removeCartItem: vi.fn(),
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
  vi.mocked(api.login).mockResolvedValue({ access_token: "hidden-token", token_type: "bearer" });
  vi.mocked(api.getCart).mockResolvedValue(emptyCart);
  vi.mocked(api.chat).mockReset();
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
  expect(screen.getByRole("heading", { name: /what sounds delicious/i })).toBeInTheDocument();
}

describe("Twiggy Genie app", () => {
  it("uses authenticated Genie chat and displays tool activity", async () => {
    vi.mocked(api.chat).mockResolvedValue({
      conversation_id: "conv-a",
      response: "I found a few lovely places.",
      tool_activity: [{ tool: "search_restaurants", status: "completed" }],
      structured_results: [],
    });
    render(<App />);
    await signIn();
    fireEvent.change(screen.getByLabelText("Your message"), { target: { value: "Find restaurants in Pune" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Send message" }));
      // Let the async chat promise and its React state updates settle inside act.
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(screen.getByText("I found a few lovely places.")).toBeInTheDocument();
    expect(screen.getByText("Searching restaurants complete")).toBeInTheDocument();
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

    render(<App />);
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
    render(<App />);
    await signIn();
    fireEvent.click(screen.getByRole("button", { name: /group order/i }));
    expect(screen.getByRole("dialog")).toHaveTextContent("We haven’t enabled shared carts yet");
    expect(screen.getByRole("dialog")).toHaveTextContent("Owner reviews the combined preview and confirms once");
  });

  it("shows a graceful message when voice recognition is unavailable", async () => {
    render(<App />);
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
    render(<App />);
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
});
