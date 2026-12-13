import { useState } from "react";
import { CheckCircle2, Cpu, Download, MessageSquare, Play, Square } from "lucide-react";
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
  ready: { text: "Pronto", cls: "bg-emerald-500/20 text-emerald-300 border-emerald-500/40" },
  starting: { text: "Iniciando", cls: "bg-amber-500/20 text-amber-300 border-amber-500/40" },
  error: { text: "Erro", cls: "bg-rose-500/20 text-rose-300 border-rose-500/40" },
  stopped: { text: "Parado", cls: "bg-slate-800 text-slate-300 border-slate-700" },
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
    <div className="space-y-6">
      {/* Status do motor llama.cpp */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <Cpu className="h-6 w-6 text-sky-400" />
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-semibold text-slate-100">
                  Runtime Local (<code>llama.cpp</code>)
                </h2>
                <span className={`rounded-full border px-2.5 py-0.5 text-xs font-medium ${badge.cls}`}>
                  {badge.text}
                </span>
              </div>
              <p className="text-xs text-slate-400">
                Saída estruturada por JSON Schema / gramática para tool calling confiável em 2B–3B
                (Q4_K_M).
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStart()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {busy ? "Aguarde..." : "Iniciar servidor"}
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void handleStop()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-600 disabled:opacity-50"
            >
              <Square className="h-3.5 w-3.5" />
              Parar
            </button>
            <button
              type="button"
              onClick={onOpenLocalAgent}
              className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
            >
              <MessageSquare className="h-3.5 w-3.5" />
              Testar no Agente (Local)
            </button>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-5">
          <Stat label="Modelo selecionado" value={data?.selected_model_id ?? "—"} mono />
          <Stat label="Backend" value={data?.selected_backend ?? "—"} mono />
          <Stat label="Porta" value={status ? `127.0.0.1:${status.port}` : "—"} mono />
          <Stat label="PID / RAM" value={status?.pid ? `${status.pid} · ${status.rss_mib ?? "?"} MiB` : "Desligado"} mono />
          <Stat
            label="Binário llama-server"
            value={status?.binary_installed ? "Instalado" : "Será baixado"}
          />
        </div>

        {/* Seletor de backend */}
        {status && status.available_backends.length > 0 && (
          <div className="mt-4 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-slate-400">Backend de aceleração:</span>
            {status.available_backends.map((bk) => (
              <button
                key={bk}
                type="button"
                onClick={() => void handleSelect(undefined, bk)}
                className={`rounded-lg border px-2.5 py-1 font-mono ${
                  data?.selected_backend === bk
                    ? "border-sky-500 bg-sky-500/20 text-sky-200"
                    : "border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500"
                }`}
              >
                {bk}
                {bk === data?.recommended_backend ? " (recomendado)" : ""}
              </button>
            ))}
          </div>
        )}

        {downloading && (
          <div className="mt-4 rounded-lg border border-sky-500/30 bg-slate-950 p-3 text-xs">
            <div className="mb-1.5 flex items-center justify-between text-sky-200">
              <span>Baixando {progress?.target || "artefato"}...</span>
              <span className="font-mono">
                {progress ? formatBytes(progress.downloaded_bytes) : "0 MiB"}
                {progress?.total_bytes ? ` / ${formatBytes(progress.total_bytes)}` : ""}
                {pct !== null ? ` (${pct}%)` : ""}
              </span>
            </div>
            <div className="h-2 overflow-hidden rounded-full bg-slate-800">
              <div
                className="h-full bg-sky-500 transition-all"
                style={{ width: `${pct ?? 20}%` }}
              />
            </div>
          </div>
        )}

        {message && (
          <div className="mt-3 rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
            {message}
          </div>
        )}
        {(error || status?.error) && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
            {error || status?.error}
          </div>
        )}
      </section>

      {/* Cartões dos modelos GGUF Q4_K_M */}
      <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {(data?.models ?? []).map((m) => (
          <div
            key={m.id}
            className={`rounded-xl border p-4 ${
              m.selected
                ? "border-sky-500/60 bg-sky-950/15"
                : "border-slate-800 bg-slate-900/70"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-sm font-semibold text-slate-100">{m.name}</h3>
                <p className="text-xs text-slate-400">
                  {m.provider} · {m.params_b}B · {m.quantization}
                </p>
              </div>
              {m.downloaded ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  Em cache
                </span>
              ) : (
                <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-[11px] text-slate-400">
                  Não baixado
                </span>
              )}
            </div>

            <dl className="mt-3 space-y-1 text-xs">
              <div className="flex justify-between text-slate-400">
                <dt>Tamanho do GGUF</dt>
                <dd className="font-mono text-slate-200">{formatBytes(m.size_bytes)}</dd>
              </div>
              <div className="flex justify-between text-slate-400">
                <dt>RAM estimada</dt>
                <dd className="font-mono text-slate-200">{m.ram_estimate_gib.toFixed(1)} GiB</dd>
              </div>
              <div className="flex justify-between text-slate-400">
                <dt>Repositório HF</dt>
                <dd className="truncate font-mono text-slate-200">{m.hf_repo}</dd>
              </div>
            </dl>

            <div className="mt-4 flex gap-2">
              <button
                type="button"
                onClick={() => void handleSelect(m.id)}
                className={`flex-1 rounded-lg px-3 py-1.5 text-xs font-semibold ${
                  m.selected
                    ? "border border-sky-500/50 bg-sky-600/25 text-sky-100"
                    : "border border-slate-700 bg-slate-800 text-slate-200 hover:bg-slate-700"
                }`}
              >
                {m.selected ? "Selecionado" : "Selecionar padrão"}
              </button>
              <button
                type="button"
                disabled={downloading}
                onClick={() => void handleDownload(m.id)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
              >
                <Download className="h-3.5 w-3.5" />
                {m.downloaded ? "Verificar" : "Baixar"}
              </button>
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}

function Stat({ label, value, mono = false }: { label: string; value: string; mono?: boolean }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
      <div className="text-[11px] text-slate-400">{label}</div>
      <div className={`mt-0.5 truncate text-xs font-semibold text-slate-100 ${mono ? "font-mono" : ""}`}>
        {value}
      </div>
    </div>
  );
}
