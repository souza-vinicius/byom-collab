import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bot,
  Brain,
  ChevronDown,
  ChevronRight,
  Cpu,
  FileCode2,
  Folder,
  FolderOpen,
  ImagePlus,
  MessageSquarePlus,
  PanelLeft,
  Pencil,
  Search,
  Send,
  Square,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { ApiError, byomApi, streamSse, type SseEvent } from "../api/client";
import type {
  Artifact,
  BrainMode,
  BrainSelectedEvent,
  ChatMessage,
  Conversation,
  LocalLlmPayload,
  PendingApproval,
  SessionSnapshot,
  ToolCallRecord,
  WorkspaceTree,
} from "../api/types";
import { ApprovalCard } from "../components/ApprovalCard";
import { MarkdownView } from "../components/MarkdownView";
import { MediaLightbox } from "../components/MediaLightbox";

interface AgentViewProps {
  session: SessionSnapshot | null;
  localLlm: LocalLlmPayload | null;
  workspace: string | null;
  onWorkspaceChange: (path: string | null) => void;
  onRefreshGlobal: () => void;
  initialMode?: BrainMode | null;
}

interface LiveToolResult {
  tool: string;
  tool_call_id?: string | null;
  content: string;
}

const STARTER_PROMPTS = [
  "Explique a arquitetura deste workspace e liste os arquivos principais.",
  "Revise os testes atuais e aponte lacunas de cobertura.",
  "Gere uma imagem de referência para a interface e salve no estúdio.",
];

