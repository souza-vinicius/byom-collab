import { useCallback, useEffect, useState } from "react";
import {
  Bot,
  Cloud,
  Cpu,
  Image as ImageIcon,
  RefreshCw,
  Settings,
} from "lucide-react";
import { byomApi } from "./api/client";
import type { BrainMode, LocalLlmPayload, SessionSnapshot } from "./api/types";
import { AgentView } from "./views/AgentView";
import { ColabSessionView } from "./views/ColabSessionView";
import { EnvironmentView } from "./views/EnvironmentView";
import { LocalLlmView } from "./views/LocalLlmView";
import { MediaStudioView } from "./views/MediaStudioView";

type TabId = "agent" | "colab" | "media" | "local" | "env";

const NAV_ITEMS: Array<{ id: TabId; label: string; icon: typeof Bot }> = [
  { id: "agent", label: "Agente", icon: Bot },
  { id: "colab", label: "Sessão & Modelos", icon: Cloud },
  { id: "media", label: "Estúdio de Mídia", icon: ImageIcon },
  { id: "local", label: "Modelo Local", icon: Cpu },
  { id: "env", label: "Ambiente & Integrações", icon: Settings },
];

export function App() {
  const [activeTab, setActiveTab] = useState<TabId>("agent");
  const [session, setSession] = useState<SessionSnapshot | null>(null);
  const [localLlm, setLocalLlm] = useState<LocalLlmPayload | null>(null);
  const [workspace, setWorkspace] = useState<string | null>(null);
  const [agentModeOverride, setAgentModeOverride] = useState<BrainMode | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const refreshGlobal = useCallback(async (probeColab = false) => {
    setRefreshing(true);
    try {
      const [sess, local, ws] = await Promise.all([
        byomApi.getSession(probeColab, false),
        byomApi.getLocalLlm(),
        byomApi.getWorkspace(),
      ]);
      setSession(sess);
      setLocalLlm(local);
      setWorkspace(ws.path);
    } finally {
      setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    void refreshGlobal(false);
  }, [refreshGlobal]);

  const worker = (session?.daemon?.worker ?? null) as Record<string, unknown> | null;
  const colabReady = Boolean(session?.daemon && worker?.state === "ready");
  const localReady = localLlm?.status.state === "ready";

  return (
    <div className="flex h-screen flex-col bg-slate-950 text-slate-100">
      {/* Barra superior */}
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-800 bg-slate-900/90 px-4 py-2.5">
        <div className="flex items-center gap-3">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sky-600 font-mono text-sm font-bold text-white">
            B
          </div>
          <div>
            <h1 className="text-sm font-bold tracking-tight text-white">byom-collab</h1>
            <p className="font-mono text-[11px] text-slate-400">
              {workspace ? `Workspace: ${workspace}` : "Sem workspace selecionado"}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium ${
              colabReady
                ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                : "border-slate-700 bg-slate-800/80 text-slate-300"
            }`}
          >
            <Cloud className="h-3.5 w-3.5" />
            {colabReady
              ? `Colab: ${session?.cfg.served_model_name} (${session?.cfg.runtime})`
              : `Colab offline (${session?.cfg.profile || session?.cfg.runtime || "—"})`}
          </span>

          <span
            className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 font-medium ${
              localReady
                ? "border-sky-500/40 bg-sky-500/15 text-sky-200"
                : "border-slate-700 bg-slate-800/80 text-slate-300"
            }`}
          >
            <Cpu className="h-3.5 w-3.5" />
            Local: {localLlm?.selected_model_id ?? "qwen3.5-2b-q4km"} (
            {localReady ? "pronto" : localLlm?.status.state ?? "parado"})
          </span>

          <button
            type="button"
            onClick={() => void refreshGlobal(false)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1 text-slate-200 hover:bg-slate-700"
            aria-label="Atualizar estado"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
            Atualizar
          </button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1">
        {/* Navegação lateral */}
        <nav
          aria-label="Navegação principal"
          className="flex w-56 shrink-0 flex-col gap-1 border-r border-slate-800 bg-slate-900/60 p-3"
        >
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setActiveTab(item.id)}
                className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium transition ${
                  active
                    ? "bg-sky-600 text-white shadow-sm"
                    : "text-slate-300 hover:bg-slate-800/80 hover:text-white"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        {/* Conteúdo da tela ativa */}
        <main className="min-w-0 flex-1 overflow-y-auto p-4">
          {activeTab === "agent" && (
            <AgentView
              session={session}
              localLlm={localLlm}
              workspace={workspace}
              onWorkspaceChange={(p) => setWorkspace(p)}
              onRefreshGlobal={() => void refreshGlobal(false)}
              initialMode={agentModeOverride}
            />
          )}

          {activeTab === "colab" && (
            <ColabSessionView
              session={session}
              onRefreshSession={(probe = false) => refreshGlobal(probe)}
              onOpenEnvironment={() => setActiveTab("env")}
            />
          )}

          {activeTab === "media" && <MediaStudioView session={session} />}

          {activeTab === "local" && (
            <LocalLlmView
              data={localLlm}
              onRefresh={() => refreshGlobal(false)}
              onOpenLocalAgent={() => {
                setAgentModeOverride("local");
                setActiveTab("agent");
              }}
            />
          )}

          {activeTab === "env" && (
            <EnvironmentView
              session={session}
              onRefreshSession={() => refreshGlobal(false)}
            />
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
