import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Check,
  Copy,
  KeyRound,
  Plug,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Wrench,
} from "lucide-react";
import { ApiError, byomApi } from "../api/client";
import type {
  ByomConfig,
  ConfigPayload,
  EnvironmentInfo,
  HarnessInfo,
  SessionSnapshot,
  UninstallPreview,
} from "../api/types";

interface EnvironmentViewProps {
  session: SessionSnapshot | null;
  onRefreshSession: () => Promise<void>;
}

export function EnvironmentView({ session, onRefreshSession }: EnvironmentViewProps) {
  const [envInfo, setEnvInfo] = useState<EnvironmentInfo | null>(null);
  const [harness, setHarness] = useState<HarnessInfo | null>(null);
  const [cfgPayload, setCfgPayload] = useState<ConfigPayload | null>(null);
  const [draftCfg, setDraftCfg] = useState<Partial<ByomConfig>>({});
  const [manualSnippet, setManualSnippet] = useState<string | null>(null);
  const [uninstallPreview, setUninstallPreview] = useState<UninstallPreview | null>(null);

  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [errorAction, setErrorAction] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  const loadAll = useCallback(async (probeColab = false) => {
    const [env, harn, cfg] = await Promise.all([
      byomApi.getEnvironment(probeColab),
      byomApi.getHarness(),
      byomApi.getConfig(),
    ]);
    setEnvInfo(env);
    setHarness(harn);
    setCfgPayload(cfg);
    setDraftCfg(cfg.config);
  }, []);

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  const handleCopy = async (key: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey(null), 1500);
    } catch {
      setCopiedKey(null);
    }
  };

  const handleInit = async (replaceInvalidSshKey = false) => {
    setError(null);
    setErrorAction(null);
    setNotice(null);
    try {
      const res = await byomApi.initEnvironment(replaceInvalidSshKey);
      const backupInfo = res.ssh_key_backup_path
        ? ` Backup da chave anterior em ${res.ssh_key_backup_path}.`
        : "";
      setNotice(
        `Ambiente preparado (Colab CLI ${res.colab_version}, chave em ${res.ssh_key_path}).${backupInfo}`,
      );
      await loadAll(true);
      await onRefreshSession();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao inicializar ambiente.");
      setErrorAction(err instanceof ApiError && err.action ? err.action : null);
    }
  };

  const handleSyncHarness = async (target: "opencode" | "dsh") => {
    setError(null);
    setNotice(null);
    setManualSnippet(null);
    try {
      const res = await byomApi.syncHarness(target);
      setNotice(
        `${target} configurado em ${res.path} (modelo padrão: ${res.model}).`,
      );
      await loadAll(false);
      await onRefreshSession();
    } catch (err) {
      if (err instanceof ApiError && err.manualSnippet) {
        setManualSnippet(err.manualSnippet);
      }
      setError(err instanceof Error ? err.message : `Erro ao configurar ${target}.`);
    }
  };

  const handleSaveConfig = async () => {
    setError(null);
    setNotice(null);
    try {
      await byomApi.patchConfig({
        proxy_port: Number(draftCfg.proxy_port),
        tunnel_port: Number(draftCfg.tunnel_port),
        idle_timeout_min: Number(draftCfg.idle_timeout_min),
        max_job_min: Number(draftCfg.max_job_min),
        watchdog_timeout_s: Number(draftCfg.watchdog_timeout_s),
        gpu_high_mem: Boolean(draftCfg.gpu_high_mem),
        ssh_key: draftCfg.ssh_key,
      });
      setNotice("config.toml atualizado.");
      await loadAll(false);
      await onRefreshSession();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao salvar config.toml.");
    }
  };

  const handleUninstallPreview = async () => {
    setError(null);
    setNotice(null);
    try {
      const prev = await byomApi.uninstallPreview();
      setUninstallPreview(prev);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Não foi possível inspecionar BYOM_HOME.");
    }
  };

  const handleUninstallExecute = async () => {
    setError(null);
    setNotice(null);
    try {
      const res = await byomApi.uninstall();
      setUninstallPreview(null);
      setNotice(`Diretório removido com segurança: ${res.removed}`);
      await loadAll(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao remover BYOM_HOME.");
    }
  };

  return (
    <div className="space-y-6">
      {notice && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-950/30 px-3 py-2 text-xs text-emerald-200">
          {notice}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
          <div>{error}</div>
          {errorAction && <div className="mt-1 text-amber-200">{errorAction}</div>}
        </div>
      )}

      {/* Diagnóstico e init */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-sky-400" />
            <h2 className="text-base font-semibold text-slate-100">Ambiente local (`init`)</h2>
          </div>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void loadAll(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs text-slate-200 hover:bg-slate-700"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Verificar CLI Colab
            </button>
            <button
              type="button"
              onClick={() => void handleInit(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
            >
              <Wrench className="h-3.5 w-3.5" />
              Preparar ambiente
            </button>
          </div>
        </div>

        {envInfo && (
          <>
            <div className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4 text-xs">
              <InfoBox
                label="Cliente ssh"
                ok={envInfo.ssh_available}
                value={envInfo.ssh_available ? "Encontrado" : "Ausente"}
              />
              <InfoBox
                label="Colab CLI"
                ok={envInfo.colab_cli_available}
                value={
                  envInfo.colab_version || (envInfo.colab_cli_available ? "Instalada" : "Ausente")
                }
              />
              <InfoBox
                label="Chave SSH"
                ok={envInfo.ssh_key_valid}
                statusText={
                  envInfo.ssh_key_valid ? "OK" : envInfo.ssh_key_exists ? "Inválida" : "Ausente"
                }
                value={envInfo.ssh_key_path}
                mono
              />
              <InfoBox
                label="BYOM_HOME (.byom-managed)"
                ok={envInfo.managed_marker}
                value={envInfo.byom_home}
                mono
              />
            </div>

            {envInfo.ssh_key_exists && !envInfo.ssh_key_valid && (
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/40 bg-amber-950/30 p-3 text-xs text-amber-200">
                <div className="min-w-0 flex-1 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold">
                    <AlertTriangle className="h-4 w-4 shrink-0 text-amber-400" />
                    <span>Chave SSH inválida ou corrompida</span>
                  </div>
                  {envInfo.ssh_key_error && (
                    <p className="break-words font-mono text-[11px] text-amber-100/90">
                      {envInfo.ssh_key_error}
                    </p>
                  )}
                </div>
                <button
                  type="button"
                  onClick={() => void handleInit(true)}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-amber-500"
                >
                  <KeyRound className="h-3.5 w-3.5" />
                  Fazer backup e regenerar chave SSH
                </button>
              </div>
            )}
          </>
        )}
      </section>

      {/* Harnesses OpenCode e dsh */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Plug className="h-5 w-5 text-sky-400" />
            <h3 className="text-sm font-semibold text-slate-100">
              Integrações (OpenCode &amp; <code>dsh</code>)
            </h3>
          </div>
          {harness?.harness_recorded && (
            <span className="rounded-full bg-emerald-500/15 px-2.5 py-0.5 text-[11px] text-emerald-300">
              Padrão anterior salvo para restauração no down
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
            <div className="font-semibold text-slate-100">OpenCode</div>
            <div className="mt-1 truncate font-mono text-[11px] text-slate-400">
              {harness?.opencode.path ?? "~/.config/opencode/opencode.json"}
            </div>
            <div className="mt-3 flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleSyncHarness("opencode")}
                className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
              >
                Configurar OpenCode
              </button>
              {harness?.opencode.is_jsonc && (
                <span className="text-[11px] text-amber-300">
                  Arquivo .jsonc detectado (use o bloco manual)
                </span>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3 text-xs">
            <div className="font-semibold text-slate-100">dsh (DeepSeek Harness)</div>
            <div className="mt-1 truncate font-mono text-[11px] text-slate-400">
              {harness?.dsh.path ?? "~/.dsh/profiles/desktop/cordis.patch.yml"}
            </div>
            <div className="mt-3 flex items-center gap-2">
              <button
                type="button"
                onClick={() => void handleSyncHarness("dsh")}
                className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
              >
                Configurar dsh
              </button>
              <span className="text-[11px] text-slate-400">
                {harness?.dsh.installed ? "Detectado" : "Criar patch ao configurar"}
              </span>
            </div>
          </div>
        </div>

        {(manualSnippet || harness?.opencode.is_jsonc) && (
          <div className="mt-3 rounded-lg border border-amber-500/40 bg-slate-950 p-3">
            <div className="mb-1.5 flex items-center justify-between text-xs text-amber-200">
              <span>Bloco JSON manual para OpenCode (.jsonc)</span>
              <button
                type="button"
                onClick={() =>
                  void handleCopy(
                    "opencode-manual",
                    manualSnippet || harness?.opencode.manual_snippet || "",
                  )
                }
                className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-200 hover:bg-slate-800"
              >
                {copiedKey === "opencode-manual" ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                Copiar JSON
              </button>
            </div>
            <pre className="max-h-48 overflow-auto font-mono text-[11px] text-slate-300">
              {manualSnippet || harness?.opencode.manual_snippet}
            </pre>
          </div>
        )}
      </section>

      {/* Endpoints /v1 & curl */}
      {session && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <h3 className="mb-3 text-sm font-semibold text-slate-100">
            Endpoints OpenAI-compatíveis &amp; exemplos <code>curl</code>
          </h3>
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
            {(
              [
                { key: "chat", title: "Chat Completions", cmd: session.curl_snippets.chat },
                { key: "image", title: "Images Generations", cmd: session.curl_snippets.image },
                { key: "audio", title: "Audio Speech (TTS)", cmd: session.curl_snippets.audio },
              ] as const
            ).map((item) => (
              <div key={item.key} className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="mb-1.5 flex items-center justify-between text-xs text-slate-300">
                  <span className="font-medium">{item.title}</span>
                  <button
                    type="button"
                    onClick={() => void handleCopy(item.key, item.cmd)}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-0.5 text-[11px] hover:bg-slate-800"
                  >
                    {copiedKey === item.key ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                    Copiar
                  </button>
                </div>
                <pre className="overflow-x-auto font-mono text-[11px] text-slate-400">{item.cmd}</pre>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Editor config.toml */}
      {cfgPayload && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-100">Configuração (`config.toml`)</h3>
              <p className="font-mono text-[11px] text-slate-400">{cfgPayload.config_path}</p>
            </div>
            <button
              type="button"
              onClick={() => void handleSaveConfig()}
              className="rounded-lg bg-sky-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
            >
              Salvar ajustes
            </button>
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:grid-cols-6 text-xs">
            <NumField
              label="Proxy port"
              value={draftCfg.proxy_port ?? 4000}
              onChange={(v) => setDraftCfg((p) => ({ ...p, proxy_port: v }))}
            />
            <NumField
              label="Tunnel port"
              value={draftCfg.tunnel_port ?? 4001}
              onChange={(v) => setDraftCfg((p) => ({ ...p, tunnel_port: v }))}
            />
            <NumField
              label="Idle timeout (min)"
              value={draftCfg.idle_timeout_min ?? 20}
              onChange={(v) => setDraftCfg((p) => ({ ...p, idle_timeout_min: v }))}
            />
            <NumField
              label="Max job (min)"
              value={draftCfg.max_job_min ?? 40}
              onChange={(v) => setDraftCfg((p) => ({ ...p, max_job_min: v }))}
            />
            <NumField
              label="Watchdog (s)"
              value={draftCfg.watchdog_timeout_s ?? 60}
              onChange={(v) => setDraftCfg((p) => ({ ...p, watchdog_timeout_s: v }))}
            />
            <div className="flex items-end pb-1">
              <label className="inline-flex items-center gap-2 text-slate-300">
                <input
                  type="checkbox"
                  checked={Boolean(draftCfg.gpu_high_mem)}
                  onChange={(e) => setDraftCfg((p) => ({ ...p, gpu_high_mem: e.target.checked }))}
                  className="rounded border-slate-700 bg-slate-950"
                />
                GPU high-mem
              </label>
            </div>
            <div className="sm:col-span-3 lg:col-span-6">
              <label className="mb-1 block text-slate-400">Chave SSH (`ssh_key`)</label>
              <input
                type="text"
                value={draftCfg.ssh_key ?? "~/.ssh/byom_ed25519"}
                onChange={(e) => setDraftCfg((p) => ({ ...p, ssh_key: e.target.value }))}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
              />
            </div>
          </div>
        </section>
      )}

      {/* Uninstall seguro */}
      <section className="rounded-xl border border-rose-500/30 bg-rose-950/10 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-semibold text-rose-200">
              Remover dados locais do Byom (<code>BYOM_HOME</code>)
            </h3>
            <p className="text-xs text-slate-400">
              Valida o arquivo-marcador <code>.byom-managed</code> e nunca remove pastas fora do escopo do
              Byom.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void handleUninstallPreview()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-900/40"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Inspecionar remoção
          </button>
        </div>

        {uninstallPreview && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-slate-950 p-3 text-xs">
            <p className="font-semibold text-rose-200">
              Diretório alvo: <code className="font-mono">{uninstallPreview.home}</code>
            </p>
            <ul className="my-2 max-h-28 overflow-auto font-mono text-[11px] text-slate-400">
              {uninstallPreview.entries.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
            <div className="flex gap-2">
              <button
                type="button"
                onClick={() => void handleUninstallExecute()}
                className="rounded-lg bg-rose-600 px-3 py-1.5 font-semibold text-white hover:bg-rose-500"
              >
                Confirmar remoção permanente
              </button>
              <button
                type="button"
                onClick={() => setUninstallPreview(null)}
                className="rounded-lg border border-slate-700 px-3 py-1.5 text-slate-300 hover:bg-slate-800"
              >
                Cancelar
              </button>
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

function InfoBox({
  label,
  value,
  ok,
  statusText,
  mono = false,
}: {
  label: string;
  value: string;
  ok: boolean;
  statusText?: string;
  mono?: boolean;
}) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-950/70 p-2.5">
      <div className="flex items-center justify-between text-[11px] text-slate-400">
        <span>{label}</span>
        <span className={ok ? "text-emerald-400" : "text-amber-400"}>
          {statusText ?? (ok ? "OK" : "Pendente")}
        </span>
      </div>
      <div className={`mt-1 truncate text-slate-200 ${mono ? "font-mono text-[11px]" : ""}`}>
        {value}
      </div>
    </div>
  );
}

function NumField({
  label,
  value,
  onChange,
}: {
  label: string;
  value: number;
  onChange: (v: number) => void;
}) {
  return (
    <div>
      <label className="mb-1 block text-slate-400">{label}</label>
      <input
        type="number"
        value={value}
        onChange={(e) => onChange(Number(e.target.value))}
        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 font-mono text-slate-200"
      />
    </div>
  );
}
