import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import HomeScreen from "./HomeScreen";
import * as api from "../../api";

vi.mock("../../api", async () => {
  const actual = await vi.importActual<typeof import("../../api")>("../../api");
  return { ...actual, listRestaurants: vi.fn() };
});

const profile: api.UserProfile = {
  id: 1, name: "Sam", email: "sam@example.com", address: null, city: null, latitude: null, longitude: null,
  diet: "veg", allergens: [], default_budget: null, onboarding_completed: true, created_at: "2026-01-01T00:00:00Z",
};
const cities = ["Bengaluru", "Pune", "Hyderabad", "Chennai", "Mumbai", "Delhi"];
const catalog: api.RestaurantSummary[] = Array.from({ length: 120 }, (_, index) => ({
  id: `R${String(index + 1).padStart(3, "0")}`, name: `Restaurant ${index + 1}`, city: cities[index % cities.length],
  cuisine: ["South Indian", "Chinese", "Biryani", "Street Food", "Healthy", "Desserts", "Seafood", "North Indian"][index % 8],
  description: "Catalog description", rating: 4.1, open_hours: "10:00-23:00", is_open: index < 111,
  price_band: 2, eta_source: "unavailable", eta_minutes: index === 0 ? 0 : null,
}));

beforeEach(() => vi.clearAllMocks());

describe("restaurant discovery", () => {
  it("requests the complete 120-record page and shows cuisine-relevant local restaurant images with availability", async () => {
    vi.mocked(api.listRestaurants).mockResolvedValue({ items: catalog, total: 120 });
    render(<HomeScreen token="token" profile={profile} onRestaurant={vi.fn()} onGenie={vi.fn()} />);
    expect(await screen.findByText("120 places")).toBeInTheDocument();
    expect(document.querySelectorAll(".restaurant-card")).toHaveLength(120);
    expect(api.listRestaurants).toHaveBeenCalledWith("token", expect.objectContaining({ sort_by: "rating", limit: 120, q: undefined }));
    expect(screen.getAllByText("CLOSED")).toHaveLength(9);
    expect(screen.getAllByText("OPEN")).toHaveLength(111);
    expect(document.querySelectorAll(".restaurant-visual-mark")).toHaveLength(0);
    expect(document.querySelectorAll("img.restaurant-image")).toHaveLength(120);
    expect(Array.from(document.querySelectorAll<HTMLImageElement>("img.restaurant-image")).every((image) => image.getAttribute("loading") === "lazy" && image.getAttribute("src")?.startsWith("/images/restaurants/"))).toBe(true);
    expect(screen.getByText("0 min")).toBeInTheDocument();
  }, 12_000);

  it("offers six-city and availability filters and preserves the open-only API filter when selected", async () => {
    vi.mocked(api.listRestaurants).mockResolvedValue({ items: catalog, total: 120 });
    render(<HomeScreen token="token" profile={profile} onRestaurant={vi.fn()} onGenie={vi.fn()} />);
    await screen.findByText("120 places");
    fireEvent.change(screen.getByRole("combobox", { name: "Filter by city" }), { target: { value: "Chennai" } });
    await waitFor(() => expect(api.listRestaurants).toHaveBeenLastCalledWith("token", expect.objectContaining({ city: "Chennai", limit: 120 })));
    fireEvent.change(screen.getByRole("combobox", { name: "Filter by availability" }), { target: { value: "true" } });
    await waitFor(() => expect(api.listRestaurants).toHaveBeenLastCalledWith("token", expect.objectContaining({ city: "Chennai", is_open: true, limit: 120 })));
    for (const city of cities) expect(screen.getByRole("option", { name: city })).toBeInTheDocument();
  });
});
