import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";

function jsonResp(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("App — navegação 5 telas, catálogo Colab e HITL no Agente", () => {
  afterEach(() => {
    document.head.innerHTML = "";
    delete document.documentElement.dataset.theme;
    document.documentElement.style.colorScheme = "";
    window.localStorage.clear();
    vi.restoreAllMocks();
  });

  it("navega pelas 5 telas, aplica perfil e dispara cartão HITL inline", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-app">';
    Element.prototype.scrollIntoView = vi.fn();

    const configureSpy = vi.fn();
    const initSpy = vi.fn();
    let sshKeyValid = false;
    const encoder = new TextEncoder();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = init?.method ?? "GET";

        if (url.startsWith("/api/session/configure") && method === "POST") {
          configureSpy(JSON.parse(String(init?.body)));
          return jsonResp({
            profile_id: "qwen3.8-27b-32k",
            profile_name: "Qwen3.8 27B 32K",
            config: {},
            config_path: "/tmp/config.toml",
          });
        }
        if (url.startsWith("/api/session")) {
          return jsonResp({
            cfg: {
              gpu: "L4",
              profile: "qwen3.8-27b-32k",
              runtime: "vllm",
              served_model_name: "qwen3.8-27b",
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
            generation_defaults: { steps: 25, guidance: 1.0 },
            active_job_id: null,
            endpoints: {
              base_url: "http://127.0.0.1:4000/v1",
              chat_completions: "http://127.0.0.1:4000/v1/chat/completions",
              images_generations: "http://127.0.0.1:4000/v1/images/generations",
              images_edits: "http://127.0.0.1:4000/v1/images/edits",
              audio_speech: "http://127.0.0.1:4000/v1/audio/speech",
              audio_voices: "http://127.0.0.1:4000/v1/audio/voices",
            },
            curl_snippets: { chat: "curl chat", image: "curl img", audio: "curl audio" },
          });
        }
        if (url.startsWith("/api/local-llm")) {
          return jsonResp({
            models: [
              {
                id: "qwen3.5-2b-q4km",
                name: "Qwen3.5-2B (Q4_K_M)",
                provider: "Qwen",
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
                downloaded: true,
                selected: true,
                download_url: "https://example.invalid/qwen.gguf",
              },
            ],
            status: {
              state: "ready",
              model_id: "qwen3.5-2b-q4km",
              backend: "vulkan",
              port: 4002,
              pid: 4321,
              rss_mib: 674.4,
              error: null,
              binary_installed: true,
              downloaded_models: ["qwen3.5-2b-q4km"],
              available_backends: ["vulkan", "cpu"],
              idle_s: 0.0,
            },
            recommended_backend: "vulkan",
            selected_model_id: "qwen3.5-2b-q4km",
            selected_backend: "vulkan",
            active_job_id: null,
          });
        }
        if (url === "/api/workspace") return jsonResp({ path: "/tmp/ws" });
        if (url.startsWith("/api/conversations?search=")) return jsonResp({ conversations: [] });
        if (url === "/api/conversations" && method === "POST") {
          return jsonResp(
            {
              conversation: {
                id: "conv_ui",
                title: "Crie demo.txt",
                brain_mode: "local",
                workspace: "/tmp/ws",
                created_at: "2026-12-13T12:00:00Z",
                updated_at: "2026-12-13T12:00:00Z",
              },
            },
            201,
          );
        }
        if (url === "/api/conversations/conv_ui/messages" && method === "POST") {
          const sse = new ReadableStream<Uint8Array>({
            start(controller) {
              controller.enqueue(
                encoder.encode(
                  'event: brain_selected\ndata: {"mode":"local","target":"local_llama","profile":"lean_local","model_id":"qwen3.5-2b-q4km","colab_runtime":null,"reason":"manual"}\n\n' +
                    'event: tool_approval_required\ndata: {"approval_id":"apr_ui","batch_id":"b1","index":0,"tool":"write_file","arguments":{"path":"demo.txt","content":"ola"},"risk_level":"confirm_write","diff_preview":"+ola","description":"Escrever demo.txt"}\n\n',
                ),
              );
              controller.close();
            },
          });
          return new Response(sse, { status: 200 });
        }
        if (url === "/api/conversations/conv_ui") {
          return jsonResp({
            conversation: {
              id: "conv_ui",
              title: "Crie demo.txt",
              brain_mode: "local",
              workspace: "/tmp/ws",
              created_at: "2026-12-13T12:00:00Z",
              updated_at: "2026-12-13T12:00:00Z",
            },
            messages: [
              {
                id: "m1",
                conversation_id: "conv_ui",
                role: "user",
                content: "Crie demo.txt",
                thinking: null,
                brain_target: null,
                brain_model: null,
                tool_calls: [],
                created_at: "2026-12-13T12:00:00Z",
              },
            ],
            pending_approvals: [
              {
                id: "apr_ui",
                batch_id: "b1",
                index: 0,
                conversation_id: "conv_ui",
                tool: "write_file",
                arguments: { path: "demo.txt", content: "ola" },
                risk_level: "confirm_write",
                diff_preview: "+ola",
                description: "Escrever demo.txt",
              },
            ],
            artifacts: [],
          });
        }
        if (url === "/api/catalog/tasks") {
          return jsonResp({
            tasks: [
              { id: "texto", titulo: "Gerar Texto", descricao: "Chat e código", disponivel: true, motivo: "" },
              { id: "video", titulo: "Gerar Vídeo", descricao: "Vídeo", disponivel: false, motivo: "Sem runtime" },
            ],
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
                compatible_count: 1,
                dropped_for_memory: 0,
              },
            ],
          });
        }
        if (url.startsWith("/api/catalog/models")) {
          return jsonResp({
            gpu: { id: "L4", label: "NVIDIA L4", vram_gib: 24, bf16: true, vram_approximate: true, note: "", compatible_count: 1, dropped_for_memory: 0 },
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
                notes: [],
                recommended: true,
                active: true,
              },
            ],
          });
        }
        if (url === "/api/media/audio/voices") {
          return jsonResp({ voices: ["vivian"], languages: ["Portuguese"], live: false, warning: "offline" });
        }
        if (url.startsWith("/api/artifacts")) return jsonResp({ artifacts: [] });
        if (url === "/api/environment/init" && method === "POST") {
          const body = JSON.parse(String(init?.body ?? "{}"));
          initSpy(body);
          sshKeyValid = Boolean(body.replace_invalid_ssh_key);
          return jsonResp({
            colab_version: "1.0.0",
            ssh_key_path: "/tmp/byom/ssh",
            ssh_key_created: true,
            ssh_key_backup_path: "/tmp/byom/ssh.invalido.bak",
            config_path: "/tmp/byom/config.toml",
            events: [],
          });
        }
        if (url.startsWith("/api/environment")) {
          return jsonResp({
            ssh_available: true,
            colab_cli_available: true,
            colab_version: "1.0.0",
            colab_error: null,
            byom_home: "/tmp/byom",
            managed_marker: true,
            config_path: "/tmp/byom/config.toml",
            config_exists: true,
            ssh_key_path: "/tmp/byom/ssh",
            ssh_key_exists: true,
            ssh_key_valid: sshKeyValid,
            ssh_key_error: sshKeyValid ? null : "erro libcrypto",
          });
        }
        if (url === "/api/harness") {
          return jsonResp({
            opencode: { path: "/tmp/opencode.json", exists: true, is_jsonc: false, manual_snippet: "{}" },
            dsh: { path: "/tmp/cordis.patch.yml", installed: false },
            harness_recorded: false,
            proxy_url: "http://127.0.0.1:4000/v1",
            active_model: "qwen3.8-27b",
          });
        }
        if (url === "/api/config") {
          return jsonResp({
            config: { proxy_port: 4000, tunnel_port: 4001, idle_timeout_min: 20, max_job_min: 40, watchdog_timeout_s: 60, gpu_high_mem: false },
            config_path: "/tmp/byom/config.toml",
            reasoning_efforts: ["high"],
            runtimes: ["vllm"],
          });
        }
        return jsonResp({});
      }),
    );

    render(<App />);

    expect(await screen.findByText(/Workspace: \/tmp\/ws/)).toBeInTheDocument();

    // Enviar mensagem no Agente e receber approval card inline
    const box = screen.getByPlaceholderText(/Converse com o agente/);
    fireEvent.change(box, { target: { value: "Crie demo.txt" } });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));

    expect(await screen.findByTestId("approval-card-apr_ui")).toBeInTheDocument();

    // Navegar para Sessão & Modelos e aplicar perfil
    fireEvent.click(screen.getByRole("button", { name: "Sessão & Modelos" }));
    const applyBtn = await screen.findByRole("button", {
      name: /Aplicar perfil \(qwen3\.8-27b-32k\)/,
    });
    fireEvent.click(applyBtn);
    await waitFor(() => {
      expect(configureSpy).toHaveBeenCalledWith({ profile_id: "qwen3.8-27b-32k" });
    });

    // Demais 3 telas
    fireEvent.click(screen.getByRole("button", { name: "Estúdio de Mídia" }));
    expect(await screen.findByText(/Galeria de artefatos/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Modelo Local" }));
    expect(await screen.findByText(/Qwen3\.5-2B \(Q4_K_M\)/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Ambiente & Integrações" }));
    expect(await screen.findByText(/OpenCode &/)).toBeInTheDocument();
    const regenBtn = await screen.findByRole("button", {
      name: /Fazer backup e regenerar chave SSH/,
    });
    fireEvent.click(regenBtn);
    await waitFor(() => {
      expect(initSpy).toHaveBeenCalledWith({ replace_invalid_ssh_key: true });
    });
    expect(await screen.findByText(/Backup da chave anterior/)).toBeInTheDocument();
  });

  it("inicia no tema claro e alterna para tema escuro persistindo em localStorage", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-theme">';
    Element.prototype.scrollIntoView = vi.fn();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.startsWith("/api/session")) {
          return jsonResp({
            cfg: { gpu: "L4", profile: "qwen3.8-27b-32k", runtime: "vllm", served_model_name: "qwen3.8-27b" },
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
            curl_snippets: { chat: "curl chat", image: "curl img", audio: "curl audio" },
          });
        }
        if (url.startsWith("/api/local-llm")) {
          return jsonResp({
            models: [],
            status: {
              state: "stopped",
              model_id: null,
              backend: "cpu",
              port: 4002,
              pid: null,
              rss_mib: null,
              error: null,
              binary_installed: false,
              downloaded_models: [],
              available_backends: ["cpu"],
              idle_s: null,
            },
            recommended_backend: "cpu",
            selected_model_id: "qwen3.5-2b-q4km",
            selected_backend: "cpu",
            active_job_id: null,
          });
        }
        if (url === "/api/workspace") return jsonResp({ path: "/tmp/ws" });
        if (url.startsWith("/api/conversations")) return jsonResp({ conversations: [] });
        return jsonResp({});
      }),
    );

    render(<App />);
    expect(await screen.findByText(/Workspace: \/tmp\/ws/)).toBeInTheDocument();
    expect(document.documentElement.dataset.theme).toBe("light");

    const toggleBtn = screen.getByRole("button", { name: "Alternar tema" });
    fireEvent.click(toggleBtn);
    await waitFor(() => {
      expect(document.documentElement.dataset.theme).toBe("dark");
      expect(window.localStorage.getItem("byom-theme")).toBe("dark");
    });

    fireEvent.click(toggleBtn);
    await waitFor(() => {
      expect(document.documentElement.dataset.theme).toBe("light");
      expect(window.localStorage.getItem("byom-theme")).toBe("light");
    });
  });

  it("inicia sem workspace e permite abrir e fechar o workspace pela interface", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-ws">';
    Element.prototype.scrollIntoView = vi.fn();

    let currentWorkspace: string | null = null;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = init?.method ?? "GET";

        if (url.startsWith("/api/session")) {
          return jsonResp({
            cfg: { gpu: "L4", profile: "qwen3.8-27b-32k", runtime: "vllm", served_model_name: "qwen3.8-27b" },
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
          });
        }
        if (url.startsWith("/api/local-llm")) {
          return jsonResp({
            models: [],
            status: {
              state: "stopped",
              model_id: null,
              backend: "cpu",
              port: 4002,
              pid: null,
              rss_mib: null,
              error: null,
              binary_installed: false,
              downloaded_models: [],
              available_backends: ["cpu"],
              idle_s: null,
            },
            recommended_backend: "cpu",
            selected_model_id: "qwen3.5-2b-q4km",
            selected_backend: "cpu",
            active_job_id: null,
          });
        }
        if (url === "/api/workspace" && method === "GET") {
          return jsonResp({ path: currentWorkspace });
        }
        if (url === "/api/workspace/pick" && method === "POST") {
          currentWorkspace = "/tmp/projeto-escolhido";
          return jsonResp({ path: currentWorkspace, cancelled: false });
        }
        if (url === "/api/workspace" && method === "DELETE") {
          currentWorkspace = null;
          return jsonResp({ path: null });
        }
        if (url.startsWith("/api/conversations")) return jsonResp({ conversations: [] });
        return jsonResp({});
      }),
    );

    render(<App />);

    const openBtn = await screen.findByRole("button", { name: "Abrir workspace" });
    fireEvent.click(openBtn);

    expect(await screen.findByText(/Workspace: \/tmp\/projeto-escolhido/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Fechar workspace" }));
    expect(await screen.findByRole("button", { name: "Abrir workspace" })).toBeInTheDocument();
  });

  it("exibe resposta local direta sem caixa de raciocínio", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-local">';
    Element.prototype.scrollIntoView = vi.fn();

    const encoder = new TextEncoder();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = init?.method ?? "GET";

        if (url.startsWith("/api/session")) {
          return jsonResp({
            cfg: { gpu: "L4", profile: "qwen3.8-27b-32k", runtime: "vllm", served_model_name: "qwen3.8-27b" },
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
          });
        }
        if (url.startsWith("/api/local-llm")) {
          return jsonResp({
            models: [],
            status: {
              state: "ready",
              model_id: "smollm3-3b-q4km",
              backend: "vulkan",
              port: 4002,
              pid: 99,
              rss_mib: 2200,
              error: null,
              binary_installed: true,
              downloaded_models: ["smollm3-3b-q4km"],
              available_backends: ["cpu", "vulkan"],
              idle_s: 0,
            },
            recommended_backend: "vulkan",
            selected_model_id: "smollm3-3b-q4km",
            selected_backend: "vulkan",
            active_job_id: null,
          });
        }
        if (url === "/api/workspace") return jsonResp({ path: "/tmp/ws" });
        if (url.split("?")[0] === "/api/conversations" && method === "GET") {
          return jsonResp({ conversations: [] });
        }
        if (url === "/api/conversations" && method === "POST") {
          return jsonResp({
            conversation: {
              id: "conv_direct",
              title: "Nova",
              brain_mode: "local",
              workspace: "/tmp/ws",
              created_at: "2026-12-13T12:00:00Z",
              updated_at: "2026-12-13T12:00:00Z",
            },
          });
        }
        if (url === "/api/conversations/conv_direct/messages" && method === "POST") {
          const sse = new ReadableStream<Uint8Array>({
            start(controller) {
              controller.enqueue(
                encoder.encode(
                  'event: brain_selected\ndata: {"mode":"local","target":"local_llama","profile":"lean_local","model_id":"smollm3-3b-q4km","colab_runtime":null,"reason":"manual"}\n\n' +
                    'event: token\ndata: {"text":"O projeto aberto está vazio."}\n\n' +
                    'event: done\ndata: {"message_id":"m2","content":"O projeto aberto está vazio.","thinking":null}\n\n',
                ),
              );
              controller.close();
            },
          });
          return new Response(sse, { status: 200 });
        }
        if (url === "/api/conversations/conv_direct") {
          return jsonResp({
            conversation: {
              id: "conv_direct",
              title: "Testes",
              brain_mode: "local",
              workspace: "/tmp/ws",
              created_at: "2026-12-13T12:00:00Z",
              updated_at: "2026-12-13T12:00:00Z",
            },
            messages: [
              {
                id: "m1",
                conversation_id: "conv_direct",
                role: "user",
                content: "Revise os testes atuais",
                thinking: null,
                brain_target: null,
                brain_model: null,
                tool_calls: [],
                created_at: "2026-12-13T12:00:00Z",
              },
              {
                id: "m2",
                conversation_id: "conv_direct",
                role: "assistant",
                content: "O projeto aberto está vazio.",
                thinking: null,
                brain_target: "local_llama",
                brain_model: "smollm3-3b-q4km",
                tool_calls: [],
                created_at: "2026-12-13T12:00:01Z",
              },
            ],
            pending_approvals: [],
            artifacts: [],
          });
        }
        return jsonResp({});
      }),
    );

    render(<App />);

    const box = await screen.findByPlaceholderText(/Converse com o agente/);
    fireEvent.change(box, { target: { value: "Revise os testes atuais" } });
    fireEvent.click(screen.getByRole("button", { name: "Enviar" }));

    expect(await screen.findByText("O projeto aberto está vazio.")).toBeInTheDocument();
    expect(screen.queryByText("Raciocínio do modelo")).not.toBeInTheDocument();
    expect(screen.queryByText("Raciocinando...")).not.toBeInTheDocument();
  });

  it("preserva o log e o stepper do session_up ao navegar para outra aba e retornar", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-session-log">';
    Element.prototype.scrollIntoView = vi.fn();

    const encoder = new TextEncoder();
    let sseController!: ReadableStreamDefaultController<Uint8Array>;

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = typeof input === "string" ? input : input.toString();
        const method = init?.method ?? "GET";

        if (url.startsWith("/api/session/up") && method === "POST") {
          return jsonResp({ job_id: "job_tab", status: "running" }, 202);
        }
        if (url === "/api/session/jobs/job_tab/events") {
          const sse = new ReadableStream<Uint8Array>({
            start(controller) {
              sseController = controller;
              controller.enqueue(
                encoder.encode(
                  'event: step\ndata: {"step":"1/5","message":"[1/5] Checking local configuration"}\n\n' +
                    'event: step\ndata: {"step":"4/5","message":"[4/5] Uploading the worker and starting the model"}\n\n',
                ),
              );
            },
          });
          return new Response(sse, { status: 200 });
        }
        if (url.startsWith("/api/session")) {
          return jsonResp({
            cfg: { gpu: "T4", profile: "flux-3-image-klein-q5k", runtime: "image", served_model_name: "flux-3" },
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
          });
        }
        if (url.startsWith("/api/local-llm")) {
          return jsonResp({
            models: [],
            status: {
              state: "stopped",
              model_id: null,
              backend: "cpu",
              port: 4002,
              pid: null,
              rss_mib: null,
              error: null,
              binary_installed: false,
              downloaded_models: [],
              available_backends: ["cpu"],
              idle_s: null,
            },
            recommended_backend: "cpu",
            selected_model_id: "qwen3.5-2b-q4km",
            selected_backend: "cpu",
            active_job_id: null,
          });
        }
        if (url === "/api/workspace") return jsonResp({ path: "/tmp/ws" });
        if (url.split("?")[0] === "/api/conversations") return jsonResp({ conversations: [] });
        if (url === "/api/catalog/tasks") {
          return jsonResp({
            tasks: [{ id: "texto", titulo: "Gerar Texto", descricao: "Chat", disponivel: true, motivo: "" }],
          });
        }
        if (url.startsWith("/api/catalog/gpus")) {
          return jsonResp({
            gpus: [
              {
                id: "T4",
                label: "NVIDIA T4",
                vram_gib: 15,
                bf16: false,
                vram_approximate: false,
                note: "",
                compatible_count: 0,
                dropped_for_memory: 0,
              },
            ],
          });
        }
        if (url.startsWith("/api/catalog/models")) {
          return jsonResp({
            gpu: {
              id: "T4",
              label: "NVIDIA T4",
              vram_gib: 15,
              bf16: false,
              vram_approximate: false,
              note: "",
              compatible_count: 0,
              dropped_for_memory: 0,
            },
            task: "texto",
            dropped_for_memory: 0,
            recommended_profile_id: null,
            models: [],
          });
        }
        return jsonResp({});
      }),
    );

    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Sessão & Modelos" }));
    const startBtn = await screen.findByRole("button", { name: "Iniciar sessão" });
    fireEvent.click(startBtn);

    expect(await screen.findByText(/\[1\/5\] Checking local configuration/)).toBeInTheDocument();
    expect(screen.getByText(/\[4\/5\] Uploading the worker and starting the model/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Iniciar sessão" })).toBeDisabled();

    // Navega para outra aba enquanto o bootstrap roda e recebe novos logs
    fireEvent.click(screen.getByRole("button", { name: "Agente" }));
    expect(await screen.findByPlaceholderText(/Converse com o agente/)).toBeInTheDocument();

    sseController.enqueue(
      encoder.encode('event: log\ndata: {"message":"[byom-bootstrap] Starting image"}\n\n'),
    );

    // Retorna para Sessão & Modelos e confirma que o painel inteiro permanece visível
    fireEvent.click(screen.getByRole("button", { name: "Sessão & Modelos" }));
    expect(await screen.findByText(/\[1\/5\] Checking local configuration/)).toBeInTheDocument();
    expect(screen.getByText(/\[4\/5\] Uploading the worker and starting the model/)).toBeInTheDocument();
    expect(screen.getByText(/\[byom-bootstrap\] Starting image/)).toBeInTheDocument();
    const bootstrapChip = screen.getByText("Bootstrap").parentElement;
    expect(bootstrapChip?.className).toContain("bg-accent-soft");
    expect(screen.getByRole("button", { name: "Iniciar sessão" })).toBeDisabled();

    // Conclui o job e valida feedback + reabilitação do botão
    sseController.enqueue(encoder.encode('event: done\ndata: {"session":"byom-d86ec016"}\n\n'));
    sseController.close();

    expect(await screen.findByText("Sessão do Colab pronta para uso.")).toBeInTheDocument();
    expect(screen.getByText(/Sessão pronta: byom-d86ec016/)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Iniciar sessão" })).toBeEnabled();
    });
  });

  it("reconecta automaticamente ao active_job_id em andamento ao carregar o App", async () => {
    document.head.innerHTML = '<meta name="byom-token" content="tok-reattach">';
    Element.prototype.scrollIntoView = vi.fn();

    const encoder = new TextEncoder();

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();

        if (url === "/api/session/jobs/job_reattach/events") {
          const sse = new ReadableStream<Uint8Array>({
            start(controller) {
              controller.enqueue(
                encoder.encode(
                  'event: step\ndata: {"step":"3/5","message":"[3/5] Allocating a Colab runtime"}\n\n',
                ),
              );
            },
          });
          return new Response(sse, { status: 200 });
        }
        if (url.startsWith("/api/session")) {
          return jsonResp({
            cfg: { gpu: "L4", profile: "qwen3.8-27b-32k", runtime: "vllm", served_model_name: "qwen3.8-27b" },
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
            active_job_id: "job_reattach",
            endpoints: {
              base_url: "http://127.0.0.1:4000/v1",
              chat_completions: "http://127.0.0.1:4000/v1/chat/completions",
              images_generations: "http://127.0.0.1:4000/v1/images/generations",
              images_edits: "http://127.0.0.1:4000/v1/images/edits",
              audio_speech: "http://127.0.0.1:4000/v1/audio/speech",
              audio_voices: "http://127.0.0.1:4000/v1/audio/voices",
            },
            curl_snippets: { chat: "curl", image: "curl", audio: "curl" },
          });
        }
        if (url.startsWith("/api/local-llm")) {
          return jsonResp({
            models: [],
            status: {
              state: "stopped",
              model_id: null,
              backend: "cpu",
              port: 4002,
              pid: null,
              rss_mib: null,
              error: null,
              binary_installed: false,
              downloaded_models: [],
              available_backends: ["cpu"],
              idle_s: null,
            },
            recommended_backend: "cpu",
            selected_model_id: "qwen3.5-2b-q4km",
            selected_backend: "cpu",
            active_job_id: null,
          });
        }
        if (url === "/api/workspace") return jsonResp({ path: "/tmp/ws" });
        if (url.split("?")[0] === "/api/conversations") return jsonResp({ conversations: [] });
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
                compatible_count: 0,
                dropped_for_memory: 0,
              },
            ],
          });
        }
        if (url.startsWith("/api/catalog/models")) {
          return jsonResp({
            gpu: {
              id: "L4",
              label: "NVIDIA L4",
              vram_gib: 24,
              bf16: true,
              vram_approximate: true,
              note: "",
              compatible_count: 0,
              dropped_for_memory: 0,
            },
            task: "texto",
            dropped_for_memory: 0,
            recommended_profile_id: null,
            models: [],
          });
        }
        return jsonResp({});
      }),
    );

    render(<App />);

    fireEvent.click(await screen.findByRole("button", { name: "Sessão & Modelos" }));
    expect(await screen.findByText(/\[3\/5\] Allocating a Colab runtime/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Iniciar sessão" })).toBeDisabled();
  });
});
