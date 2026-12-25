import { afterEach, describe, expect, it, vi } from "vitest";
import { chat } from "./api";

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
