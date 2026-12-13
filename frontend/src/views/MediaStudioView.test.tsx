import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MediaStudioView } from "./MediaStudioView";

function jsonResp(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("MediaStudioView — Galeria de artefatos no navegador de arquivos", () => {
  afterEach(() => {
    document.head.innerHTML = "";
    vi.restoreAllMocks();
  });

  it("abre a pasta da galeria e revela um artefato individual", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-media">';
    const openFolderSpy = vi.fn();
    const revealSpy = vi.fn();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = init?.method ?? "GET";

        if (url === "/api/media/audio/voices") {
          return jsonResp({ voices: ["vivian"], languages: ["Portuguese"], live: false, warning: null });
        }
        if (url.startsWith("/api/artifacts?")) {
          return jsonResp({ artifacts: [] });
        }
        if (url === "/api/artifacts" && method === "GET") {
          return jsonResp({
            artifacts: [
              {
                id: "art_1",
                conversation_id: null,
                kind: "image",
                path: "/tmp/byom/images/art_1.png",
                mime_type: "image/png",
                prompt: "Paisagem teste",
                metadata: {},
                created_at: "2026-12-13T12:00:00Z",
                url: "/api/artifacts/art_1/content",
              },
            ],
          });
        }
        if (url === "/api/artifacts/open-folder" && method === "POST") {
          openFolderSpy(JSON.parse(String(init?.body)));
          return jsonResp({ opened: "/tmp/byom" });
        }
        if (url === "/api/artifacts/art_1/reveal" && method === "POST") {
          revealSpy();
          return jsonResp({ opened: "/tmp/byom/images/art_1.png" });
        }
        return jsonResp({});
      }),
    );

    render(<MediaStudioView session={null} />);

    expect(await screen.findByText("Paisagem teste")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Abrir pasta" }));
    await waitFor(() => {
      expect(openFolderSpy).toHaveBeenCalledWith({ kind: "all" });
    });

    fireEvent.click(screen.getByRole("button", { name: "Abrir no navegador de arquivos" }));
    await waitFor(() => {
      expect(revealSpy).toHaveBeenCalledTimes(1);
    });
  });
});