export function AgentView({
  workspace,
  onWorkspaceChange,
  onRefreshGlobal,
  initialMode = null,
}: AgentViewProps) {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [search, setSearch] = useState("");
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [pendingApprovals, setPendingApprovals] = useState<PendingApproval[]>([]);
  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [brainMode, setBrainMode] = useState<BrainMode>(initialMode ?? "auto");
  const [liveBrain, setLiveBrain] = useState<BrainSelectedEvent | null>(null);

  const [railOpen, setRailOpen] = useState(false);
  const [wsInput, setWsInput] = useState(workspace ?? "");
  const [wsError, setWsError] = useState<string | null>(null);
  const [treeOpen, setTreeOpen] = useState(false);
  const [tree, setTree] = useState<WorkspaceTree | null>(null);
  const [treePath, setTreePath] = useState(".");

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState("");

  const [prompt, setPrompt] = useState("");
  const [attachBarOpen, setAttachBarOpen] = useState(false);
  const [attachments, setAttachments] = useState<string[]>([]);
  const [attachmentInput, setAttachmentInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [liveThinking, setLiveThinking] = useState<string | null>(null);
  const [liveText, setLiveText] = useState("");
  const [liveTools, setLiveTools] = useState<ToolCallRecord[]>([]);
  const [liveResults, setLiveResults] = useState<LiveToolResult[]>([]);
  const [turnError, setTurnError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<{ url: string; caption?: string } | null>(null);

  const bottomRef = useRef<HTMLDivElement | null>(null);
  const skipLoadForIdRef = useRef<string | null>(null);

  const [pickingWs, setPickingWs] = useState(false);

  useEffect(() => {
    setWsInput(workspace ?? "");
  }, [workspace]);

  useEffect(() => {
    if (initialMode) {
      setBrainMode(initialMode);
    }
  }, [initialMode]);

  const loadConversations = useCallback(
    async (query = search) => {
      const data = await byomApi.listConversations(query);
      setConversations(data.conversations);
      if (data.conversations.length > 0 && !activeId) {
        setActiveId(data.conversations[0].id);
      }
    },
    [activeId, search],
  );

  const loadDetail = useCallback(
    async (cid: string) => {
      const detail = await byomApi.getConversation(cid);
      setMessages(detail.messages);
      setPendingApprovals(detail.pending_approvals);
      setArtifacts(detail.artifacts);
      setBrainMode(detail.conversation.brain_mode);
      if (detail.conversation.workspace && !workspace) {
        setWsInput(detail.conversation.workspace);
      }
    },
    [workspace],
  );

  useEffect(() => {
    void loadConversations("");
  }, [loadConversations]);

  useEffect(() => {
    if (activeId) {
      if (skipLoadForIdRef.current === activeId) {
        skipLoadForIdRef.current = null;
        return;
      }
      setLiveBrain(null);
      setTurnError(null);
      void loadDetail(activeId);
    } else {
      setMessages([]);
      setPendingApprovals([]);
      setArtifacts([]);
    }
  }, [activeId, loadDetail]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, liveText, pendingApprovals.length]);

  const loadTree = async (targetPath = ".") => {
    try {
      const data = await byomApi.getWorkspaceTree(targetPath);
      setTree(data);
      setTreePath(data.path);
      setWsError(null);
    } catch (err) {
      setWsError(err instanceof Error ? err.message : "Falha ao listar arquivos.");
    }
  };

  const handleApplyWorkspace = async () => {
    if (!wsInput.trim()) return;
    try {
      const res = await byomApi.setWorkspace(wsInput.trim());
      setWsError(null);
      onWorkspaceChange(res.path);
      if (activeId) {
        await byomApi.patchConversation(activeId, { workspace: res.path });
      }
      if (treeOpen) {
        await loadTree(".");
      }
      onRefreshGlobal();
    } catch (err) {
      setWsError(err instanceof Error ? err.message : "Workspace inválido.");
    }
  };

  const handlePickWorkspace = async () => {
    if (pickingWs) return;
    setPickingWs(true);
    setWsError(null);
    try {
      const res = await byomApi.pickWorkspace();
      if (res.cancelled || !res.path) {
        return;
      }
      setWsInput(res.path);
      onWorkspaceChange(res.path);
      if (activeId) {
        await byomApi.patchConversation(activeId, { workspace: res.path });
      }
      if (treeOpen) {
        await loadTree(".");
      }
      onRefreshGlobal();
    } catch (err) {
      setWsError(
        err instanceof Error ? err.message : "Não foi possível abrir o seletor de pastas.",
      );
    } finally {
      setPickingWs(false);
    }
  };

  const handleClearWorkspace = async () => {
    setWsError(null);
    try {
      await byomApi.clearWorkspace();
      setWsInput("");
      setTree(null);
      setTreeOpen(false);
      onWorkspaceChange(null);
      onRefreshGlobal();
    } catch (err) {
      setWsError(err instanceof Error ? err.message : "Falha ao fechar workspace.");
    }
  };

  const handleCreateConversation = async () => {
    const created = await byomApi.createConversation({
      title: "Nova conversa",
      brain_mode: brainMode,
      workspace: workspace ?? undefined,
    });
    setConversations((prev) => [created.conversation, ...prev]);
    setActiveId(created.conversation.id);
    setMessages([]);
    setPendingApprovals([]);
    setArtifacts([]);
    setLiveBrain(null);
    setRailOpen(false);
  };

  const handleDeleteConversation = async (cid: string) => {
    await byomApi.deleteConversation(cid);
    const remaining = conversations.filter((c) => c.id !== cid);
    setConversations(remaining);
    if (activeId === cid) {
      setActiveId(remaining[0]?.id ?? null);
    }
  };

  const handleRenameSubmit = async (cid: string) => {
    if (!renameText.trim()) {
      setRenamingId(null);
      return;
    }
    const updated = await byomApi.patchConversation(cid, { title: renameText.trim() });
    setConversations((prev) => prev.map((c) => (c.id === cid ? updated.conversation : c)));
    setRenamingId(null);
  };

  const handleModeChange = async (next: BrainMode) => {
    setBrainMode(next);
    if (activeId) {
      const updated = await byomApi.patchConversation(activeId, { brain_mode: next });
      setConversations((prev) => prev.map((c) => (c.id === activeId ? updated.conversation : c)));
    }
  };

  const handleSseEvent = (ev: SseEvent) => {
    if (ev.event === "brain_selected") {
      setLiveBrain(ev.data as unknown as BrainSelectedEvent);
    } else if (ev.event === "thinking") {
      const t = typeof ev.data.text === "string" ? ev.data.text : "";
      if (t) setLiveThinking((prev) => (prev ? `${prev}\n${t}` : t));
    } else if (ev.event === "token") {
      const t = typeof ev.data.text === "string" ? ev.data.text : "";
      if (t) setLiveText((prev) => (prev ? `${prev}\n${t}` : t));
    } else if (ev.event === "tool_call_started") {
      setLiveTools((prev) => [
        ...prev,
        {
          id: typeof ev.data.id === "string" ? ev.data.id : undefined,
          name: String(ev.data.name ?? ""),
          args: (ev.data.args as Record<string, unknown>) ?? {},
        },
      ]);
    } else if (ev.event === "tool_result") {
      setLiveResults((prev) => [
        ...prev,
        {
          tool: String(ev.data.tool ?? ""),
          tool_call_id:
            typeof ev.data.tool_call_id === "string" ? ev.data.tool_call_id : undefined,
          content: String(ev.data.content ?? ""),
        },
      ]);
    } else if (ev.event === "tool_approval_required") {
      const item: PendingApproval = {
        id: String(ev.data.approval_id ?? ""),
        batch_id: String(ev.data.batch_id ?? ""),
        index: Number(ev.data.index ?? 0),
        conversation_id: activeId ?? "",
        tool: String(ev.data.tool ?? ""),
        arguments: (ev.data.arguments as Record<string, unknown>) ?? {},
        risk_level: (ev.data.risk_level as PendingApproval["risk_level"]) ?? "confirm_write",
        diff_preview: typeof ev.data.diff_preview === "string" ? ev.data.diff_preview : null,
        description: String(ev.data.description ?? ""),
      };
      setPendingApprovals((prev) => [...prev.filter((p) => p.id !== item.id), item]);
    } else if (ev.event === "approval_resolved") {
      const id = String(ev.data.approval_id ?? "");
      setPendingApprovals((prev) => prev.filter((p) => p.id !== id));
    } else if (ev.event === "artifact_created") {
      const artId = String(ev.data.id ?? "");
      if (artId) {
        const art: Artifact = {
          id: artId,
          conversation_id: activeId,
          kind: String(ev.data.kind ?? "image"),
          path: String(ev.data.path ?? ""),
          mime_type: String(ev.data.mime_type ?? "image/png"),
          prompt: typeof ev.data.prompt === "string" ? ev.data.prompt : null,
          metadata: {},
          created_at: new Date().toISOString(),
          url: `/api/artifacts/${artId}/content`,
        };
        setArtifacts((prev) => [art, ...prev.filter((a) => a.id !== art.id)]);
      }
    } else if (ev.event === "error") {
      setTurnError(String(ev.data.message ?? "Erro na execução do agente."));
    } else if (ev.event === "cancelled") {
      setTurnError("Execução cancelada pelo usuário.");
    }
  };

  const resetLiveBuffer = () => {
    setLiveThinking(null);
    setLiveText("");
    setLiveTools([]);
    setLiveResults([]);
  };

  const handleSend = async () => {
    const trimmed = prompt.trim();
    if (!trimmed || streaming) return;

    let cid = activeId;
    if (!cid) {
      const created = await byomApi.createConversation({
        title: trimmed.slice(0, 60),
        brain_mode: brainMode,
        workspace: workspace ?? undefined,
      });
      cid = created.conversation.id;
      skipLoadForIdRef.current = cid;
      setConversations((prev) => [created.conversation, ...prev]);
      setActiveId(cid);
    }

    const optimisticUser: ChatMessage = {
      id: `local-${Date.now()}`,
      conversation_id: cid,
      role: "user",
      content: trimmed,
      thinking: null,
      brain_target: null,
      brain_model: null,
      tool_calls: [],
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, optimisticUser]);
    setPrompt("");
    const attachedNow = [...attachments];
    setAttachments([]);
    setAttachBarOpen(false);
    setTurnError(null);
    resetLiveBuffer();
    setStreaming(true);

    try {
      await streamSse(`/api/conversations/${cid}/messages`, {
        method: "POST",
        body: {
          content: trimmed,
          mode: brainMode,
          workspace: workspace ?? undefined,
          attachments: attachedNow,
        },
        onEvent: handleSseEvent,
      });
      await loadDetail(cid);
      await loadConversations();
      onRefreshGlobal();
    } catch (err) {
      setTurnError(err instanceof ApiError ? err.message : "Falha na comunicação com o agente.");
    } finally {
      setStreaming(false);
      resetLiveBuffer();
    }
  };

  const handleCancel = async () => {
    if (!activeId) return;
    await byomApi.cancelTurn(activeId);
  };

  const handleResolveApproval = async (
    approvalId: string,
    payload: {
      decision: "approve" | "reject" | "edit";
      edited_args?: Record<string, unknown>;
      reason?: string;
    },
  ) => {
    if (!activeId) return;
    setTurnError(null);
    setStreaming(true);
    try {
      await streamSse(`/api/approvals/${approvalId}`, {
        method: "POST",
        body: payload,
        onEvent: handleSseEvent,
      });
      await loadDetail(activeId);
      await loadConversations();
      onRefreshGlobal();
    } catch (err) {
      setTurnError(err instanceof Error ? err.message : "Falha ao processar aprovação.");
    } finally {
      setStreaming(false);
      resetLiveBuffer();
    }
  };

  return (
    <div className="relative flex h-full min-h-0 bg-canvas">
      {/* Backdrop mobile para trilho de conversas */}
      {railOpen && (
        <div
          aria-hidden="true"
          onClick={() => setRailOpen(false)}
          className="fixed inset-0 z-30 bg-black/45 md:hidden"
        />
      )}

      {/* Trilho esquerdo: conversas e workspace */}
      <aside
        className={`${
          railOpen ? "fixed inset-y-0 left-0 z-40 flex" : "hidden"
        } w-72 shrink-0 flex-col border-r border-line bg-panel md:static md:flex`}
      >
        <div className="flex items-center justify-between gap-2 border-b border-line px-3.5 py-3">
          <h2 className="text-[13px] font-semibold text-ink">Conversas</h2>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={handleCreateConversation}
              className="inline-flex items-center gap-1.5 rounded-md bg-accent px-2.5 py-1 text-xs font-medium text-white transition-colors hover:bg-accent-hover"
            >
              <MessageSquarePlus className="h-3.5 w-3.5" />
              Nova
            </button>
            <button
              type="button"
              onClick={() => setRailOpen(false)}
              aria-label="Fechar lista de conversas"
              className="rounded-md p-1 text-ink-secondary hover:bg-sunken hover:text-ink md:hidden"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="px-3 pt-2.5 pb-2">
          <div className="relative">
            <Search className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-ink-muted" />
            <input
              type="text"
              value={search}
              onChange={(e) => {
                const q = e.target.value;
                setSearch(q);
                void loadConversations(q);
              }}
              placeholder="Buscar conversas..."
              className="w-full rounded-md border border-line bg-raised py-1.5 pr-2.5 pl-8 text-xs text-ink placeholder-ink-muted focus:border-accent focus:outline-none"
            />
          </div>
        </div>

        <div className="flex-1 space-y-0.5 overflow-y-auto px-2 py-1">
          {conversations.length === 0 && (
            <p className="px-3 py-6 text-center text-xs text-ink-muted">
              Nenhuma conversa ainda. Envie uma mensagem para iniciar.
            </p>
          )}
          {conversations.map((conv) => {
            const selected = conv.id === activeId;
            return (
              <div
                key={conv.id}
                className={`group flex items-center justify-between gap-1 rounded-md border-l-2 px-2.5 py-2 text-xs transition-colors ${
                  selected
                    ? "border-l-accent bg-accent-soft font-medium text-accent-ink"
                    : "border-l-transparent text-ink-secondary hover:bg-sunken/70 hover:text-ink"
                }`}
              >
                {renamingId === conv.id ? (
                  <input
                    autoFocus
                    value={renameText}
                    onChange={(e) => setRenameText(e.target.value)}
                    onBlur={() => void handleRenameSubmit(conv.id)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") void handleRenameSubmit(conv.id);
                      if (e.key === "Escape") setRenamingId(null);
                    }}
                    className="w-full rounded border border-accent bg-raised px-1.5 py-0.5 text-xs text-ink focus:outline-none"
                  />
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        setActiveId(conv.id);
                        setRailOpen(false);
                      }}
                      className="flex-1 truncate text-left"
                    >
                      {conv.title}
                    </button>
                    <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
                      <button
                        type="button"
                        aria-label="Renomear conversa"
                        onClick={() => {
                          setRenamingId(conv.id);
                          setRenameText(conv.title);
                        }}
                        className="rounded p-1 text-ink-muted hover:bg-raised hover:text-ink"
                      >
                        <Pencil className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        aria-label="Excluir conversa"
                        onClick={() => void handleDeleteConversation(conv.id)}
                        className="rounded p-1 text-ink-muted hover:bg-danger-bg hover:text-danger"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </>
                )}
              </div>
            );
          })}
        </div>

        {/* Workspace confinado */}
        <div className="border-t border-line p-3">
          <div className="mb-2 flex items-center justify-between text-xs">
            <span className="inline-flex items-center gap-1.5 font-semibold text-ink">
              <FolderOpen className="h-3.5 w-3.5 text-accent" />
              Workspace confinado
            </span>
            {workspace && (
              <button
                type="button"
                onClick={() => {
                  const next = !treeOpen;
                  setTreeOpen(next);
                  if (next && workspace) void loadTree(".");
                }}
                className="text-xs font-medium text-accent hover:underline"
              >
                {treeOpen ? "Ocultar" : "Arquivos"}
              </button>
            )}
          </div>

          <button
            type="button"
            disabled={pickingWs}
            onClick={() => void handlePickWorkspace()}
            className="mb-2 inline-flex w-full items-center justify-center gap-1.5 rounded-md border border-accent/35 bg-accent-soft px-2.5 py-1.5 text-xs font-semibold text-accent-ink transition-colors hover:border-accent disabled:opacity-50"
          >
            <FolderOpen className="h-3.5 w-3.5" />
            {pickingWs ? "Abrindo seletor..." : workspace ? "Trocar pasta..." : "Abrir pasta..."}
          </button>

          <div className="flex gap-1.5">
            <input
              type="text"
              value={wsInput}
              onChange={(e) => setWsInput(e.target.value)}
              placeholder="/caminho/do/projeto"
              className="min-w-0 flex-1 rounded-md border border-line bg-raised px-2 py-1.5 font-mono text-[11px] text-ink placeholder-ink-muted focus:border-accent focus:outline-none"
            />
            <button
              type="button"
              onClick={() => void handleApplyWorkspace()}
              className="rounded-md border border-line-strong bg-raised px-2.5 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-sunken"
            >
              Definir
            </button>
          </div>
          {wsError && <p className="mt-1.5 text-[11px] text-danger">{wsError}</p>}

          {treeOpen && tree && (
            <div className="mt-2 max-h-44 overflow-y-auto rounded-md border border-line bg-raised p-1.5 text-[11px]">
              <div className="mb-1 flex items-center justify-between border-b border-line px-1 pb-1 text-ink-muted">
                <span className="truncate font-mono">{treePath}</span>
                {treePath !== "." && (
                  <button
                    type="button"
                    onClick={() => void loadTree(".")}
                    className="font-medium text-accent hover:underline"
                  >
                    raiz
                  </button>
                )}
              </div>
              {tree.entries.map((entry) => (
                <button
                  key={entry.path}
                  type="button"
                  onClick={() => {
                    if (entry.is_dir) void loadTree(entry.path);
                  }}
                  className="flex w-full items-center gap-1.5 rounded px-1.5 py-1 text-left text-ink-secondary hover:bg-sunken hover:text-ink"
                >
                  {entry.is_dir ? (
                    <Folder className="h-3 w-3 shrink-0 text-warn" />
                  ) : (
                    <FileCode2 className="h-3 w-3 shrink-0 text-ink-muted" />
                  )}
                  <span className="truncate font-mono">{entry.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </aside>

      {/* Palco principal da conversa */}
      <section className="flex min-w-0 flex-1 flex-col bg-canvas">
        {/* Sub-barra de contexto */}
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-panel/80 px-4 py-2.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => setRailOpen(true)}
              aria-label="Abrir lista de conversas"
              className="inline-flex items-center gap-1.5 rounded-md border border-line bg-raised px-2 py-1 text-xs font-medium text-ink-secondary hover:text-ink md:hidden"
            >
              <PanelLeft className="h-3.5 w-3.5" />
              Conversas
            </button>

            <span className="inline-flex items-center gap-1.5 text-xs font-medium text-ink-secondary">
              <Brain className="h-3.5 w-3.5 text-accent" />
              Cérebro
            </span>

            <div className="inline-flex rounded-md border border-line bg-sunken p-0.5 text-xs">
              {(
                [
                  { id: "auto", label: "Auto" },
                  { id: "local", label: "Local" },
                  { id: "colab", label: "Colab" },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => void handleModeChange(opt.id)}
                  className={`rounded px-2.5 py-1 transition-colors ${
                    brainMode === opt.id
                      ? "bg-raised font-semibold text-ink shadow-xs"
                      : "font-medium text-ink-secondary hover:text-ink"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            {liveBrain && (
              <span
                title={liveBrain.reason}
                className="inline-flex items-center gap-1.5 rounded-md border border-ok-border bg-ok-bg px-2.5 py-1 text-xs text-ok"
              >
                <Cpu className="h-3.5 w-3.5" />
                <span className="font-semibold">
                  {liveBrain.target === "colab_chat" ? "Colab" : "Local"}
                </span>
                <span className="font-mono text-[11px]">{liveBrain.model_id}</span>
              </span>
            )}
          </div>

          <div className="flex min-w-0 flex-wrap items-center gap-2">
            {workspace ? (
              <>
                <span className="max-w-xs truncate font-mono text-[11px] text-ink-secondary sm:max-w-sm">
                  Workspace: {workspace}
                </span>
                <button
                  type="button"
                  disabled={pickingWs}
                  onClick={() => void handlePickWorkspace()}
                  className="rounded-md border border-line bg-raised px-2 py-1 text-[11px] font-medium text-ink transition-colors hover:border-line-strong hover:bg-sunken disabled:opacity-50"
                >
                  Trocar
                </button>
                <button
                  type="button"
                  aria-label="Fechar workspace"
                  title="Fechar workspace"
                  onClick={() => void handleClearWorkspace()}
                  className="rounded-md border border-line bg-raised p-1 text-ink-muted transition-colors hover:border-line-strong hover:text-ink"
                >
                  <X className="h-3 w-3" />
                </button>
              </>
            ) : (
              <button
                type="button"
                disabled={pickingWs}
                onClick={() => void handlePickWorkspace()}
                className="inline-flex items-center gap-1.5 rounded-md border border-accent/40 bg-accent-soft px-2.5 py-1 text-xs font-semibold text-accent-ink transition-colors hover:border-accent disabled:opacity-50"
              >
                <FolderOpen className="h-3.5 w-3.5" />
                Abrir workspace
              </button>
            )}
          </div>
        </header>

        {/* Timeline de mensagens */}
        <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
          <div className="mx-auto max-w-[760px] space-y-6">
            {messages.length === 0 && !streaming && (
              <div className="pt-8 pb-4">
                <div className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-lg border border-line bg-raised text-accent">
                  <Bot className="h-5 w-5" />
                </div>
                <h2 className="text-xl font-semibold tracking-tight text-ink">
                  Agente híbrido pronto
                </h2>
                <p className="mt-2 max-w-[60ch] text-sm leading-relaxed text-ink-secondary">
                  Use <strong className="font-semibold text-ink">Auto</strong> para rotear para a GPU
                  do Colab quando pronta ou para o{" "}
                  <strong className="font-semibold text-ink">llama.cpp local</strong> em sessões
                  offline e de mídia. Escritas no workspace e comandos pedem aprovação explícita.
                </p>

                {!workspace && (
                  <div className="mt-4 flex flex-wrap items-center gap-2.5">
                    <button
                      type="button"
                      disabled={pickingWs}
                      onClick={() => void handlePickWorkspace()}
                      className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
                    >
                      <FolderOpen className="h-3.5 w-3.5" />
                      Abrir pasta do projeto
                    </button>
                    <span className="text-xs text-ink-muted">
                      Opcional: você pode conversar sem workspace ou abrir uma pasta quando precisar.
                    </span>
                  </div>
                )}

                <div className="mt-6 grid grid-cols-1 gap-2 sm:grid-cols-3">
                  {STARTER_PROMPTS.map((suggestion) => (
                    <button
                      key={suggestion}
                      type="button"
                      onClick={() => setPrompt(suggestion)}
                      className="rounded-lg border border-line bg-raised p-3 text-left text-xs leading-relaxed text-ink-secondary transition-colors hover:border-accent hover:text-ink"
                    >
                      {suggestion}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((msg) =>
              msg.role === "user" ? (
                <div key={msg.id} className="flex justify-end">
                  <div className="max-w-[82%] rounded-lg border border-accent/25 bg-accent-soft px-4 py-3 text-ink">
                    <MarkdownView content={msg.content} />
                  </div>
                </div>
              ) : (
                <article key={msg.id} className="space-y-2.5">
                  <div className="flex items-center gap-2 text-xs text-ink-muted">
                    <Bot className="h-3.5 w-3.5 text-accent" />
                    <span className="font-medium text-ink-secondary">
                      {msg.brain_target === "colab_chat"
                        ? "Colab"
                        : msg.brain_target === "local_llama"
                          ? "Local"
                          : "Agente"}
                    </span>
                    {msg.brain_model && (
                      <span className="font-mono text-[11px]">{msg.brain_model}</span>
                    )}
                  </div>

                  {msg.thinking && <ThinkingBox text={msg.thinking} />}

                  {msg.tool_calls.length > 0 && (
                    <div className="space-y-1.5">
                      {msg.tool_calls.map((tc, i) => (
                        <div
                          key={tc.id ?? i}
                          className="flex items-center gap-2 rounded-md border border-line bg-panel px-3 py-1.5 font-mono text-xs text-ink-secondary"
                        >
                          <Wrench className="h-3.5 w-3.5 shrink-0 text-accent" />
                          <span className="font-semibold text-ink">{tc.name}</span>
                          <span className="truncate text-ink-muted">
                            {JSON.stringify(tc.args)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}

                  <MarkdownView content={msg.content} />
                </article>
              ),
            )}

            {/* Artefatos da conversa */}
            {artifacts.length > 0 && (
              <div className="border-t border-line pt-4">
                <div className="mb-2.5 text-xs font-semibold text-ink-secondary">
                  Mídia gerada nesta conversa
                </div>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                  {artifacts.map((art) =>
                    art.kind === "audio" ? (
                      <div
                        key={art.id}
                        className="rounded-lg border border-line bg-raised p-2.5"
                      >
                        <div className="mb-1.5 flex items-center justify-between gap-2">
                          <div className="truncate text-xs font-medium text-ink">
                            {art.prompt || "Áudio gerado"}
                          </div>
                          <button
                            type="button"
                            aria-label="Abrir no navegador de arquivos"
                            title="Abrir no navegador de arquivos"
                            onClick={() => void byomApi.revealArtifact(art.id)}
                            className="shrink-0 rounded p-1 text-ink-secondary hover:bg-sunken hover:text-ink"
                          >
                            <FolderOpen className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <audio controls src={art.url} className="w-full" />
                      </div>
                    ) : (
                      <div
                        key={art.id}
                        className="overflow-hidden rounded-lg border border-line bg-raised transition-colors hover:border-accent"
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setLightbox({ url: art.url, caption: art.prompt ?? undefined })
                          }
                          className="block w-full text-left"
                        >
                          <img
                            src={art.url}
                            alt={art.prompt ?? "Imagem gerada"}
                            className="h-40 w-full object-cover"
                          />
                        </button>
                        <div className="flex items-center justify-between gap-2 px-2.5 py-2">
                          <div className="min-w-0 truncate text-[11px] text-ink-secondary">
                            {art.prompt || "Imagem gerada"}
                          </div>
                          <button
                            type="button"
                            aria-label="Abrir no navegador de arquivos"
                            title="Abrir no navegador de arquivos"
                            onClick={() => void byomApi.revealArtifact(art.id)}
                            className="shrink-0 rounded p-1 text-ink-secondary hover:bg-sunken hover:text-ink"
                          >
                            <FolderOpen className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    ),
                  )}
                </div>
              </div>
            )}

            {/* Execução em tempo real */}
            {streaming && (
              <div className="space-y-2.5 border-l-2 border-l-accent pl-4">
                {liveThinking && <ThinkingBox text={liveThinking} />}
                {liveTools.map((tc, idx) => (
                  <div
                    key={idx}
                    className="flex items-center gap-2 rounded-md border border-line bg-panel px-3 py-1.5 font-mono text-xs text-ink-secondary"
                  >
                    <Wrench className="h-3.5 w-3.5 animate-spin text-accent" />
                    <span className="font-semibold text-ink">{tc.name}</span>
                    <span className="truncate text-ink-muted">{JSON.stringify(tc.args)}</span>
                  </div>
                ))}
                {liveResults.map((res, idx) => (
                  <div
                    key={idx}
                    className="max-h-28 overflow-auto rounded-md border border-ok-border bg-ok-bg px-3 py-1.5 font-mono text-[11px] text-ok"
                  >
                    [{res.tool}] {res.content}
                  </div>
                ))}
                {liveText ? (
                  <MarkdownView content={liveText} />
                ) : (
                  <p className="text-xs text-ink-muted">Processando turno do agente...</p>
                )}
              </div>
            )}

            {/* Cartões inline HITL */}
            {pendingApprovals.map((approval) => (
              <ApprovalCard
                key={approval.id}
                approval={approval}
                disabled={streaming}
                onResolve={handleResolveApproval}
              />
            ))}

            {turnError && (
              <div className="rounded-lg border border-danger-border bg-danger-bg px-4 py-2.5 text-xs text-danger">
                {turnError}
              </div>
            )}

            <div ref={bottomRef} />
          </div>
        </div>

        {/* Composer dock */}
        <footer className="border-t border-line bg-panel/90 px-4 py-3">
          <div className="mx-auto max-w-[760px]">
            {attachments.length > 0 && (
              <div className="mb-2 flex flex-wrap gap-1.5">
                {attachments.map((att, idx) => (
                  <span
                    key={idx}
                    className="inline-flex items-center gap-1.5 rounded-md border border-line bg-raised px-2.5 py-0.5 font-mono text-[11px] text-ink"
                  >
                    {att}
                    <button
                      type="button"
                      onClick={() => setAttachments((prev) => prev.filter((_, i) => i !== idx))}
                      aria-label={`Remover anexo ${att}`}
                      className="text-ink-muted hover:text-danger"
                    >
                      ×
                    </button>
                  </span>
                ))}
              </div>
            )}

            <div className="rounded-lg border border-line-strong bg-raised transition-colors focus-within:border-accent focus-within:ring-2 focus-within:ring-accent/20">
              {(attachBarOpen || attachmentInput.length > 0) && (
                <div className="flex items-center gap-2 border-b border-line px-3 py-1.5">
                  <ImagePlus className="h-3.5 w-3.5 shrink-0 text-ink-muted" />
                  <input
                    type="text"
                    value={attachmentInput}
                    onChange={(e) => setAttachmentInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && attachmentInput.trim()) {
                        e.preventDefault();
                        setAttachments((prev) => [...prev, attachmentInput.trim()]);
                        setAttachmentInput("");
                      }
                    }}
                    placeholder="Caminho da imagem de referência (Enter para anexar)..."
                    className="flex-1 bg-transparent font-mono text-[11px] text-ink placeholder-ink-muted focus:outline-none"
                  />
                </div>
              )}

              <textarea
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                onKeyDown={(e) => {
                  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                    e.preventDefault();
                    void handleSend();
                  }
                }}
                rows={2}
                placeholder="Converse com o agente, peça código, imagens ou áudio..."
                className="min-h-[56px] w-full resize-y bg-transparent px-3.5 pt-2.5 pb-1 text-sm text-ink placeholder-ink-muted focus:outline-none"
              />

              <div className="flex items-center justify-between gap-2 px-3 pb-2.5 pt-1">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setAttachBarOpen((v) => !v)}
                    className={`inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs transition-colors ${
                      attachBarOpen
                        ? "bg-accent-soft text-accent-ink"
                        : "text-ink-secondary hover:bg-sunken hover:text-ink"
                    }`}
                  >
                    <ImagePlus className="h-3.5 w-3.5" />
                    <span>Anexar caminho</span>
                  </button>
                  <span className="hidden text-[11px] text-ink-muted sm:inline">
                    Ctrl+Enter para enviar
                  </span>
                </div>

                {streaming ? (
                  <button
                    type="button"
                    onClick={() => void handleCancel()}
                    className="inline-flex items-center gap-1.5 rounded-md bg-danger px-3.5 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90"
                  >
                    <Square className="h-3 w-3 fill-current" />
                    Cancelar
                  </button>
                ) : (
                  <button
                    type="button"
                    disabled={!prompt.trim()}
                    onClick={() => void handleSend()}
                    className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-accent-hover disabled:opacity-40"
                  >
                    <Send className="h-3.5 w-3.5" />
                    Enviar
                  </button>
                )}
              </div>
            </div>
          </div>
        </footer>
      </section>

      <MediaLightbox
        url={lightbox?.url ?? null}
        caption={lightbox?.caption}
        onClose={() => setLightbox(null)}
      />
    </div>
  );
}

function ThinkingBox({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-l-2 border-l-line-strong pl-3">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1.5 py-0.5 text-left text-xs font-medium text-ink-secondary hover:text-ink"
      >
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        Raciocínio do modelo
      </button>
      {open && (
        <pre className="mt-1.5 max-h-56 overflow-auto rounded-md border border-line bg-code p-3 font-mono text-[11px] whitespace-pre-wrap text-ink-secondary">
          {text}
        </pre>
      )}
    </div>
  );
}
