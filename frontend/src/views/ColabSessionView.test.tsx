import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ColabSessionView } from "./ColabSessionView";
import type { SessionSnapshot } from "../api/types";

function jsonResp(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const SESSION_FIXTURE: SessionSnapshot = {
  cfg: {
    model: "philbert440/Qwen3.8-27B-W4A16-AWQ",
    max_model_len: 32768,
    reasoning_effort: "xhigh",
    proxy_port: 4000,
    tunnel_port: 4001,
    gateway_port: 8001,
    vllm_port: 8000,
    idle_timeout_min: 20,
    max_job_min: 40,
    bootstrap_timeout_min: 30,
    watchdog_timeout_s: 60,
    gpu: "L4",
    gpu_high_mem: false,
    profile: "qwen3.8-27b-32k",
    runtime: "vllm",
    served_model_name: "qwen3.8-27b",
    gpu_memory_utilization: 0.92,
    kv_cache_dtype: "fp8",
    enable_auto_tool_choice: true,
    tool_call_parser: null,
    reasoning_parser: null,
    ssh_key: "~/.ssh/byom_ed25519",
    vllm_spec: "vllm",
    vllm_enforce_eager: false,
    vllm_language_model_only: true,
  },
  state: null,
  state_error: null,
  orphans: [],
  colab_state: null,
  colab_hardware: null,
  colab_error: null,
  daemon: null,
  usage: null,
  harness_recorded: false,
  vision_capability: null,
  generation_defaults: {},
  active_job_id: null,
  endpoints: {
    base_url: "http://127.0.0.1:4000/v1",
    chat_completions: "http://127.0.0.1:4000/v1/chat/completions",
    images_generations: "http://127.0.0.1:4000/v1/images/generations",
    images_edits: "http://127.0.0.1:4000/v1/images/edits",
    audio_speech: "http://127.0.0.1:4000/v1/audio/speech",
    audio_voices: "http://127.0.0.1:4000/v1/audio/voices",
  },
  curl_snippets: { chat: "curl", image: "curl", audio: "curl" },
};

describe("ColabSessionView — Aplicar perfil dentro do item selecionado", () => {
  afterEach(() => {
    document.head.innerHTML = "";
    vi.restoreAllMocks();
  });

  it("exibe o botão Aplicar perfil apenas no item selecionado da lista e não em Detalhes da variante", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-colab">';
    const configureSpy = vi.fn();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = init?.method ?? "GET";

        if (url === "/api/catalog/tasks") {
          return jsonResp({
            tasks: [{ id: "texto", titulo: "Gerar Texto", descricao: "Chat", disponivel: true, motivo: "" }],
          });
        }
        if (url.startsWith("/api/catalog/gpus")) {
          return jsonResp({
            gpus: [
              {
                id: "L4",
                label: "NVIDIA L4",
                vram_gib: 24,
                bf16: true,
                vram_approximate: true,
                note: "",
                compatible_count: 2,
                dropped_for_memory: 0,
              },
            ],
          });
        }
        if (url.startsWith("/api/catalog/models")) {
          return jsonResp({
            gpu: { id: "L4", label: "NVIDIA L4", vram_gib: 24, bf16: true, vram_approximate: true, note: "", compatible_count: 2, dropped_for_memory: 0 },
            task: "texto",
            dropped_for_memory: 0,
            recommended_profile_id: "qwen3.8-27b-32k",
            models: [
              {
                model_id: "qwen3.8-27b-awq",
                model_name: "Qwen3.8 27B",
                provider: "Qwen",
                family: "Qwen",
                runtime: "vllm",
                variant_id: "awq",
                variant_label: "AWQ",
                profile_id: "qwen3.8-27b-32k",
                package_owner: "philbert440",
                required_gib: 18.5,
                available_gib: 22.0,
                context_doc: 131072,
                context_served: 32768,
                context_reason: "margem L4",
                vision_gib: 0,
                supports_vision: false,
                generation_defaults: {},
                reasoning_effort: "xhigh",
                notes: ["Nota longa do modelo 1"],
                recommended: true,
                active: true,
              },
              {
                model_id: "flux-3-klein",
                model_name: "FLUX.3 Image Klein",
                provider: "Black Forest Labs",
                family: "Black Forest Labs",
                runtime: "image",
                variant_id: "q5k",
                variant_label: "AD-Q5_K",
                profile_id: "flux-3-image-klein-q5k",
                package_owner: "AtomicChat",
                required_gib: 10.43,
                available_gib: 15.0,
                context_doc: 1,
                context_served: 1,
                context_reason: "",
                vision_gib: 0,
                supports_vision: false,
                generation_defaults: {},
                reasoning_effort: null,
                notes: ["Nota longa do modelo 2"],
                recommended: false,
                active: false,
              },
            ],
          });
        }
        if (url === "/api/session/configure" && method === "POST") {
          configureSpy(JSON.parse(String(init?.body)));
          return jsonResp({
            profile_id: "flux-3-image-klein-q5k",
            profile_name: "FLUX.3 Image Klein",
            config: {},
            config_path: "/tmp/config.toml",
          });
        }
        return jsonResp({});
      }),
    );

    render(
      <ColabSessionView session={SESSION_FIXTURE} onRefreshSession={async () => undefined} />,
    );

    // Primeiro modelo selecionado por padrão: apenas seu botão aparece
    const firstApply = await screen.findByRole("button", {
      name: "Aplicar perfil (qwen3.8-27b-32k)",
    });
    expect(firstApply).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Aplicar perfil (flux-3-image-klein-q5k)" }),
    ).not.toBeInTheDocument();

    // O botão não está dentro do painel Detalhes da variante
    const detailsHeading = screen.getByText("Detalhes da variante");
    const detailsCard = detailsHeading.closest("div")?.parentElement;
    expect(detailsCard).not.toBeNull();
    expect(detailsCard?.querySelector("button")).toBeNull();

    // Selecionar o segundo modelo move o botão para o item dele
    fireEvent.click(screen.getByRole("button", { name: /FLUX\.3 Image Klein/ }));

    expect(
      screen.queryByRole("button", { name: "Aplicar perfil (qwen3.8-27b-32k)" }),
    ).not.toBeInTheDocument();

    const secondApply = await screen.findByRole("button", {
      name: "Aplicar perfil (flux-3-image-klein-q5k)",
    });
    expect(secondApply).toBeInTheDocument();
    expect(detailsCard?.querySelector("button")).toBeNull();

    fireEvent.click(secondApply);
    await waitFor(() => {
      expect(configureSpy).toHaveBeenCalledWith({ profile_id: "flux-3-image-klein-q5k" });
    });
  });
});
