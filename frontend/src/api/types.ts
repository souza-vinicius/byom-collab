export type BrainMode = "auto" | "local" | "colab";
export type BrainTarget = "colab_chat" | "local_llama";
export type RiskLevel = "safe" | "confirm_write" | "confirm_exec";

export interface ByomConfig {
  model: string;
  max_model_len: number;
  reasoning_effort: string | null;
  proxy_port: number;
  tunnel_port: number;
  gateway_port: number;
  vllm_port: number;
  idle_timeout_min: number;
  max_job_min: number;
  bootstrap_timeout_min: number;
  watchdog_timeout_s: number;
  gpu: string;
  gpu_high_mem: boolean;
  profile: string;
  runtime: string;
  served_model_name: string;
  gpu_memory_utilization: number;
  kv_cache_dtype: string;
  enable_auto_tool_choice: boolean;
  tool_call_parser: string | null;
  reasoning_parser: string | null;
  ssh_key: string;
  vllm_spec: string;
  vllm_enforce_eager: boolean;
  vllm_language_model_only: boolean;
}

export interface ConfigPayload {
  config: ByomConfig;
  config_path: string;
  reasoning_efforts: string[];
  runtimes: string[];
}

export interface EnvironmentInfo {
  ssh_available: boolean;
  colab_cli_available: boolean;
  colab_version: string | null;
  colab_error: string | null;
  byom_home: string;
  managed_marker: boolean;
  config_path: string;
  config_exists: boolean;
  ssh_key_path: string;
  ssh_key_exists: boolean;
  ssh_key_valid: boolean;
  ssh_key_error: string | null;
}

export interface SessionEventItem {
  kind: string;
  message: string;
  step?: string | null;
  elapsed_s?: number | null;
  attempt?: number | null;
  status?: string | null;
  data?: Record<string, unknown> | null;
}

export interface InitEnvironmentResult {
  colab_version: string;
  ssh_key_path: string;
  ssh_key_created: boolean;
  ssh_key_backup_path?: string | null;
  config_path: string;
  events: SessionEventItem[];
}

export interface UninstallPreview {
  home: string;
  marker_path: string;
  entries: string[];
}

export interface TaskInfo {
  id: string;
  titulo: string;
  descricao: string;
  disponivel: boolean;
  motivo: string;
}

export interface GpuInfo {
  id: string;
  label: string;
  vram_gib: number;
  bf16: boolean;
  vram_approximate: boolean;
  note: string;
  compatible_count: number;
  dropped_for_memory: number;
}

export interface CatalogModel {
  model_id: string;
  model_name: string;
  provider: string;
  family: string;
  runtime: string;
  variant_id: string;
  variant_label: string;
  profile_id: string;
  package_owner: string;
  required_gib: number;
  available_gib: number;
  context_doc: number;
  context_served: number;
  context_reason: string;
  vision_gib: number;
  supports_vision: boolean;
  generation_defaults: Record<string, number | string | number[]>;
  reasoning_effort: string | null;
  notes: string[];
  recommended: boolean;
  active: boolean;
}

export interface CatalogModelsPayload {
  gpu: GpuInfo;
  task: string | null;
  dropped_for_memory: number;
  recommended_profile_id: string | null;
  models: CatalogModel[];
}

export interface SessionStateInfo {
  session: string;
  endpoint: string;
  created_at: string;
  daemon_pid: number | null;
  watchdog_pid: number | null;
}

export interface OrphanSession {
  name: string | null;
  hardware: string;
  state: string | null;
  endpoint: string;
  shape: string;
  variant: string;
}

export interface SessionSnapshot {
  cfg: ByomConfig;
  state: SessionStateInfo | null;
  state_error: string | null;
  orphans: OrphanSession[];
  colab_state: string | null;
  colab_hardware: string | null;
  colab_error: string | null;
  daemon: Record<string, unknown> | null;
  usage: string | null;
  harness_recorded: boolean;
  vision_capability: boolean | null;
  generation_defaults: Record<string, number | string | number[]>;
  active_job_id: string | null;
  endpoints: {
    base_url: string;
    chat_completions: string;
    images_generations: string;
    images_edits: string;
    audio_speech: string;
    audio_voices: string;
  };
  curl_snippets: {
    chat: string;
    image: string;
    audio: string;
  };
}

export interface HarnessInfo {
  opencode: {
    path: string;
    exists: boolean;
    is_jsonc: boolean;
    manual_snippet: string;
  };
  dsh: {
    path: string;
    installed: boolean;
  };
  harness_recorded: boolean;
  proxy_url: string;
  active_model: string;
}

export interface LocalModelSpec {
  id: string;
  name: string;
  provider: string;
  params_b: number;
  quantization: string;
  hf_repo: string;
  hf_revision: string;
  filename: string;
  size_bytes: number;
  sha256: string;
  ram_estimate_gib: number;
  context_default: number;
  supports_thinking: boolean;
  recommended?: boolean;
  recommendation_note?: string;
  downloaded: boolean;
  selected: boolean;
  download_url: string;
}

export interface LocalRuntimeStatus {
  state: "stopped" | "starting" | "ready" | "error";
  model_id: string | null;
  backend: string;
  port: number;
  pid: number | null;
  rss_mib: number | null;
  error: string | null;
  binary_installed: boolean;
  downloaded_models: string[];
  available_backends: string[];
  idle_s: number | null;
}

export interface LocalLlmPayload {
  models: LocalModelSpec[];
  status: LocalRuntimeStatus;
  recommended_backend: string;
  selected_model_id: string;
  selected_backend: string;
  active_job_id: string | null;
}

export interface DownloadProgressEvent {
  target: string;
  downloaded_bytes: number;
  total_bytes: number | null;
  done: boolean;
}

export interface WorkspaceTreeEntry {
  name: string;
  path: string;
  is_dir: boolean;
  size: number | null;
}

export interface WorkspaceTree {
  root: string;
  path: string;
  entries: WorkspaceTreeEntry[];
}

export interface Conversation {
  id: string;
  title: string;
  brain_mode: BrainMode;
  workspace: string | null;
  created_at: string;
  updated_at: string;
}

export interface ToolCallRecord {
  id?: string;
  name: string;
  args: Record<string, unknown>;
}

export interface ChatMessage {
  id: string;
  conversation_id: string;
  role: "user" | "assistant" | string;
  content: string;
  thinking: string | null;
  brain_target: BrainTarget | null;
  brain_model: string | null;
  tool_calls: ToolCallRecord[];
  created_at: string;
}

export interface PendingApproval {
  id: string;
  batch_id: string;
  index: number;
  conversation_id: string;
  tool: string;
  arguments: Record<string, unknown>;
  risk_level: RiskLevel;
  diff_preview: string | null;
  description: string;
}

export interface Artifact {
  id: string;
  conversation_id: string | null;
  kind: "image" | "audio" | string;
  path: string;
  mime_type: string;
  prompt: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  url: string;
  exists?: boolean;
}

export interface ConversationDetail {
  conversation: Conversation;
  messages: ChatMessage[];
  pending_approvals: PendingApproval[];
  artifacts: Artifact[];
}

export interface VoicesPayload {
  voices: string[];
  languages: string[];
  live: boolean;
  warning: string | null;
}

export interface BrainSelectedEvent {
  mode: BrainMode;
  target: BrainTarget;
  profile: string;
  model_id: string;
  colab_runtime: string | null;
  reason: string;
}
