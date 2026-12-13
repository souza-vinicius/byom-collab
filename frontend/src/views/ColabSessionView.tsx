import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Play,
  PowerOff,
  RefreshCw,
  RotateCcw,
  Star,
} from "lucide-react";
import { byomApi, streamSse } from "../api/client";
import type {
  CatalogModel,
  GpuInfo,
  SessionEventItem,
  SessionSnapshot,
  TaskInfo,
} from "../api/types";

interface ColabSessionViewProps {
  session: SessionSnapshot | null;
  onRefreshSession: (probeColab?: boolean) => Promise<void>;
  onOpenEnvironment?: () => void;
}

const UP_STEPS = [
  { key: "1/5", label: "Preflight" },
  { key: "2/5", label: "Preparar" },
  { key: "3/5", label: "Alocar GPU" },
  { key: "4/5", label: "Bootstrap" },
  { key: "5/5", label: "Túnel & Ready" },
];

export function ColabSessionView({
  session,
  onRefreshSession,
  onOpenEnvironment,
}: ColabSessionViewProps) {
  const [tasks, setTasks] = useState<TaskInfo[]>([]);
  const [gpus, setGpus] = useState<GpuInfo[]>([]);
  const [models, setModels] = useState<CatalogModel[]>([]);

  const [selectedTask, setSelectedTask] = useState<string>("texto");
  const [selectedGpu, setSelectedGpu] = useState<string>(session?.cfg.gpu || "L4");
  const [selectedFamily, setSelectedFamily] = useState<string>("Todas");
  const [selectedKey, setSelectedKey] = useState<string>("");

  const [upRunning, setUpRunning] = useState(false);
  const [upStep, setUpStep] = useState<string | null>(null);
  const [upLogs, setUpLogs] = useState<string[]>([]);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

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
    setUpLogs([]);
    setUpStep("1/5");
    setUpRunning(true);
    try {
      const job = await byomApi.startSessionUp(force);
      await streamSse(`/api/session/jobs/${job.job_id}/events`, {
        onEvent: (ev) => {
          const item = ev.data as unknown as SessionEventItem & {
            message?: string;
            step?: string;
            session?: string;
          };
          if (ev.event === "done") {
            setUpStep("5/5");
            setUpLogs((prev) => [...prev, `Sessão pronta: ${String(ev.data.session ?? "")}`]);
            setStatusMessage("Sessão do Colab pronta para uso.");
            return;
          }
          if (ev.event === "error") {
            setErrorMessage(String(ev.data.message ?? "Falha ao iniciar sessão."));
            return;
          }
          if (item.step) setUpStep(item.step);
          if (item.message) setUpLogs((prev) => [...prev.slice(-120), item.message]);
        },
      });
      await onRefreshSession(true);
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Falha ao iniciar sessão.");
    } finally {
      setUpRunning(false);
    }
  };

  const handleStopDown = async () => {
    setErrorMessage(null);
    setStatusMessage(null);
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

  return (
    <div className="space-y-6">
      {/* Telemetria e controle da sessão */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-100">Sessão Colab & Proxy</h2>
            <p className="text-xs text-slate-400">
              Perfil ativo:{" "}
              <span className="font-mono text-sky-300">
                {session?.cfg.profile || session?.cfg.served_model_name || "padrão"}
              </span>{" "}
              · Runtime: <span className="font-mono text-slate-200">{session?.cfg.runtime}</span> ·
              GPU declarada: <span className="font-mono text-slate-200">{session?.cfg.gpu}</span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void onRefreshSession(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Sondar Colab
            </button>
            <button
              type="button"
              disabled={upRunning}
              onClick={() => void handleStartUp(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              Iniciar sessão
            </button>
            <button
              type="button"
              disabled={upRunning}
              onClick={() => void handleStartUp(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-50"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Forçar reinício
            </button>
            <button
              type="button"
              onClick={() => void handleStopDown()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-600"
            >
              <PowerOff className="h-3.5 w-3.5" />
              Encerrar sessão
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <TelemetryCard
            label="Worker"
            value={String(worker?.state ?? "parado")}
            sub={session?.state ? `Sessão ${session.state.session}` : "Sem estado ativo"}
          />
          <TelemetryCard
            label="Túnel SSH"
            value={String(tunnel?.state ?? "inativo")}
            sub={session?.endpoints.base_url ?? ""}
          />
          <TelemetryCard
            label="Watchdog"
            value={String(watchdog?.state ?? "inativo")}
            sub={session?.colab_hardware ? `Hardware: ${session.colab_hardware}` : "GPU não sondada"}
          />
          <TelemetryCard
            label="Uso / Idle"
            value={
              typeof worker?.idle_s === "number" ? `${Math.round(worker.idle_s)}s ocioso` : "—"
            }
            sub={session?.usage ?? "Use Sondar Colab para consultar saldo"}
          />
        </div>

        {session && session.orphans.length > 0 && (
          <div className="mt-3 rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
            <div className="mb-1 flex items-center gap-1.5 font-semibold">
              <AlertTriangle className="h-4 w-4 text-amber-400" />
              [?] Sessões órfãs detectadas no Colab ({session.orphans.length})
            </div>
            <ul className="space-y-0.5 font-mono text-[11px]">
              {session.orphans.map((o, i) => (
                <li key={i}>
                  {o.name || o.endpoint} · {o.hardware} · {o.state}
                </li>
              ))}
            </ul>
          </div>
        )}

        {(upRunning || upLogs.length > 0) && (
          <div className="mt-4 rounded-lg border border-slate-800 bg-slate-950 p-3">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              {UP_STEPS.map((st, idx) => {
                const activeIdx = UP_STEPS.findIndex((s) => s.key === upStep);
                const passed = activeIdx >= idx;
                return (
                  <span
                    key={st.key}
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      passed
                        ? "bg-sky-600/30 text-sky-200 border border-sky-500/40"
                        : "bg-slate-900 text-slate-500 border border-slate-800"
                    }`}
                  >
                    {idx + 1}. {st.label}
                  </span>
                );
              })}
            </div>
            <pre className="max-h-40 overflow-auto font-mono text-[11px] text-slate-300">
              {upLogs.join("\n") || "Aguardando eventos..."}
            </pre>
          </div>
        )}

        {statusMessage && (
          <div className="mt-3 rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
            {statusMessage}
          </div>
        )}
        {errorMessage && (
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
            <span>{errorMessage}</span>
            {onOpenEnvironment &&
              /(ssh|chave|ambiente)/i.test(errorMessage) && (
                <button
                  type="button"
                  onClick={onOpenEnvironment}
                  className="shrink-0 rounded-lg border border-amber-400/50 bg-amber-500/20 px-2.5 py-1 text-xs font-semibold text-amber-100 hover:bg-amber-500/30"
                >
                  Corrigir em Ambiente &amp; Integrações
                </button>
              )}
          </div>
        )}
      </section>

      {/* Fluxo guiado Tarefa -> GPU -> Família -> Modelo -> Detalhes */}
      <section className="space-y-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <h3 className="text-sm font-semibold text-slate-100">
          Catálogo guiado: Tarefa → GPU → Família → Modelo → Detalhes
        </h3>

        {/* 1. Tarefas */}
        <div>
          <div className="mb-2 text-xs font-medium text-slate-400">1. Selecionar tarefa</div>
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
                  className={`rounded-xl border p-3 text-left transition ${
                    !task.disponivel
                      ? "cursor-not-allowed border-slate-800 bg-slate-950/50 opacity-50"
                      : selected
                        ? "border-sky-500 bg-sky-500/15"
                        : "border-slate-800 bg-slate-950/70 hover:border-slate-600"
                  }`}
                >
                  <div className="text-xs font-semibold text-slate-100">{task.titulo}</div>
                  <div className="mt-1 text-[11px] text-slate-400">
                    {task.disponivel ? task.descricao : task.motivo}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* 2. GPUs */}
        <div>
          <div className="mb-2 text-xs font-medium text-slate-400">2. Selecionar GPU</div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {gpus.map((gpu) => {
              const selected = gpu.id === selectedGpu;
              return (
                <button
                  key={gpu.id}
                  type="button"
                  onClick={() => setSelectedGpu(gpu.id)}
                  className={`rounded-xl border p-3 text-left transition ${
                    selected
                      ? "border-sky-500 bg-sky-500/15"
                      : "border-slate-800 bg-slate-950/70 hover:border-slate-600"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-100">{gpu.label}</span>
                    <span className="font-mono text-[11px] text-sky-300">
                      {gpu.vram_gib} GiB
                    </span>
                  </div>
                  <div className="mt-1 text-[11px] text-slate-400">
                    {gpu.compatible_count} variantes compatíveis
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* 3 & 4. Família e Modelos */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
          <div className="space-y-3 lg:col-span-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="text-xs font-medium text-slate-400">
                3. Família & 4. Modelos ({filteredModels.length})
              </div>
              <div className="flex flex-wrap gap-1.5">
                {families.map((fam) => (
                  <button
                    key={fam}
                    type="button"
                    onClick={() => setSelectedFamily(fam)}
                    className={`rounded-full px-2.5 py-0.5 text-[11px] font-medium ${
                      selectedFamily === fam
                        ? "bg-sky-600 text-white"
                        : "border border-slate-700 text-slate-300 hover:bg-slate-800"
                    }`}
                  >
                    {fam}
                  </button>
                ))}
              </div>
            </div>

            <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
              {filteredModels.map((m) => {
                const key = modelKey(m);
                const isSelected = selectedModel ? modelKey(selectedModel) === key : false;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => setSelectedKey(key)}
                    className={`flex w-full items-start justify-between gap-3 rounded-xl border p-3 text-left transition ${
                      isSelected
                        ? "border-sky-500 bg-sky-500/15"
                        : "border-slate-800 bg-slate-950/70 hover:border-slate-600"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {m.recommended && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-amber-300">
                            <Star className="h-3 w-3 fill-current" />
                            Recomendado
                          </span>
                        )}
                        {m.active && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-emerald-500/20 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-300">
                            <CheckCircle2 className="h-3 w-3" />
                            Ativo
                          </span>
                        )}
                        <span className="text-xs font-semibold text-slate-100">
                          {m.model_name}
                        </span>
                        <span className="font-mono text-[11px] text-slate-400">
                          [{m.variant_label}]
                        </span>
                      </div>
                      <div className="mt-1 text-[11px] text-slate-400">
                        {m.provider} · runtime <span className="font-mono">{m.runtime}</span> ·
                        contexto{" "}
                        {m.context_served > 1 ? `${m.context_served.toLocaleString("pt-BR")} tok` : "mídia"}
                      </div>
                    </div>
                    <div className="shrink-0 text-right font-mono text-[11px] text-sky-300">
                      {m.required_gib.toFixed(1)} GiB
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* 5. Detalhes */}
          <div className="rounded-xl border border-slate-800 bg-slate-950/80 p-4">
            <div className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-400">
              5. Detalhes da variante
            </div>
            {selectedModel ? (
              <div className="space-y-2.5 text-xs">
                <div className="text-sm font-semibold text-slate-100">
                  {selectedModel.model_name}
                </div>
                <dl className="space-y-1.5 text-[11px]">
                  <DetailRow label="Perfil" value={selectedModel.profile_id} mono />
                  <DetailRow label="Provedor" value={selectedModel.provider} />
                  {selectedModel.package_owner && (
                    <DetailRow label="Empacotador" value={selectedModel.package_owner} />
                  )}
                  <DetailRow label="Runtime" value={selectedModel.runtime} mono />
                  <DetailRow
                    label="VRAM estimada"
                    value={`${selectedModel.required_gib.toFixed(2)} / ${selectedModel.available_gib.toFixed(1)} GiB`}
                    mono
                  />
                  {selectedModel.context_served > 1 && (
                    <DetailRow
                      label="Contexto (doc × servido)"
                      value={`${selectedModel.context_doc.toLocaleString("pt-BR")} × ${selectedModel.context_served.toLocaleString("pt-BR")}`}
                      mono
                    />
                  )}
                  {selectedModel.context_reason && (
                    <DetailRow label="Motivo da janela" value={selectedModel.context_reason} />
                  )}
                  <DetailRow
                    label="Visão / edição"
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
                  <ul className="list-disc space-y-1 pl-4 text-[11px] text-slate-400">
                    {selectedModel.notes.map((n, idx) => (
                      <li key={idx}>{n}</li>
                    ))}
                  </ul>
                )}

                <button
                  type="button"
                  disabled={!selectedModel.profile_id}
                  onClick={() => void handleApplyProfile(selectedModel.profile_id)}
                  className="mt-3 w-full rounded-lg bg-sky-600 px-3 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {selectedModel.profile_id
                    ? `Aplicar perfil (${selectedModel.profile_id})`
                    : "Sem perfil .toml configurável"}
                </button>
              </div>
            ) : (
              <p className="text-xs text-slate-500">Nenhuma variante compatível para este filtro.</p>
            )}
          </div>
        </div>
      </section>
    </div>
  );
}

function TelemetryCard({ label, value, sub }: { label: string; value: string; sub: string }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-3">
      <div className="text-[11px] text-slate-400">{label}</div>
      <div className="mt-0.5 text-sm font-semibold text-slate-100">{value}</div>
      {sub && <div className="mt-0.5 truncate text-[11px] text-slate-500">{sub}</div>}
    </div>
  );
}

function DetailRow({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="flex justify-between gap-2 border-b border-slate-900 pb-1">
      <dt className="text-slate-400">{label}</dt>
      <dd className={`text-right text-slate-200 ${mono ? "font-mono" : ""}`}>{value}</dd>
    </div>
  );
}
