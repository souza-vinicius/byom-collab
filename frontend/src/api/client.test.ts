import { afterEach, describe, expect, it, vi } from "vitest";
import { apiFetch, getUiToken, streamSse, UI_TOKEN_HEADER } from "./client";

describe("api client e parser SSE", () => {
  afterEach(() => {
    document.head.innerHTML = "";
    vi.restoreAllMocks();
  });

  it("injeta X-BYOM-UI-Token lido da meta tag", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-teste-99">';
    expect(getUiToken()).toBe("tok-teste-99");

    const fetchMock = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      const headers = new Headers(init?.headers);
      expect(headers.get(UI_TOKEN_HEADER)).toBe("tok-teste-99");
      return new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const res = await apiFetch<{ ok: boolean }>("/api/health");
    expect(res.ok).toBe(true);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("decodifica stream SSE fragmentado em múltiplos chunks", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-sse">';
    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode('event: brain_selected\ndata: {"target":'));
        controller.enqueue(
          encoder.encode('"local_llama"}\n\nevent: done\ndata: {"content":"oi"}\n\n'),
        );
        controller.close();
      },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(stream, { status: 200 })),
    );

    const received: Array<{ event: string; data: Record<string, unknown> }> = [];
    await streamSse("/api/conversations/c1/messages", {
      method: "POST",
      body: { content: "olá" },
      onEvent: (ev) => received.push(ev),
    });

    expect(received).toEqual([
      { event: "brain_selected", data: { target: "local_llama" } },
      { event: "done", data: { content: "oi" } },
    ]);
  });
});
