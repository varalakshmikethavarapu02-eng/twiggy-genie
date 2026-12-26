import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import GenieWorkspace from "./GenieWorkspace";
import type { CartResponse } from "../../api";

const cart: CartResponse = {
  restaurant_id: "R001", restaurant_name: "Green Spoon", restaurant_is_open: true,
  items: [{ dish_id: "D1", dish_name: "Masala Dosa", veg_type: "veg", allergens: [], unit_price: 150, quantity: 2, line_total: 300 }],
  item_count: 2, subtotal: 300, active_diet: "veg", active_allergens: [],
};

const baseProps = {
  cart, messages: [], busy: false, error: "", previewAvailable: false,
  language: "auto" as const, onLanguage: vi.fn(), onSend: vi.fn(), onConfirm: vi.fn(),
  onDismissError: vi.fn(), onTrackCart: vi.fn(), listening: false, speakReplies: false,
  weatherBusy: false, weatherNote: "", onStartVoice: vi.fn(), onToggleSpeak: vi.fn(), onWeather: vi.fn(),
};

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
});

describe("Genie workspace presentation", () => {
  it("renders assistant Markdown and keeps user messages visually distinct", () => {
    render(<GenieWorkspace {...baseProps} messages={[
      { id: "u1", role: "user", text: "I want dosa" },
      { id: "a1", role: "assistant", text: "Try **Masala Dosa**\n\n- Fresh\n- Vegetarian" },
    ]} />);
    expect(screen.getByText("I want dosa").closest(".genie-message")).toHaveClass("user");
    const assistant = document.querySelector(".genie-message.assistant");
    expect(assistant).not.toBeNull();
    expect(within(assistant as HTMLElement).getByText("Masala Dosa").tagName).toBe("STRONG");
    expect(within(assistant as HTMLElement).getAllByRole("listitem")).toHaveLength(2);
    expect(within(assistant as HTMLElement).getByText("Vegetarian")).toBeInTheDocument();
  });

  it("summarizes tool activity in a collapsed card without exposing raw tool JSON", () => {
    render(<GenieWorkspace {...baseProps} messages={[{
      id: "a1", role: "assistant", text: "I found a restaurant.",
      activity: [{ tool: "search_restaurants", status: "completed" }],
      results: [{ tool: "search_restaurants", data: { items: [{ id: "R001", name: "Green Spoon" }], private_field: "raw-trace-secret" } }],
    }]} />);
    const details = screen.getByText("1 step").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(within(details as HTMLElement).getByText("Searched restaurants")).toBeInTheDocument();
    expect(screen.queryByText(/raw-trace-secret|\"private_field\"/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByText("1 step"));
    expect(details).toHaveAttribute("open");
  });

  it("shows live cart contents on desktop and provides an expandable cart on narrow layouts", () => {
    render(<GenieWorkspace {...baseProps} />);
    expect(screen.getAllByText("Masala Dosa").length).toBeGreaterThan(0);
    const toggle = screen.getByRole("button", { name: "Cart · 2" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getAllByText("View cart").length).toBeGreaterThan(0);
  });
});