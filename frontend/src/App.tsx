import { useCallback, useEffect, useState } from "react";
import {
  Bot,
  Cloud,
  Cpu,
  Image as ImageIcon,
  Moon,
  RefreshCw,
  Settings,
  Sun,
} from "lucide-react";
import { byomApi } from "./api/client";
import type { BrainMode, LocalLlmPayload, SessionSnapshot } from "./api/types";
import { useColabSessionUp } from "./hooks/useColabSessionUp";
import { useTheme } from "./theme";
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
  const { theme, toggleTheme } = useTheme();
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

  const colabUp = useColabSessionUp(session, refreshGlobal);

  const worker = (session?.daemon?.worker ?? null) as Record<string, unknown> | null;
  const colabReady = Boolean(session?.daemon && worker?.state === "ready");
  const localReady = localLlm?.status.state === "ready";
  const localStateLabels: Record<string, string> = {
    ready: "pronto",
    starting: "iniciando",
    error: "erro",
    stopped: "parado",
  };
  const localState = localStateLabels[localLlm?.status.state ?? "stopped"] ?? "parado";

  return (
    <div className="flex h-screen flex-col bg-canvas text-ink">
      {/* Barra superior de instrumentos */}
      <header className="shrink-0 border-b border-line bg-panel">
        <div className="flex min-h-[52px] flex-wrap items-center justify-between gap-x-4 px-4">
          {/* Marca */}
          <div className="flex h-[52px] shrink-0 items-center gap-2.5">
            <div
              aria-hidden="true"
              className="flex h-7 w-7 items-center justify-center rounded-md bg-accent font-mono text-xs font-semibold text-white"
            >
              B
            </div>
            <span className="text-sm font-semibold tracking-tight text-ink">byom-collab</span>
          </div>

          {/* Navegação principal única (inline no desktop, linha própria no mobile) */}
          <nav
            aria-label="Navegação principal"
            className="no-scrollbar order-3 -mx-4 flex w-[calc(100%+2rem)] items-center gap-1 overflow-x-auto border-t border-line px-3 lg:order-none lg:mx-0 lg:w-auto lg:border-t-0 lg:px-0"
          >
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => setActiveTab(item.id)}
                  className={`relative inline-flex h-[44px] shrink-0 items-center gap-2 px-3 text-[13px] whitespace-nowrap transition-colors lg:h-[52px] ${
                    active
                      ? "font-semibold text-ink"
                      : "font-medium text-ink-secondary hover:text-ink"
                  }`}
                >
                  <Icon className={`h-3.5 w-3.5 shrink-0 ${active ? "text-accent" : "text-ink-muted"}`} />
                  <span>{item.label}</span>
                  {active && (
                    <span
                      aria-hidden="true"
                      className="absolute inset-x-2 bottom-0 h-[2px] bg-accent"
                    />
                  )}
                </button>
              );
            })}
          </nav>

          {/* Telemetria viva + alternador de tema + atualizar */}
          <div className="flex h-[52px] items-center gap-2 text-xs">
            <button
              type="button"
              onClick={() => setActiveTab("colab")}
              title="Abrir painel Sessão & Modelos"
              className={`inline-flex items-center gap-2 rounded-md border px-2.5 py-1.5 transition-colors ${
                colabReady
                  ? "border-ok-border bg-ok-bg text-ok"
                  : "border-line bg-raised text-ink-secondary hover:border-line-strong hover:text-ink"
              }`}
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 rounded-full ${colabReady ? "bg-ok" : "bg-ink-muted"}`}
              />
              <span className="font-medium">
                {colabReady
                  ? `Colab ${session?.cfg.served_model_name}`
                  : "Colab offline"}
              </span>
              {colabReady && session?.cfg.runtime && (
                <span className="hidden font-mono text-[11px] opacity-85 sm:inline">
                  {session.cfg.runtime}
                </span>
              )}
            </button>

            <button
              type="button"
              onClick={() => setActiveTab("local")}
              title="Abrir painel Modelo Local"
              className={`hidden items-center gap-2 rounded-md border px-2.5 py-1.5 transition-colors sm:inline-flex ${
                localReady
                  ? "border-line-strong bg-accent-soft text-accent-ink"
                  : "border-line bg-raised text-ink-secondary hover:border-line-strong hover:text-ink"
              }`}
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 rounded-full ${localReady ? "bg-accent" : "bg-ink-muted"}`}
              />
              <span className="font-medium">Local</span>
              <span className="font-mono text-[11px]">
                {localReady ? "pronto" : localState}
              </span>
            </button>

            <button
              type="button"
              onClick={toggleTheme}
              aria-label="Alternar tema"
              title={theme === "light" ? "Mudar para tema escuro" : "Mudar para tema claro"}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md border border-line bg-raised text-ink-secondary transition-colors hover:border-line-strong hover:text-ink"
            >
              {theme === "light" ? <Moon className="h-3.5 w-3.5" /> : <Sun className="h-3.5 w-3.5" />}
            </button>

            <button
              type="button"
              onClick={() => void refreshGlobal(false)}
              className="inline-flex h-8 items-center gap-1.5 rounded-md border border-line bg-raised px-2.5 text-xs font-medium text-ink-secondary transition-colors hover:border-line-strong hover:text-ink"
              aria-label="Atualizar estado"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
              <span className="hidden sm:inline">Atualizar</span>
            </button>
          </div>
        </div>
      </header>

      {/* Conteúdo principal */}
      {activeTab === "agent" ? (
        <main className="min-h-0 min-w-0 flex-1 overflow-hidden">
          <AgentView
            session={session}
            localLlm={localLlm}
            workspace={workspace}
            onWorkspaceChange={(p) => setWorkspace(p)}
            onRefreshGlobal={() => void refreshGlobal(false)}
            initialMode={agentModeOverride}
          />
        </main>
      ) : (
        <main className="min-h-0 min-w-0 flex-1 overflow-y-auto bg-canvas">
          <div className="mx-auto max-w-[1160px] px-4 py-6 sm:px-6">
            {activeTab === "colab" && (
              <ColabSessionView
                session={session}
                onRefreshSession={(probe = false) => refreshGlobal(probe)}
                onOpenEnvironment={() => setActiveTab("env")}
                upController={colabUp}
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
          </div>
        </main>
      )}
    </div>
  );
}

export default App;
