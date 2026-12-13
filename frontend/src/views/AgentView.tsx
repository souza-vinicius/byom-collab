import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bot,
  Brain,
  ChevronDown,
  ChevronRight,
  Cpu,
  Folder,
  FolderOpen,
  FileCode2,
  ImagePlus,
  MessageSquarePlus,
  Pencil,
  Search,
  Send,
  Square,
  Trash2,
  Wrench,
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
  onWorkspaceChange: (path: string) => void;
  onRefreshGlobal: () => void;
  initialMode?: BrainMode | null;
}

interface LiveToolResult {
  tool: string;
  tool_call_id?: string | null;
  content: string;
}

export function AgentView({
  session,
  localLlm,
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

  const [wsInput, setWsInput] = useState(workspace ?? "");
  const [wsError, setWsError] = useState<string | null>(null);
  const [treeOpen, setTreeOpen] = useState(false);
  const [tree, setTree] = useState<WorkspaceTree | null>(null);
  const [treePath, setTreePath] = useState(".");

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState("");

  const [prompt, setPrompt] = useState("");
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

  useEffect(() => {
    if (workspace !== null) {
      setWsInput(workspace);
    }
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

  const loadDetail = useCallback(async (cid: string) => {
    const detail = await byomApi.getConversation(cid);
    setMessages(detail.messages);
    setPendingApprovals(detail.pending_approvals);
    setArtifacts(detail.artifacts);
    setBrainMode(detail.conversation.brain_mode);
    if (detail.conversation.workspace && !workspace) {
      setWsInput(detail.conversation.workspace);
    }
  }, [workspace]);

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

  const worker = (session?.daemon?.worker ?? null) as Record<string, unknown> | null;
  const colabReady = Boolean(session?.daemon && worker?.state === "ready");
  const localReady = localLlm?.status.state === "ready";

  return (
    <div className="flex h-full min-h-0 gap-4">
      {/* Sidebar de conversas + workspace */}
      <aside className="flex w-72 shrink-0 flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900/70 p-3">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-200">Conversas</h2>
          <button
            type="button"
            onClick={handleCreateConversation}
            className="inline-flex items-center gap-1 rounded-lg bg-sky-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-sky-500"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" />
            Nova
          </button>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-500" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              const q = e.target.value;
              setSearch(q);
              void loadConversations(q);
            }}
            placeholder="Buscar conversas..."
            className="w-full rounded-lg border border-slate-800 bg-slate-950 py-1.5 pl-8 pr-2 text-xs text-slate-200 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
          />
        </div>

        <div className="flex-1 space-y-1 overflow-y-auto pr-1">
          {conversations.length === 0 && (
            <p className="px-2 py-4 text-center text-xs text-slate-500">
              Nenhuma conversa ainda. Envie uma mensagem para iniciar.
            </p>
          )}
          {conversations.map((conv) => {
            const selected = conv.id === activeId;
            return (
              <div
                key={conv.id}
                className={`group flex items-center justify-between gap-1 rounded-lg px-2.5 py-2 text-xs transition ${
                  selected
                    ? "border border-sky-500/40 bg-sky-500/15 text-sky-100"
                    : "text-slate-300 hover:bg-slate-800/80"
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
                    className="w-full rounded border border-sky-500 bg-slate-950 px-1.5 py-0.5 text-xs text-white focus:outline-none"
                  />
                ) : (
                  <>
                    <button
                      type="button"
                      onClick={() => setActiveId(conv.id)}
                      className="flex-1 truncate text-left font-medium"
                    >
                      {conv.title}
                    </button>
                    <div className="hidden shrink-0 items-center gap-1 group-hover:flex">
                      <button
                        type="button"
                        aria-label="Renomear conversa"
                        onClick={() => {
                          setRenamingId(conv.id);
                          setRenameText(conv.title);
                        }}
                        className="rounded p-1 text-slate-400 hover:bg-slate-700 hover:text-white"
                      >
                        <Pencil className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        aria-label="Excluir conversa"
                        onClick={() => void handleDeleteConversation(conv.id)}
                        className="rounded p-1 text-slate-400 hover:bg-rose-900/60 hover:text-rose-300"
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

        {/* Workspace picker + árvore */}
        <div className="border-t border-slate-800 pt-3">
          <div className="mb-1.5 flex items-center justify-between text-xs font-semibold text-slate-300">
            <span className="inline-flex items-center gap-1.5">
              <FolderOpen className="h-3.5 w-3.5 text-sky-400" />
              Workspace confinado
            </span>
            <button
              type="button"
              onClick={() => {
                const next = !treeOpen;
                setTreeOpen(next);
                if (next && workspace) void loadTree(".");
              }}
              className="text-sky-400 hover:underline"
            >
              {treeOpen ? "Ocultar" : "Arquivos"}
            </button>
          </div>
          <div className="flex gap-1.5">
            <input
              type="text"
              value={wsInput}
              onChange={(e) => setWsInput(e.target.value)}
              placeholder="/caminho/do/projeto"
              className="min-w-0 flex-1 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1 font-mono text-[11px] text-slate-200 focus:border-sky-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={() => void handleApplyWorkspace()}
              className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Definir
            </button>
          </div>
          {wsError && <p className="mt-1 text-[11px] text-rose-400">{wsError}</p>}

          {treeOpen && tree && (
            <div className="mt-2 max-h-40 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-1.5 text-[11px]">
              <div className="mb-1 flex items-center justify-between px-1 text-slate-400">
                <span className="truncate font-mono">{treePath}</span>
                {treePath !== "." && (
                  <button
                    type="button"
                    onClick={() => void loadTree(".")}
                    className="text-sky-400 hover:underline"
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
                  className="flex w-full items-center gap-1.5 rounded px-1.5 py-0.5 text-left text-slate-300 hover:bg-slate-800"
                >
                  {entry.is_dir ? (
                    <Folder className="h-3 w-3 shrink-0 text-amber-400" />
                  ) : (
                    <FileCode2 className="h-3 w-3 shrink-0 text-slate-400" />
                  )}
                  <span className="truncate font-mono">{entry.name}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </aside>

      {/* Área principal da conversa */}
      <section className="flex min-w-0 flex-1 flex-col rounded-xl border border-slate-800 bg-slate-900/50">
        {/* Header da conversa e seletor de cérebro */}
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 px-4 py-3">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-800/90 px-2.5 py-1 text-xs font-medium text-slate-200">
              <Brain className="h-3.5 w-3.5 text-sky-400" />
              Cérebro:
            </span>
            <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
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
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    brainMode === opt.id
                      ? "bg-sky-600 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            {liveBrain && (
              <span
                title={liveBrain.reason}
                className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-1 text-xs text-emerald-300"
              >
                <Cpu className="h-3.5 w-3.5" />
                {liveBrain.target === "colab_chat" ? "Colab" : "Local"} · {liveBrain.model_id}
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 text-xs">
            <span
              className={`rounded-full px-2.5 py-0.5 font-medium ${
                colabReady
                  ? "bg-emerald-500/15 text-emerald-300"
                  : "bg-slate-800 text-slate-400"
              }`}
            >
              Colab: {colabReady ? `${session?.cfg.runtime} pronto` : "offline"}
            </span>
            <span
              className={`rounded-full px-2.5 py-0.5 font-medium ${
                localReady
                  ? "bg-sky-500/15 text-sky-300"
                  : "bg-slate-800 text-slate-400"
              }`}
            >
              Local: {localReady ? localLlm?.selected_model_id : localLlm?.status.state ?? "parado"}
            </span>
          </div>
        </header>

        {/* Timeline de mensagens */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4">
          {messages.length === 0 && !streaming && (
            <div className="mx-auto mt-12 max-w-lg rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-center">
              <Bot className="mx-auto mb-3 h-8 w-8 text-sky-400" />
              <h3 className="text-base font-semibold text-slate-100">
                Agente híbrido do Byom pronto
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                Use <strong>Auto</strong> para aproveitar modelos grandes no Colab quando disponíveis ou
                alternar para o <strong>llama.cpp local</strong> ao rodar sessões de imagem/áudio ou
                offline. Escritas e comandos exigem aprovação explícita.
              </p>
            </div>
          )}

          {messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
            >
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-3 ${
                  msg.role === "user"
                    ? "bg-sky-600/25 border border-sky-500/30 text-slate-100"
                    : "border border-slate-800 bg-slate-900/90 text-slate-100"
                }`}
              >
                {msg.brain_model && (
                  <div className="mb-1.5 text-[11px] font-medium text-slate-400">
                    {msg.brain_target === "colab_chat" ? "Colab" : "Local"} · {msg.brain_model}
                  </div>
                )}

                {msg.thinking && <ThinkingBox text={msg.thinking} />}

                {msg.tool_calls.length > 0 && (
                  <div className="mb-2 space-y-1">
                    {msg.tool_calls.map((tc, i) => (
                      <div
                        key={tc.id ?? i}
                        className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950/90 px-2.5 py-1.5 font-mono text-xs text-slate-300"
                      >
                        <Wrench className="h-3.5 w-3.5 shrink-0 text-sky-400" />
                        <span className="font-semibold text-sky-300">{tc.name}</span>
                        <span className="truncate text-slate-400">{JSON.stringify(tc.args)}</span>
                      </div>
                    ))}
                  </div>
                )}

                <MarkdownView content={msg.content} />
              </div>
            </div>
          ))}

          {/* Artefatos da conversa */}
          {artifacts.length > 0 && (
            <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3">
              <div className="mb-2 text-xs font-semibold text-slate-300">
                Mídia gerada nesta conversa
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {artifacts.map((art) =>
                  art.kind === "audio" ? (
                    <div
                      key={art.id}
                      className="rounded-lg border border-slate-800 bg-slate-950 p-2.5"
                    >
                      <div className="mb-1 truncate text-xs text-slate-300">
                        {art.prompt || "Áudio gerado"}
                      </div>
                      <audio controls src={art.url} className="w-full" />
                    </div>
                  ) : (
                    <button
                      key={art.id}
                      type="button"
                      onClick={() =>
                        setLightbox({ url: art.url, caption: art.prompt ?? undefined })
                      }
                      className="overflow-hidden rounded-lg border border-slate-800 bg-slate-950 text-left hover:border-sky-500/60"
                    >
                      <img
                        src={art.url}
                        alt={art.prompt ?? "Imagem gerada"}
                        className="h-40 w-full object-cover"
                      />
                      {art.prompt && (
                        <div className="truncate px-2 py-1.5 text-[11px] text-slate-300">
                          {art.prompt}
                        </div>
                      )}
                    </button>
                  ),
                )}
              </div>
            </div>
          )}

          {/* Execução em tempo real */}
          {streaming && (
            <div className="rounded-2xl border border-sky-500/30 bg-slate-900/90 p-4">
              {liveThinking && <ThinkingBox text={liveThinking} />}
              {liveTools.map((tc, idx) => (
                <div
                  key={idx}
                  className="mb-1.5 flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-300"
                >
                  <Wrench className="h-3.5 w-3.5 animate-spin text-sky-400" />
                  <span className="font-semibold text-sky-300">{tc.name}</span>
                  <span className="truncate text-slate-400">{JSON.stringify(tc.args)}</span>
                </div>
              ))}
              {liveResults.map((res, idx) => (
                <div
                  key={idx}
                  className="mb-1.5 max-h-28 overflow-auto rounded border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-[11px] text-emerald-300"
                >
                  [{res.tool}] {res.content}
                </div>
              ))}
              {liveText ? (
                <MarkdownView content={liveText} />
              ) : (
                <p className="text-xs text-slate-400">Processando turno do agente...</p>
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
            <div className="rounded-xl border border-rose-500/40 bg-rose-950/30 px-4 py-2.5 text-xs text-rose-200">
              {turnError}
            </div>
          )}

          <div ref={bottomRef} />
        </div>

        {/* Composer */}
        <footer className="border-t border-slate-800 p-3">
          {attachments.length > 0 && (
            <div className="mb-2 flex flex-wrap gap-1.5">
              {attachments.map((att, idx) => (
                <span
                  key={idx}
                  className="inline-flex items-center gap-1 rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 font-mono text-[11px] text-slate-200"
                >
                  {att}
                  <button
                    type="button"
                    onClick={() => setAttachments((prev) => prev.filter((_, i) => i !== idx))}
                    className="text-slate-400 hover:text-rose-300"
                  >
                    ×
                  </button>
                </span>
              ))}
            </div>
          )}

          <div className="mb-2 flex items-center gap-2">
            <ImagePlus className="h-3.5 w-3.5 text-slate-400" />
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
              placeholder="Anexar caminho de imagem (Enter para adicionar)..."
              className="flex-1 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1 font-mono text-[11px] text-slate-200 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
            />
          </div>

          <div className="flex items-end gap-2">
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
              placeholder="Converse com o agente, peça código, imagens ou áudio... (Ctrl+Enter para enviar)"
              className="min-h-[48px] flex-1 resize-y rounded-xl border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
            />

            {streaming ? (
              <button
                type="button"
                onClick={() => void handleCancel()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-rose-500"
              >
                <Square className="h-3.5 w-3.5 fill-current" />
                Cancelar
              </button>
            ) : (
              <button
                type="button"
                disabled={!prompt.trim()}
                onClick={() => void handleSend()}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-600 px-4 py-2.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-40"
              >
                <Send className="h-3.5 w-3.5" />
                Enviar
              </button>
            )}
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
    <div className="mb-2 rounded-lg border border-slate-800 bg-slate-950/70">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center gap-1.5 px-2.5 py-1.5 text-left text-xs font-medium text-slate-400 hover:text-slate-200"
      >
        {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
        Raciocínio do modelo
      </button>
      {open && (
        <pre className="max-h-52 overflow-auto border-t border-slate-800 px-3 py-2 font-mono text-[11px] whitespace-pre-wrap text-slate-400">
          {text}
        </pre>
      )}
    </div>
  );
}
