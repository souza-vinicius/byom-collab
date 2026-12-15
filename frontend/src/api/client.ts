import type {
  Artifact,
  BrainMode,
  ByomConfig,
  CatalogModelsPayload,
  ConfigPayload,
  Conversation,
  ConversationDetail,
  EnvironmentInfo,
  GpuInfo,
  HarnessInfo,
  InitEnvironmentResult,
  LocalLlmPayload,
  LocalRuntimeStatus,
  SessionEventItem,
  SessionSnapshot,
  TaskInfo,
  UninstallPreview,
  VoicesPayload,
  WorkspaceTree,
} from "./types";

export const UI_TOKEN_HEADER = "X-BYOM-UI-Token";

export function getUiToken(): string {
  const meta = document.querySelector('meta[name="byom-token"]');
  const fromMeta = meta?.getAttribute("content")?.trim();
  if (fromMeta) return fromMeta;
  const cookieMatch = document.cookie.match(/(?:^|;\s*)byom_ui_token=([^;]+)/);
  return cookieMatch ? decodeURIComponent(cookieMatch[1]) : "";
}

export class ApiError extends Error {
  status: number;
  causeText?: string;
  action?: string;
  manualSnippet?: string;

  constructor(
    message: string,
    status: number,
    extra?: { cause?: string; action?: string; manualSnippet?: string },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.causeText = extra?.cause;
    this.action = extra?.action;
    this.manualSnippet = extra?.manualSnippet;
  }
}

