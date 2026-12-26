import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import RestaurantMenu from "./RestaurantMenu";
import * as api from "../../api";

vi.mock("../../api", async () => {
  const actual = await vi.importActual<typeof import("../../api")>("../../api");
  return { ...actual, getRestaurantMenu: vi.fn(), addCartItem: vi.fn(), removeCartItem: vi.fn() };
});

const profile: api.UserProfile = {
  id: 1, name: "Sam", email: "sam@example.com", address: null, city: null, latitude: null, longitude: null,
  diet: "nonveg", allergens: [], default_budget: null, onboarding_completed: true, created_at: "2026-01-01T00:00:00Z",
};
const restaurant = (id: string, name: string): api.RestaurantSummary => ({
  id, name, city: "Pune", cuisine: id === "R001" ? "South Indian" : "Biryani", description: "Backend description",
  rating: 4.1, open_hours: "10:00-23:00", is_open: true, price_band: 2, eta_source: "unavailable",
});
const dish = (id: string, restaurantId: string, name: string, price: number): api.DishResponse => ({
  id, restaurant_id: restaurantId, name, veg_type: "veg", jain_friendly: false, spice_level: 2, allergens: [],
  price, prep_minutes: 15, rating: 4.2,
});
const emptyCart: api.CartResponse = {
  restaurant_id: null, restaurant_name: null, restaurant_is_open: null, items: [], item_count: 0,
  subtotal: 0, active_diet: "nonveg", active_allergens: [],
};

beforeEach(() => vi.clearAllMocks());

describe("restaurant-specific menus", () => {
  it("shows only unique dishes returned for the selected restaurant and adds through the shared backend cart", async () => {
    vi.mocked(api.getRestaurantMenu).mockResolvedValue({ restaurant: restaurant("R001", "Dosa Place"), dishes: [
      dish("D1", "R001", "Masala Dosa", 150), dish("D1-copy", "R001", "Masala Dosa", 150),
      dish("D1-large", "R001", "Masala Dosa Large", 220), dish("D2", "R002", "Foreign Restaurant Dish", 900),
    ] });
    vi.mocked(api.addCartItem).mockResolvedValue({ ...emptyCart, restaurant_id: "R001", restaurant_name: "Dosa Place", items: [{ dish_id: "D1", dish_name: "Masala Dosa", veg_type: "veg", allergens: [], unit_price: 150, quantity: 1, line_total: 150 }], item_count: 1, subtotal: 150 });
    const onCart = vi.fn();
    render(<RestaurantMenu token="token" restaurantId="R001" profile={profile} cart={emptyCart} onCart={onCart} onBack={vi.fn()} onCartPage={vi.fn()} />);

    expect(await screen.findByRole("heading", { name: "Dosa Place" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Masala Dosa" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { name: "Masala Dosa" })).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Masala Dosa Large" })).toBeInTheDocument();
    expect(screen.queryByText("Foreign Restaurant Dish")).not.toBeInTheDocument();
    const dishCard = screen.getByRole("heading", { name: "Masala Dosa" }).closest("article");
    expect(dishCard).not.toBeNull();
    expect(within(dishCard as HTMLElement).getByRole("img", { name: "Masala Dosa" })).toHaveAttribute("src", "/images/restaurants/south-indian.jpg");
    expect(within(dishCard as HTMLElement).getByText("₹150")).toBeInTheDocument();
    fireEvent.click(within(dishCard as HTMLElement).getByRole("button", { name: "Add" }));
    await waitFor(() => expect(api.addCartItem).toHaveBeenCalledWith("token", "D1", 1, false));
    expect(onCart).toHaveBeenCalledWith(expect.objectContaining({ item_count: 1, restaurant_name: "Dosa Place" }));
  });

  it("loads the exact selected restaurant when switching between restaurant IDs", async () => {
    vi.mocked(api.getRestaurantMenu).mockImplementation(async (_token, id) => ({
      restaurant: restaurant(id, id === "R001" ? "Dosa Place" : "Biryani House"),
      dishes: [dish(`${id}-D1`, id, id === "R001" ? "Masala Dosa" : "Hyderabadi Biryani", id === "R001" ? 150 : 280)],
    }));
    const { rerender } = render(<RestaurantMenu token="token" restaurantId="R001" profile={profile} cart={emptyCart} onCart={vi.fn()} onBack={vi.fn()} onCartPage={vi.fn()} />);
    expect(await screen.findByRole("heading", { name: "Masala Dosa" })).toBeInTheDocument();
    rerender(<RestaurantMenu token="token" restaurantId="R004" profile={profile} cart={emptyCart} onCart={vi.fn()} onBack={vi.fn()} onCartPage={vi.fn()} />);
    expect(await screen.findByRole("heading", { name: "Hyderabadi Biryani" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Masala Dosa" })).not.toBeInTheDocument();
    expect(api.getRestaurantMenu).toHaveBeenLastCalledWith("token", "R004", { diet: "nonveg", excludeAllergens: [] });
  });

  it("renders loading, empty and API-error states", async () => {
    vi.mocked(api.getRestaurantMenu).mockRejectedValueOnce(new api.ApiError("Menu unavailable", 503));
    const { rerender } = render(<RestaurantMenu token="token" restaurantId="R001" profile={profile} cart={emptyCart} onCart={vi.fn()} onBack={vi.fn()} onCartPage={vi.fn()} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Menu unavailable");
    vi.mocked(api.getRestaurantMenu).mockResolvedValueOnce({ restaurant: restaurant("R001", "Dosa Place"), dishes: [] });
    rerender(<RestaurantMenu token="token" restaurantId="R001" profile={{ ...profile, allergens: ["peanut"] }} cart={emptyCart} onCart={vi.fn()} onBack={vi.fn()} onCartPage={vi.fn()} />);
    expect(await screen.findByText("No dishes are available")).toBeInTheDocument();
  });
});
