import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Play,
  PowerOff,
  RefreshCw,
  RotateCcw,
  Star,
} from "lucide-react";
import { byomApi } from "../api/client";
import { type ColabUpController, useColabSessionUp } from "../hooks/useColabSessionUp";
import type {
  CatalogModel,
  GpuInfo,
  SessionSnapshot,
  TaskInfo,
} from "../api/types";

interface ColabSessionViewProps {
  session: SessionSnapshot | null;
  onRefreshSession: (probeColab?: boolean) => Promise<void>;
  onOpenEnvironment?: () => void;
  upController?: ColabUpController;
}

const UP_STEPS = [
  { key: "1/5", label: "Preflight" },
  { key: "2/5", label: "Preparar" },
  { key: "3/5", label: "Alocar GPU" },
  { key: "4/5", label: "Bootstrap" },
  { key: "5/5", label: "Túnel e pronto" },
];

export function ColabSessionView({
  session,
  onRefreshSession,
  onOpenEnvironment,
  upController,
}: ColabSessionViewProps) {
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [gpus, setGpus] = useState<GpuInfo[]>([]);
  const [models, setModels] = useState<CatalogModel[]>([]);

  const [selectedTask, setSelectedTask] = useState<string>("texto");
  const [selectedGpu, setSelectedGpu] = useState<string>(session?.cfg.gpu || "L4");
  const [selectedFamily, setSelectedFamily] = useState<string>("Todas");
  const [selectedKey, setSelectedKey] = useState<string>("");

  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const logPreRef = useRef<HTMLPreElement | null>(null);

  const fallbackUp = useColabSessionUp(session, onRefreshSession, !upController);
  const up = upController ?? fallbackUp;

  useEffect(() => {
    if (logPreRef.current) {
      logPreRef.current.scrollTop = logPreRef.current.scrollHeight;
    }
  }, [up.logs.length]);

  useEffect(() => {
    void byomApi.getTasks().then((res) => setTasks(res.tasks));
  }, []);

  useEffect(() => {
    void byomApi.getGpus(selectedTask).then((res) => setGpus(res.gpus));
  }, [selectedTask]);

  const modelKey = (m: CatalogModel): string => `${m.model_id}::${m.variant_id}`;

  const loadModels = useCallback(async () => {
    if (!selectedGpu) return;
    const res = await byomApi.getModels(selectedGpu, selectedTask);
    setModels(res.models);
    setSelectedFamily("Todas");
    setSelectedKey((prev) => {
      if (prev && res.models.some((m) => `${m.model_id}::${m.variant_id}` === prev)) {
        return prev;
      }
      const activeMatch =
        session?.cfg.profile &&
        res.models.find((m) => m.profile_id && m.profile_id === session.cfg.profile);
      if (activeMatch) return `${activeMatch.model_id}::${activeMatch.variant_id}`;
      const recMatch =
        res.recommended_profile_id &&
        res.models.find((m) => m.profile_id && m.profile_id === res.recommended_profile_id);
      if (recMatch) return `${recMatch.model_id}::${recMatch.variant_id}`;
      const firstWithProfile = res.models.find((m) => Boolean(m.profile_id));
      const fallback = firstWithProfile ?? res.models[0];
      return fallback ? `${fallback.model_id}::${fallback.variant_id}` : "";
    });
  }, [selectedGpu, selectedTask, session?.cfg.profile]);

  useEffect(() => {
    void loadModels();
  }, [loadModels]);

  const families = useMemo(() => {
    const uniq = Array.from(new Set(models.map((m) => m.family))).sort();
    return ["Todas", ...uniq];
  }, [models]);

  const filteredModels = useMemo(() => {
    if (selectedFamily === "Todas") return models;
    return models.filter((m) => m.family === selectedFamily);
  }, [models, selectedFamily]);

  const selectedModel = useMemo(
    () =>
      filteredModels.find((m) => `${m.model_id}::${m.variant_id}` === selectedKey) ??
      filteredModels[0] ??
      null,
    [filteredModels, selectedKey],
  );

  const handleApplyProfile = async (profileId: string) => {
    setErrorMessage(null);
    setStatusMessage(null);
    up.clearFeedback();
    try {
      const res = await byomApi.configureSession(profileId);
      setStatusMessage(`Perfil aplicado: ${res.profile_name} (${res.profile_id}).`);
      await onRefreshSession(false);
      await loadModels();
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Erro ao aplicar perfil.");
    }
  };

  const handleStartUp = async (force: boolean) => {
    setErrorMessage(null);
    setStatusMessage(null);
    await up.start(force);
  };

  const handleStopDown = async () => {
    setErrorMessage(null);
    setStatusMessage(null);
    up.clearFeedback();
    try {
      const res = await byomApi.stopSessionDown();
      setStatusMessage(
        res.confirmed
          ? "Sessão encerrada e desalocação confirmada pelo Colab."
          : "Encerramento executado sem confirmação completa; verifique o status no Colab.",
      );
      await onRefreshSession(true);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Falha ao encerrar sessão.");
    }
  };

  const worker = (session?.daemon?.worker ?? null) as Record<string, unknown> | null;
  const tunnel = (session?.daemon?.tunnel ?? null) as Record<string, unknown> | null;
  const watchdog = (session?.daemon?.watchdog ?? null) as Record<string, unknown> | null;
  const activeStepIdx = UP_STEPS.findIndex((s) => s.key === up.step);
  const activeStatus = statusMessage ?? up.statusMessage;
  const activeError = errorMessage ?? up.errorMessage;
  const vramRatio =
    selectedModel && selectedModel.available_gib > 0
      ? Math.min(100, Math.round((selectedModel.required_gib / selectedModel.available_gib) * 100))
      : 0;

  return (
    <div className="space-y-8">
      {/* Telemetria e controle da sessão */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-lg font-semibold tracking-tight text-ink">Sessão Colab</h1>
            <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-secondary">
              <span>
                Perfil:{" "}
                <code className="font-mono font-medium text-accent-ink">
                  {session?.cfg.profile || session?.cfg.served_model_name || "padrão"}
                </code>
              </span>
              <span>
                Runtime:{" "}
                <code className="font-mono font-medium text-ink">{session?.cfg.runtime}</code>
              </span>
              <span>
                GPU declarada:{" "}
                <code className="font-mono font-medium text-ink">{session?.cfg.gpu}</code>
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void onRefreshSession(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-raised px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-sunken"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Sondar Colab
            </button>
            <button
              type="button"
              disabled={up.running}
              onClick={() => void handleStartUp(false)}
              className="inline-flex items-center gap-1.5 rounded-md bg-ok px-3.5 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              Iniciar sessão
            </button>
            <button
              type="button"
              disabled={up.running}
              onClick={() => void handleStartUp(true)}
              className="inline-flex items-center gap-1.5 rounded-md border border-warn-border bg-warn-bg px-3 py-1.5 text-xs font-medium text-warn transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Forçar reinício
            </button>
            <button
              type="button"
              onClick={() => void handleStopDown()}
              className="inline-flex items-center gap-1.5 rounded-md bg-danger px-3.5 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90"
            >
              <PowerOff className="h-3.5 w-3.5" />
              Encerrar sessão
            </button>
          </div>
        </div>

        {/* Faixa horizontal de telemetria */}
        <div className="grid grid-cols-1 divide-y divide-line rounded-lg border border-line bg-raised sm:grid-cols-2 sm:divide-x sm:divide-y-0 lg:grid-cols-4">
          <TelemetryCell
            label="Worker"
            value={String(worker?.state ?? "parado")}
            sub={session?.state ? `Sessão ${session.state.session}` : "Sem estado ativo"}
          />
          <TelemetryCell
            label="Túnel SSH"
            value={String(tunnel?.state ?? "inativo")}
            sub={session?.endpoints.base_url ?? ""}
            monoSub
          />
          <TelemetryCell
            label="Watchdog"
            value={String(watchdog?.state ?? "inativo")}
            sub={session?.colab_hardware ? `Hardware: ${session.colab_hardware}` : "GPU não sondada"}
          />
          <TelemetryCell
            label="Uso e ociosidade"
            value={
              typeof worker?.idle_s === "number" ? `${Math.round(worker.idle_s)}s ocioso` : "—"
            }
            sub={session?.usage ?? "Use Sondar Colab para consultar saldo"}
          />
        </div>

        {session && session.orphans.length > 0 && (
          <div className="rounded-lg border border-warn-border border-l-4 border-l-warn bg-warn-bg p-3 text-xs text-warn">
            <div className="mb-1 flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              [?] Sessões órfãs detectadas no Colab ({session.orphans.length})
            </div>
            <ul className="space-y-0.5 font-mono text-[11px] text-ink">
              {session.orphans.map((o, i) => (
                <li key={i}>
                  {o.name || o.endpoint} / {o.hardware} / {o.state}
                </li>
              ))}
            </ul>
          </div>
        )}

        {(up.running || up.logs.length > 0) && (
          <div className="overflow-hidden rounded-lg border border-line bg-code">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-code-header px-3.5 py-2.5">
              <div className="flex flex-wrap items-center gap-2">
                {UP_STEPS.map((st, idx) => {
                  const passed = activeStepIdx >= idx;
                  return (
                    <span
                      key={st.key}
                      className={`inline-flex items-center gap-1.5 rounded-md border px-2.5 py-0.5 text-[11px] font-medium ${
                        passed
                          ? "border-accent/40 bg-accent-soft text-accent-ink"
                          : "border-line bg-raised text-ink-muted"
                      }`}
                    >
                      <span className="font-mono">{idx + 1}.</span>
                      <span>{st.label}</span>
                    </span>
                  );
                })}
              </div>
            </div>
            <pre
              ref={logPreRef}
              className="max-h-44 overflow-auto p-3.5 font-mono text-[11px] leading-relaxed text-code-ink"
            >
              {up.logs.join("\n") || "Aguardando eventos..."}
            </pre>
          </div>
        )}

        {activeStatus && (
          <div className="rounded-lg border border-ok-border bg-ok-bg px-3.5 py-2 text-xs font-medium text-ok">
            {activeStatus}
          </div>
        )}
        {activeError && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-danger-border bg-danger-bg px-3.5 py-2.5 text-xs text-danger">
            <span>{activeError}</span>
            {onOpenEnvironment && /(ssh|chave|ambiente)/i.test(activeError) && (
              <button
                type="button"
                onClick={onOpenEnvironment}
                className="shrink-0 rounded-md border border-warn-border bg-warn-bg px-2.5 py-1 text-xs font-semibold text-warn hover:opacity-90"
              >
                Corrigir em Ambiente &amp; Integrações
              </button>
            )}
          </div>
        )}
      </section>

      {/* Catálogo guiado de modelos */}
      <section className="space-y-5 border-t border-line pt-6">
        <div>
          <h2 className="text-base font-semibold tracking-tight text-ink">Catálogo de modelos</h2>
          <p className="mt-0.5 text-xs text-ink-secondary">
            Escolha a tarefa, a GPU do Colab e a quantização compatível com o orçamento de memória.
          </p>
        </div>

        {/* 1. Tarefas */}
        <div>
          <div className="mb-2 text-xs font-semibold text-ink-secondary">1. Selecionar tarefa</div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-5">
            {tasks.map((task) => {
              const selected = task.id === selectedTask;
              return (
                <button
                  key={task.id}
                  type="button"
                  disabled={!task.disponivel}
                  onClick={() => setSelectedTask(task.id)}
                  title={!task.disponivel ? task.motivo : task.descricao}
                  className={`rounded-lg border p-3 text-left transition-colors ${
                    !task.disponivel
                      ? "cursor-not-allowed border-line bg-panel opacity-50"
                      : selected
                        ? "border-accent bg-accent-soft text-accent-ink"
                        : "border-line bg-raised hover:border-line-strong"
                  }`}
                >
                  <div className="text-xs font-semibold text-ink">{task.titulo}</div>
                  <div className="mt-1 text-[11px] leading-snug text-ink-secondary">
                    {task.disponivel ? task.descricao : task.motivo}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* 2. GPUs */}
        <div>
          <div className="mb-2 text-xs font-semibold text-ink-secondary">2. Selecionar GPU</div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {gpus.map((gpu) => {
              const selected = gpu.id === selectedGpu;
              return (
                <button
                  key={gpu.id}
                  type="button"
                  onClick={() => setSelectedGpu(gpu.id)}
                  className={`rounded-lg border p-3 text-left transition-colors ${
                    selected
                      ? "border-accent bg-accent-soft"
                      : "border-line bg-raised hover:border-line-strong"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ink">{gpu.label}</span>
                    <span className="font-mono text-[11px] font-medium tabular-nums text-accent">
                      {gpu.vram_gib} GiB
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-ink-secondary">
                    {gpu.compatible_count} variantes compatíveis
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* 3 & 4. Família + Lista contínua e 5. Detalhes */}
        <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
          <div className="space-y-3 lg:col-span-7 xl:col-span-8">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-semibold text-ink-secondary">
                3. Família e modelos ({filteredModels.length})
              </div>
              <div className="flex flex-wrap gap-1.5">
                {families.map((fam) => (
                  <button
                    key={fam}
                    type="button"
                    onClick={() => setSelectedFamily(fam)}
                    className={`rounded-md px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      selectedFamily === fam
                        ? "bg-accent text-white"
                        : "border border-line bg-raised text-ink-secondary hover:border-line-strong hover:text-ink"
                    }`}
                  >
                    {fam}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-[440px] divide-y divide-line overflow-y-auto rounded-lg border border-line bg-raised">
              {filteredModels.map((m) => {
                const key = modelKey(m);
                const isSelected = selectedModel ? modelKey(selectedModel) === key : false;
                return (
                  <div
                    key={key}
                    className={`border-l-2 transition-colors ${
                      isSelected
                        ? "border-l-accent bg-accent-soft/75"
                        : "border-l-transparent hover:bg-panel"
                    }`}
                  >
                    <button
                      type="button"
                      aria-pressed={isSelected}
                      onClick={() => setSelectedKey(key)}
                      className="flex w-full items-start justify-between gap-3 px-3.5 py-3 text-left"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {m.recommended && (
                            <span className="inline-flex items-center gap-1 rounded bg-warn-bg px-1.5 py-0.5 text-[10px] font-semibold text-warn">
                              <Star className="h-3 w-3 fill-current" />
                              Recomendado
                            </span>
                          )}
                          {m.active && (
                            <span className="inline-flex items-center gap-1 rounded bg-ok-bg px-1.5 py-0.5 text-[10px] font-semibold text-ok">
                              <CheckCircle2 className="h-3 w-3" />
                              Ativo
                            </span>
                          )}
                          <span className="text-xs font-semibold text-ink">{m.model_name}</span>
                          <span className="rounded bg-panel px-1.5 py-0.5 font-mono text-[11px] text-ink-secondary">
                            {m.variant_label}
                          </span>
                        </div>
                        <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-ink-secondary">
                          <span>{m.provider}</span>
                          <span className="font-mono text-ink-muted">{m.runtime}</span>
                          <span className="tabular-nums">
                            {m.context_served > 1
                              ? `${m.context_served.toLocaleString("pt-BR")} tokens`
                              : "mídia"}
                          </span>
                        </div>
                      </div>
                      <div className="shrink-0 text-right font-mono text-[11px] font-medium tabular-nums text-accent">
                        {m.required_gib.toFixed(1)} GiB
                      </div>
                    </button>

                    {isSelected && (
                      <div className="flex items-center justify-end px-3.5 pt-0.5 pb-3">
                        <button
                          type="button"
                          disabled={!m.profile_id}
                          onClick={() => void handleApplyProfile(m.profile_id)}
                          className="inline-flex w-full items-center justify-center rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
                        >
                          {m.profile_id
                            ? `Aplicar perfil (${m.profile_id})`
                            : "Sem perfil .toml configurável"}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
              {filteredModels.length === 0 && (
                <div className="p-6 text-center text-xs text-ink-muted">
                  Nenhuma variante compatível para este filtro.
                </div>
              )}
            </div>
          </div>

          {/* 5. Folha de detalhes da variante */}
          <div className="lg:col-span-5 xl:col-span-4">
            <div className="rounded-lg border border-line bg-raised p-4 lg:sticky lg:top-6">
              <div className="mb-3 text-xs font-semibold text-ink-secondary">
                Detalhes da variante
              </div>
              {selectedModel ? (
                <div className="space-y-3.5 text-xs">
                  <div>
                    <div className="text-sm font-semibold text-ink">{selectedModel.model_name}</div>
                    <div className="font-mono text-[11px] text-ink-secondary">
                      {selectedModel.variant_label}
                    </div>
                  </div>

                  {/* Medidor de orçamento de VRAM */}
                  <div className="rounded-md border border-line bg-panel p-2.5">
                    <div className="mb-1.5 flex items-center justify-between text-[11px]">
                      <span className="text-ink-secondary">Orçamento de VRAM</span>
                      <span className="font-mono font-medium tabular-nums text-ink">
                        {selectedModel.required_gib.toFixed(2)} /{" "}
                        {selectedModel.available_gib.toFixed(1)} GiB ({vramRatio}%)
                      </span>
                    </div>
                    <div className="h-1.5 overflow-hidden rounded-full bg-sunken">
                      <div
                        className={`h-full ${vramRatio > 88 ? "bg-warn" : "bg-accent"}`}
                        style={{ width: `${vramRatio}%` }}
                      />
                    </div>
                  </div>

                  <dl className="space-y-1.5 text-[11px]">
                    <DetailRow label="Perfil" value={selectedModel.profile_id} mono />
                    <DetailRow label="Provedor" value={selectedModel.provider} />
                    {selectedModel.package_owner && (
                      <DetailRow label="Empacotador" value={selectedModel.package_owner} />
                    )}
                    <DetailRow label="Runtime" value={selectedModel.runtime} mono />
                    {selectedModel.context_served > 1 && (
                      <DetailRow
                        label="Contexto (doc / servido)"
                        value={`${selectedModel.context_doc.toLocaleString("pt-BR")} / ${selectedModel.context_served.toLocaleString("pt-BR")}`}
                        mono
                      />
                    )}
                    {selectedModel.context_reason && (
                      <DetailRow label="Motivo da janela" value={selectedModel.context_reason} />
                    )}
                    <DetailRow
                      label="Visão e edição"
                      value={selectedModel.supports_vision ? "Suportada" : "Não"}
                    />
                    {selectedModel.reasoning_effort && (
                      <DetailRow
                        label="Reasoning effort"
                        value={selectedModel.reasoning_effort}
                        mono
                      />
                    )}
                  </dl>

                  {selectedModel.notes.length > 0 && (
                    <ul className="list-disc space-y-1 border-t border-line pt-2.5 pl-4 text-[11px] text-ink-secondary">
                      {selectedModel.notes.map((n, idx) => (
                        <li key={idx}>{n}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ) : (
                <p className="text-xs text-ink-muted">
                  Nenhuma variante compatível para este filtro.
                </p>
              )}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

function TelemetryCell({
  label,
  value,
  sub,
  monoSub = false,
}: {
  label: string;
  value: string;
  sub: string;
  monoSub?: boolean;
}) {
  return (
    <div className="px-4 py-3">
      <div className="text-[11px] font-medium text-ink-secondary">{label}</div>
      <div className="mt-0.5 text-sm font-semibold text-ink">{value}</div>
      {sub && (
        <div
          className={`mt-0.5 truncate text-[11px] text-ink-muted ${monoSub ? "font-mono" : ""}`}
        >
          {sub}
        </div>
      )}
    </div>
  );
}

function DetailRow({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: string;
  mono?: boolean;
}) {
  return (
    <div className="flex justify-between gap-3 border-b border-line pb-1.5 last:border-b-0">
      <dt className="text-ink-secondary">{label}</dt>
      <dd className={`text-right text-ink ${mono ? "font-mono" : ""}`}>{value}</dd>
    </div>
  );
}