async function parseErrorResponse(res: Response): Promise<ApiError> {
  const fallback = `Erro HTTP ${res.status}`;
  try {
    const body = (await res.json()) as Record<string, unknown>;
    const detail =
      typeof body.detail === "string"
        ? body.detail
        : typeof body.message === "string"
          ? body.message
          : fallback;
    return new ApiError(detail, res.status, {
      cause: typeof body.cause === "string" ? body.cause : undefined,
      action: typeof body.action === "string" ? body.action : undefined,
      manualSnippet:
        typeof body.manual_snippet === "string" ? body.manual_snippet : undefined,
    });
  } catch {
    return new ApiError(fallback, res.status);
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getUiToken();
  if (token) {
    headers.set(UI_TOKEN_HEADER, token);
  }
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const res = await fetch(path, { ...init, headers, credentials: "same-origin" });
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  return (await res.json()) as T;
}

export interface SseEvent {
  event: string;
  data: Record<string, unknown>;
}

export async function streamSse(
  path: string,
  options: {
    method?: "GET" | "POST";
    body?: unknown;
    onEvent: (ev: SseEvent) => void;
    signal?: AbortSignal;
  },
): Promise<void> {
  const headers = new Headers();
  const token = getUiToken();
  if (token) {
    headers.set(UI_TOKEN_HEADER, token);
  }
  const init: RequestInit = {
    method: options.method ?? "GET",
    headers,
    credentials: "same-origin",
    signal: options.signal,
  };
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
    init.body = JSON.stringify(options.body);
  }

  const res = await fetch(path, init);
  if (!res.ok) {
    throw await parseErrorResponse(res);
  }
  if (!res.body) {
    throw new ApiError("Resposta SSE sem corpo de stream.", res.status);
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  const flushBlock = (rawBlock: string): void => {
    const trimmed = rawBlock.trim();
    if (!trimmed) return;
    let eventName = "message";
    const dataLines: string[] = [];
    for (const line of rawBlock.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (dataLines.length === 0) return;
    const rawJson = dataLines.join("\n");
    try {
      const parsed = JSON.parse(rawJson) as Record<string, unknown>;
      options.onEvent({ event: eventName, data: parsed });
    } catch {
      options.onEvent({ event: eventName, data: { raw: rawJson } });
    }
  };

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sepIndex = buffer.search(/\r?\n\r?\n/);
    while (sepIndex !== -1) {
      const match = buffer.match(/\r?\n\r?\n/);
      const sepLen = match ? match[0].length : 2;
      const block = buffer.slice(0, sepIndex);
      buffer = buffer.slice(sepIndex + sepLen);
      flushBlock(block);
      sepIndex = buffer.search(/\r?\n\r?\n/);
    }
  }
  buffer += decoder.decode();
  if (buffer.trim()) {
    flushBlock(buffer);
  }
}

export const byomApi = {
  getEnvironment: (probeColab = false) =>
    apiFetch<EnvironmentInfo>(`/api/environment?probe_colab=${probeColab}`),
  initEnvironment: (replaceInvalidSshKey = false) =>
    apiFetch<InitEnvironmentResult>("/api/environment/init", {
      method: "POST",
      body: JSON.stringify({ replace_invalid_ssh_key: replaceInvalidSshKey }),
    }),
  uninstallPreview: () => apiFetch<UninstallPreview>("/api/environment/uninstall-preview"),
  uninstall: () =>
    apiFetch<{ removed: string }>("/api/environment/uninstall", {
      method: "POST",
      body: JSON.stringify({ confirm: true }),
    }),
  getConfig: () => apiFetch<ConfigPayload>("/api/config"),
  patchConfig: (updates: Partial<ByomConfig>) =>
    apiFetch<{ config: ByomConfig; config_path: string }>("/api/config", {
      method: "PATCH",
      body: JSON.stringify({ updates }),
    }),

  getTasks: () => apiFetch<{ tasks: TaskInfo[] }>("/api/catalog/tasks"),
  getGpus: (task?: string) =>
    apiFetch<{ gpus: GpuInfo[] }>(
      task ? `/api/catalog/gpus?task=${encodeURIComponent(task)}` : "/api/catalog/gpus",
    ),
  getModels: (gpu: string, task?: string) => {
    const params = new URLSearchParams({ gpu });
    if (task) params.set("task", task);
    return apiFetch<CatalogModelsPayload>(`/api/catalog/models?${params.toString()}`);
  },

  getSession: (probeColab = false, probeUsage = false) =>
    apiFetch<SessionSnapshot>(
      `/api/session?probe_colab=${probeColab}&probe_usage=${probeUsage}`,
    ),
  configureSession: (profileId: string) =>
    apiFetch<{ profile_id: string; profile_name: string; config: ByomConfig }>(
      "/api/session/configure",
      {
        method: "POST",
        body: JSON.stringify({ profile_id: profileId }),
      },
    ),
  startSessionUp: (force = false) =>
    apiFetch<{ job_id: string; status: string }>("/api/session/up", {
      method: "POST",
      body: JSON.stringify({ force, verbose: true }),
    }),
  stopSessionDown: () =>
    apiFetch<{ confirmed: boolean; events: SessionEventItem[] }>("/api/session/down", {
      method: "POST",
    }),

  getHarness: () => apiFetch<HarnessInfo>("/api/harness"),
  syncHarness: (target: "opencode" | "dsh") =>
    apiFetch<{ target: string; path: string; model: string; changed: boolean }>(
      `/api/harness/${target}`,
      { method: "POST" },
    ),

  getLocalLlm: () => apiFetch<LocalLlmPayload>("/api/local-llm"),
  selectLocalLlm: (modelId?: string, backend?: string) =>
    apiFetch<LocalLlmPayload>("/api/local-llm/select", {
      method: "POST",
      body: JSON.stringify({ model_id: modelId ?? null, backend: backend ?? null }),
    }),
  downloadLocalLlm: (modelId?: string, backend?: string) =>
    apiFetch<{ job_id: string; status: string }>("/api/local-llm/download", {
      method: "POST",
      body: JSON.stringify({ model_id: modelId ?? null, backend: backend ?? null }),
    }),
  startLocalLlm: (modelId?: string, backend?: string) =>
    apiFetch<{ status: LocalRuntimeStatus }>("/api/local-llm/start", {
      method: "POST",
      body: JSON.stringify({ model_id: modelId ?? null, backend: backend ?? null }),
    }),
  stopLocalLlm: () =>
    apiFetch<{ status: LocalRuntimeStatus }>("/api/local-llm/stop", { method: "POST" }),

  getWorkspace: () => apiFetch<{ path: string | null }>("/api/workspace"),
  setWorkspace: (path: string) =>
    apiFetch<{ path: string }>("/api/workspace", {
      method: "POST",
      body: JSON.stringify({ path }),
    }),
  pickWorkspace: () =>
    apiFetch<{ path: string | null; cancelled: boolean }>("/api/workspace/pick", {
      method: "POST",
    }),
  clearWorkspace: () =>
    apiFetch<{ path: null }>("/api/workspace", {
      method: "DELETE",
    }),
  getWorkspaceTree: (path = ".") =>
    apiFetch<WorkspaceTree>(`/api/workspace/tree?path=${encodeURIComponent(path)}`),

  listConversations: (search = "") =>
    apiFetch<{ conversations: Conversation[] }>(
      `/api/conversations?search=${encodeURIComponent(search)}`,
    ),
  createConversation: (payload: {
    title?: string;
    brain_mode?: BrainMode;
    workspace?: string | null;
  }) =>
    apiFetch<{ conversation: Conversation }>("/api/conversations", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getConversation: (id: string) => apiFetch<ConversationDetail>(`/api/conversations/${id}`),
  patchConversation: (
    id: string,
    payload: { title?: string; brain_mode?: BrainMode; workspace?: string | null },
  ) =>
    apiFetch<{ conversation: Conversation }>(`/api/conversations/${id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  deleteConversation: (id: string) =>
    apiFetch<{ deleted: boolean }>(`/api/conversations/${id}`, { method: "DELETE" }),
  cancelTurn: (id: string) =>
    apiFetch<{ cancelled: boolean }>(`/api/conversations/${id}/cancel`, { method: "POST" }),

  generateImage: (payload: {
    prompt: string;
    size: string;
    steps?: number;
    guidance?: number;
    output_dir?: string;
  }) =>
    apiFetch<{ artifact: Artifact; url: string }>("/api/media/images/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  editImage: (form: FormData) =>
    apiFetch<{ artifact: Artifact; url: string }>("/api/media/images/edit", {
      method: "POST",
      body: form,
    }),
  generateAudio: (payload: {
    text: string;
    voice: string;
    language: string;
    output_dir?: string;
  }) =>
    apiFetch<{ artifact: Artifact; url: string }>("/api/media/audio/speech", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  getVoices: () => apiFetch<VoicesPayload>("/api/media/audio/voices"),
  listArtifacts: (kind?: string) => {
    const qs = kind ? `?kind=${encodeURIComponent(kind)}` : "";
    return apiFetch<{ artifacts: Artifact[] }>(`/api/artifacts${qs}`);
  },
  openArtifactsFolder: (kind: "all" | "image" | "audio" = "all") =>
    apiFetch<{ opened: string }>("/api/artifacts/open-folder", {
      method: "POST",
      body: JSON.stringify({ kind }),
    }),
  revealArtifact: (artifactId: string) =>
    apiFetch<{ opened: string }>(`/api/artifacts/${encodeURIComponent(artifactId)}/reveal`, {
      method: "POST",
    }),
};
