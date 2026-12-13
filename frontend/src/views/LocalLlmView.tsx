import { useState } from "react";
import { CheckCircle2, Cpu, Download, MessageSquare, Play, Square, Star } from "lucide-react";
import { byomApi, streamSse } from "../api/client";
import type { DownloadProgressEvent, LocalLlmPayload } from "../api/types";

interface LocalLlmViewProps {
  data: LocalLlmPayload | null;
  onRefresh: () => Promise<void>;
  onOpenLocalAgent: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GiB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MiB`;
  return `${Math.round(bytes / 1024)} KiB`;
}

const STATE_LABELS: Record<string, { text: string; cls: string }> = {
  ready: { text: "Pronto", cls: "bg-ok-bg text-ok border-ok-border" },
  starting: { text: "Iniciando", cls: "bg-warn-bg text-warn border-warn-border" },
  error: { text: "Erro", cls: "bg-danger-bg text-danger border-danger-border" },
  stopped: { text: "Parado", cls: "bg-panel text-ink-secondary border-line" },
};

export function LocalLlmView({ data, onRefresh, onOpenLocalAgent }: LocalLlmViewProps) {
  const [busy, setBusy] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const [progress, setProgress] = useState<DownloadProgressEvent | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const status = data?.status;
  const badge = STATE_LABELS[status?.state ?? "stopped"] ?? STATE_LABELS.stopped;

  const handleSelect = async (modelId?: string, backend?: string) => {
    setError(null);
    setMessage(null);
    try {
      await byomApi.selectLocalLlm(modelId, backend);
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao selecionar modelo/backend.");
    }
  };

  const handleDownload = async (modelId: string) => {
    if (downloading) return;
    setError(null);
    setMessage(null);
    setDownloading(true);
    setProgress(null);
    try {
      const job = await byomApi.downloadLocalLlm(modelId, data?.selected_backend);
      await streamSse(`/api/local-llm/jobs/${job.job_id}/events`, {
        onEvent: (ev) => {
          if (ev.event === "progress") {
            setProgress(ev.data as unknown as DownloadProgressEvent);
          } else if (ev.event === "done") {
            setMessage(`Download e verificação SHA-256 concluídos para ${modelId}.`);
          } else if (ev.event === "error") {
            setError(String(ev.data.message ?? "Erro durante o download."));
          }
        },
      });
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao baixar modelo local.");
    } finally {
      setDownloading(false);
    }
  };

  const handleStart = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await byomApi.startLocalLlm(data?.selected_model_id, data?.selected_backend);
      setMessage("llama-server local iniciado e pronto para tool calling.");
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Falha ao iniciar llama-server.");
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    setBusy(true);
    setError(null);
    setMessage(null);
    try {
      await byomApi.stopLocalLlm();
      setMessage("llama-server local parado.");
      await onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Falha ao parar llama-server.");
    } finally {
      setBusy(false);
    }
  };

  const pct =
    progress && progress.total_bytes
      ? Math.min(100, Math.round((progress.downloaded_bytes / progress.total_bytes) * 100))
      : null;

  return (
    <div className="space-y-8">
      {/* Status do motor llama.cpp */}
      <section className="space-y-4">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-raised text-accent">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h1 className="text-lg font-semibold tracking-tight text-ink">
                  Runtime Local (<code className="font-mono text-base">llama.cpp</code>)
                </h1>
                <span
                  className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${badge.cls}`}
                >
                  {badge.text}
                </span>
              </div>
              <p className="mt-0.5 text-xs text-ink-secondary">
                Inferência direta (sem raciocínio) e tool calling local em modelos 2B–3B (Q4_K_M).
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStart()}
              className="inline-flex items-center gap-1.5 rounded-md bg-ok px-3.5 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {busy ? "Aguarde..." : "Iniciar servidor"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStop()}
              className="inline-flex items-center gap-1.5 rounded-md bg-danger px-3.5 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
            >
              <Square className="h-3.5 w-3.5" />
              Parar
            </button>
            <button
              type="button"
              onClick={onOpenLocalAgent}
              className="inline-flex items-center gap-1.5 rounded-md border border-accent/35 bg-accent-soft px-3 py-1.5 text-xs font-semibold text-accent-ink transition-colors hover:border-accent"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              Testar no Agente (Local)
            </button>
          </div>
        </div>

        {/* Faixa de telemetria */}
        <div className="grid grid-cols-2 divide-y divide-line rounded-lg border border-line bg-raised sm:grid-cols-5 sm:divide-x sm:divide-y-0">
          <Stat label="Modelo selecionado" value={data?.selected_model_id ?? "—"} mono />
          <Stat label="Backend" value={data?.selected_backend ?? "—"} mono />
          <Stat label="Porta" value={status ? `127.0.0.1:${status.port}` : "—"} mono />
          <Stat
            label="PID e RAM"
            value={
              status?.pid ? `PID ${status.pid} (${status.rss_mib ?? "?"} MiB)` : "Desligado"
            }
            mono
          />
          <Stat
            label="Binário llama-server"
            value={status?.binary_installed ? "Instalado" : "Será baixado"}
          />
        </div>

        {/* Seletor de backend */}
        {status && status.available_backends.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-medium text-ink-secondary">Backend de aceleração:</span>
            {status.available_backends.map((bk) => (
              <button
                key={bk}
                type="button"
                onClick={() => void handleSelect(undefined, bk)}
                className={`rounded-md border px-2.5 py-1 font-mono transition-colors ${
                  data?.selected_backend === bk
                    ? "border-accent bg-accent-soft font-semibold text-accent-ink"
                    : "border-line bg-raised text-ink-secondary hover:border-line-strong hover:text-ink"
                }`}
              >
                {bk}
                {bk === data?.recommended_backend ? " (recomendado)" : ""}
              </button>
            ))}
          </div>
        )}

        {downloading && (
          <div className="rounded-lg border border-accent/35 bg-raised p-3.5 text-xs">
            <div className="mb-2 flex items-center justify-between text-ink">
              <span>Baixando {progress?.target || "artefato"}...</span>
              <span className="font-mono tabular-nums text-accent-ink">
                {progress ? formatBytes(progress.downloaded_bytes) : "0 MiB"}
                {progress?.total_bytes ? ` / ${formatBytes(progress.total_bytes)}` : ""}
                {pct !== null ? ` (${pct}%)` : ""}
              </span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-sunken">
              <div
                className="h-full bg-accent transition-all"
                style={{ width: `${pct ?? 20}%` }}
              />
            </div>
          </div>
        )}

        {message && (
          <div className="rounded-md border border-ok-border bg-ok-bg px-3.5 py-2 text-xs font-medium text-ok">
            {message}
          </div>
        )}
        {(error || status?.error) && (
          <div className="rounded-md border border-danger-border bg-danger-bg px-3.5 py-2 text-xs text-danger">
            {error || status?.error}
          </div>
        )}
      </section>

      {/* Fichas dos modelos GGUF Q4_K_M */}
      <section className="space-y-3 border-t border-line pt-6">
        <h2 className="text-base font-semibold tracking-tight text-ink">Modelos locais GGUF</h2>
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {(data?.models ?? []).map((m) => (
            <div
              key={m.id}
              className={`rounded-lg border p-4 transition-colors ${
                m.selected
                  ? "border-accent bg-raised ring-1 ring-accent/25"
                  : "border-line bg-raised"
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-ink">{m.name}</h3>
                    {m.recommended && (
                      <span className="inline-flex items-center gap-1 rounded bg-warn-bg px-1.5 py-0.5 text-[10px] font-semibold text-warn">
                        <Star className="h-3 w-3 fill-current" />
                        Recomendado
                      </span>
                    )}
                  </div>
                  <p className="mt-0.5 text-xs text-ink-secondary">
                    {m.provider} / {m.params_b}B /{" "}
                    <span className="font-mono">{m.quantization}</span>
                  </p>
                </div>
                {m.downloaded ? (
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-md border border-ok-border bg-ok-bg px-2 py-0.5 text-[11px] font-medium text-ok">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Em cache
                  </span>
                ) : (
                  <span className="shrink-0 rounded-md border border-line bg-panel px-2 py-0.5 text-[11px] text-ink-muted">
                    Não baixado
                  </span>
                )}
              </div>

              {m.recommendation_note && (
                <p
                  className={`mt-2.5 rounded-md border px-2.5 py-1.5 text-[11px] leading-relaxed ${
                    m.recommended
                      ? "border-ok-border/70 bg-ok-bg/60 text-ok"
                      : "border-line bg-panel text-ink-secondary"
                  }`}
                >
                  {m.recommendation_note}
                </p>
              )}

              <dl className="mt-3.5 space-y-1.5 border-t border-line pt-3 text-xs">
                <div className="flex justify-between text-ink-secondary">
                  <dt>Tamanho do GGUF</dt>
                  <dd className="font-mono tabular-nums text-ink">{formatBytes(m.size_bytes)}</dd>
                </div>
                <div className="flex justify-between text-ink-secondary">
                  <dt>RAM estimada</dt>
                  <dd className="font-mono tabular-nums text-ink">
                    {m.ram_estimate_gib.toFixed(1)} GiB
                  </dd>
                </div>
                <div className="flex justify-between gap-3 text-ink-secondary">
                  <dt className="shrink-0">Repositório HF</dt>
                  <dd className="truncate font-mono text-ink">{m.hf_repo}</dd>
                </div>
              </dl>

              <div className="mt-4 flex gap-2">
                <button
                  type="button"
                  onClick={() => void handleSelect(m.id)}
                  className={`flex-1 rounded-md px-3 py-1.5 text-xs font-semibold transition-colors ${
                    m.selected
                      ? "border border-accent/40 bg-accent-soft text-accent-ink"
                      : "border border-line-strong bg-panel text-ink hover:bg-sunken"
                  }`}
                >
                  {m.selected ? "Selecionado" : "Selecionar padrão"}
                </button>
                <button
                  type="button"
                  disabled={downloading}
                  onClick={() => void handleDownload(m.id)}
                  className="inline-flex items-center gap-1.5 rounded-md bg-accent px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-accent-hover disabled:opacity-50"
                >
                  <Download className="h-3.5 w-3.5" />
                  {m.downloaded ? "Verificar" : "Baixar"}
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function Stat({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="px-3.5 py-3">
      <div className="text-[11px] font-medium text-ink-secondary">{label}</div>
      <div
        className={`mt-0.5 truncate text-xs font-semibold text-ink ${
          mono ? "font-mono tabular-nums" : ""
        }`}
      >
        {value}
      </div>
    </div>
  );
}
