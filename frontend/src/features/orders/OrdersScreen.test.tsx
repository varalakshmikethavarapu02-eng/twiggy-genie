import { render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import OrdersScreen from "./OrdersScreen";
import * as api from "../../api";

vi.mock("../../api", async () => {
  const actual = await vi.importActual<typeof import("../../api")>("../../api");
  return { ...actual, listOrders: vi.fn() };
});

const activeOrder: api.OrderResponse = {
  id: 12, restaurant_id: "R001", restaurant_name: "Green Spoon", status: "PREPARING",
  subtotal: 240, delivery_fee: 20, total: 260, delivery_address: "Pune", eta_minutes: 15,
  placed_at: "2026-12-26T10:00:00Z", updated_at: "2026-12-26T10:05:00Z",
  items: [{ dish_id: "D1", dish_name: "Masala Dosa", quantity: 1, line_total: 240 }],
  status_history: [
    { status: "PLACED", changed_at: "2026-12-26T10:00:00Z", note: "Order placed." },
    { status: "ACCEPTED", changed_at: "2026-12-26T10:02:00Z", note: "Restaurant accepted." },
    { status: "PREPARING", changed_at: "2026-12-26T10:05:00Z", note: "Kitchen is preparing." },
  ],
};

beforeEach(() => vi.clearAllMocks());

describe("order tracking", () => {
  it("renders actual lifecycle events as a read-only customer view", async () => {
    vi.mocked(api.listOrders).mockResolvedValue([activeOrder]);
    render(<OrdersScreen token="token" refreshKey={0} onDiscover={vi.fn()} />);
    expect(await screen.findByRole("heading", { name: "Green Spoon" })).toBeInTheDocument();
    const timeline = screen.getByRole("list", { name: "Order 12 status timeline" });
    expect(timeline).toHaveTextContent("PLACED");
    expect(timeline).toHaveTextContent("ACCEPTED");
    expect(timeline).toHaveTextContent("Kitchen is preparing.");
    expect(timeline).toHaveTextContent("Not yet reached");
    expect(screen.queryByRole("button", { name: /advance status|cancel/i })).not.toBeInTheDocument();
    expect(screen.getByText("PREPARING", { selector: ".status-badge" })).toBeInTheDocument();
  });
});
