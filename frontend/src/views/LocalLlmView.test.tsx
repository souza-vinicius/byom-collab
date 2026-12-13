import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LocalLlmView } from "./LocalLlmView";
import type { LocalLlmPayload } from "../api/types";

const PAYLOAD_FIXTURE: LocalLlmPayload = {
  models: [
    {
      id: "qwen3.5-2b-q4km",
      name: "Qwen3.5-2B (Q4_K_M)",
      provider: "Qwen (Alibaba Cloud)",
      params_b: 2.0,
      quantization: "Q4_K_M",
      hf_repo: "unsloth/Qwen3.5-2B-GGUF",
      hf_revision: "a".repeat(40),
      filename: "Qwen3.5-2B-Q4_K_M.gguf",
      size_bytes: 1280835840,
      sha256: "b".repeat(64),
      ram_estimate_gib: 2.1,
      context_default: 8192,
      supports_thinking: false,
      recommended: true,
      recommendation_note:
        "Recomendado: maior precisão nas respostas e uso confiável das ferramentas do BYOM.",
      downloaded: true,
      selected: true,
      download_url: "https://example.invalid/qwen.gguf",
    },
    {
      id: "smollm3-3b-q4km",
      name: "SmolLM3-3B (Q4_K_M)",
      provider: "HuggingFaceTB",
      params_b: 3.0,
      quantization: "Q4_K_M",
      hf_repo: "ggml-org/SmolLM3-3B-GGUF",
      hf_revision: "c".repeat(40),
      filename: "SmolLM3-Q4_K_M.gguf",
      size_bytes: 1915305312,
      sha256: "d".repeat(64),
      ram_estimate_gib: 2.8,
      context_default: 8192,
      supports_thinking: false,
      recommended: false,
      recommendation_note:
        "Uso experimental: menor confiabilidade ao acionar ferramentas como geração de imagens.",
      downloaded: true,
      selected: false,
      download_url: "https://example.invalid/smol.gguf",
    },
  ],
  status: {
    state: "stopped",
    model_id: "qwen3.5-2b-q4km",
    backend: "vulkan",
    port: 4002,
    pid: null,
    rss_mib: null,
    error: null,
    binary_installed: true,
    downloaded_models: ["qwen3.5-2b-q4km", "smollm3-3b-q4km"],
    available_backends: ["cpu", "vulkan"],
    idle_s: null,
  },
  recommended_backend: "vulkan",
  selected_model_id: "qwen3.5-2b-q4km",
  selected_backend: "vulkan",
  active_job_id: null,
};

describe("LocalLlmView — recomendação de modelos locais", () => {
  it("exibe o selo Recomendado apenas no card do Qwen3.5-2B e a nota em cada modelo", () => {
    render(
      <LocalLlmView
        data={PAYLOAD_FIXTURE}
        onRefresh={vi.fn(async () => {})}
        onOpenLocalAgent={vi.fn()}
      />,
    );

    const badges = screen.getAllByText("Recomendado");
    expect(badges).toHaveLength(1);
    const qwenHeading = screen.getByRole("heading", { name: "Qwen3.5-2B (Q4_K_M)" });
    expect(qwenHeading.parentElement).toContainElement(badges[0]);

    expect(
      screen.getByText(/maior precisão nas respostas e uso confiável das ferramentas do BYOM/),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Uso experimental: menor confiabilidade ao acionar ferramentas/),
    ).toBeInTheDocument();
  });
});
