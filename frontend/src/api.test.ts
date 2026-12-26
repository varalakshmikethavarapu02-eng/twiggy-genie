import { afterEach, describe, expect, it, vi } from "vitest";
import { chat, getProfile, updateProfile } from "./api";

describe("Genie HTTP client", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("sends the bearer JWT and existing conversation ID only to the Genie API", async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      json: async () => ({
        conversation_id: "conversation-1",
        response: "Hello there.",
        tool_activity: [],
        structured_results: [],
      }),
    });
    vi.stubGlobal("fetch", fetchMock);

    const result = await chat("private-test-token", "Hello", "conversation-1");

    expect(fetchMock).toHaveBeenCalledOnce();
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/genie/chat");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer private-test-token");
    expect(JSON.parse(String(init.body))).toEqual({ message: "Hello", conversation_id: "conversation-1" });
    expect(result.response).toBe("Hello there.");
    expect(url).not.toContain("mcp");
  });
});

describe("profile HTTP client", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("loads the authenticated profile", async () => {
    const profile = { id: 4, name: "Nia", email: "nia@example.com", diet: "jain", allergens: ["dairy"], onboarding_completed: false };
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => profile });
    vi.stubGlobal("fetch", fetchMock);

    await expect(getProfile("profile-token")).resolves.toEqual(profile);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/profile");
    expect(new Headers(init.headers).get("Authorization")).toBe("Bearer profile-token");
  });

  it("patches profile preferences through the existing authenticated endpoint", async () => {
    const updated = { id: 4, name: "Nia", email: "nia@example.com", diet: "jain", allergens: [], onboarding_completed: true };
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => updated });
    vi.stubGlobal("fetch", fetchMock);

    await expect(updateProfile("profile-token", { diet: "jain", allergens: [], onboarding_completed: true })).resolves.toEqual(updated);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/profile");
    expect(init.method).toBe("PATCH");
    expect(JSON.parse(String(init.body))).toEqual({ diet: "jain", allergens: [], onboarding_completed: true });
  });
});
