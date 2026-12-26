import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import CartScreen from "./CartScreen";
import * as api from "../../api";

vi.mock("../../api", async () => {
  const actual = await vi.importActual<typeof import("../../api")>("../../api");
  return { ...actual, previewOrder: vi.fn(), placeOrder: vi.fn() };
});

const profile: api.UserProfile = {
  id: 1, name: "Sam", email: "sam@example.com", address: "12 Main Road", city: "Pune",
  latitude: null, longitude: null, diet: "veg", allergens: [], default_budget: null,
  onboarding_completed: true, created_at: "2026-01-01T00:00:00Z",
};
const cart: api.CartResponse = {
  restaurant_id: "R001", restaurant_name: "Green Spoon", restaurant_is_open: true,
  items: [{ dish_id: "D1", dish_name: "Masala Dosa", veg_type: "veg", allergens: [], unit_price: 150, quantity: 2, line_total: 300 }],
  item_count: 2, subtotal: 300, active_diet: "veg", active_allergens: [],
};

beforeEach(() => vi.clearAllMocks());

describe("cart and checkout presentation", () => {
  it("keeps bill amounts separated and requires review before explicit order placement", async () => {
    vi.mocked(api.previewOrder).mockResolvedValue({
      confirmation_id: "server-confirmation", expires_at: "2099-01-01T00:00:00Z", restaurant_id: "R001",
      restaurant_name: "Green Spoon", items: [], subtotal: 300, delivery_fee: 20, total: 320,
      applied_diet: "veg", applied_allergens: [], prep_minutes: 15, eta_minutes: 0,
    });
    vi.mocked(api.placeOrder).mockResolvedValue({
      id: 17, restaurant_id: "R001", restaurant_name: "Green Spoon", status: "PLACED",
      subtotal: 300, delivery_fee: 20, total: 320, delivery_address: "12 Main Road, Pune", eta_minutes: 0,
      placed_at: "2026-12-26T10:00:00Z", updated_at: "2026-12-26T10:00:00Z", items: [], status_history: [],
    });
    const onOrderPlaced = vi.fn();
    render(<CartScreen token="token" cart={cart} profile={profile} onCart={vi.fn()} onOrderPlaced={onOrderPlaced} onDiscover={vi.fn()} />);

    expect(screen.getByText("Green Spoon")).toBeInTheDocument();
    expect(screen.getByText("Masala Dosa")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Review order" }));
    await waitFor(() => expect(api.previewOrder).toHaveBeenCalledWith("token", "12 Main Road"));
    expect(await screen.findByText("Estimated arrival: 0 min")).toBeInTheDocument();
    const bill = screen.getByRole("complementary");
    expect(within(bill).getByText("₹300.00")).toBeInTheDocument();
    expect(within(bill).getByText("₹20.00")).toBeInTheDocument();
    expect(within(bill).getByText("₹320.00")).toBeInTheDocument();
    expect(api.placeOrder).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Place order" }));
    await waitFor(() => expect(api.placeOrder).toHaveBeenCalledWith("token", "server-confirmation", "12 Main Road"));
    expect(onOrderPlaced).toHaveBeenCalledWith(expect.objectContaining({ id: 17, status: "PLACED" }));
  });
});