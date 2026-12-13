import { useCallback, useEffect, useState } from "react";
import { Image as ImageIcon, Mic, Sparkles, Upload, Volume2 } from "lucide-react";
import { byomApi } from "../api/client";
import type { Artifact, SessionSnapshot, VoicesPayload } from "../api/types";
import { MediaLightbox } from "../components/MediaLightbox";

interface MediaStudioViewProps {
  session: SessionSnapshot | null;
}

export function MediaStudioView({ session }: MediaStudioViewProps) {
  const [tab, setTab] = useState<"image" | "audio">("image");
  const [prompt, setPrompt] = useState("");
  const [size, setSize] = useState("1024x1024");
  const [steps, setSteps] = useState<string>("25");
  const [guidance, setGuidance] = useState<string>("1.0");
  const [outputDir, setOutputDir] = useState("");
  const [files, setFiles] = useState<File[]>([]);

  const [ttsText, setTtsText] = useState("");
  const [voice, setVoice] = useState("vivian");
  const [language, setLanguage] = useState("Portuguese");
  const [voicesPayload, setVoicesPayload] = useState<VoicesPayload | null>(null);

  const [artifacts, setArtifacts] = useState<Artifact[]>([]);
  const [filterKind, setFilterKind] = useState<"all" | "image" | "audio">("all");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lightbox, setLightbox] = useState<{ url: string; caption?: string } | null>(null);

  useEffect(() => {
    const defs = session?.generation_defaults;
    if (defs) {
      if (defs.steps !== undefined) setSteps(String(defs.steps));
      if (defs.guidance !== undefined) setGuidance(String(defs.guidance));
    }
  }, [session?.generation_defaults]);

  const loadArtifacts = useCallback(async () => {
    const kindParam = filterKind === "all" ? undefined : filterKind;
    const res = await byomApi.listArtifacts(kindParam);
    setArtifacts(res.artifacts);
  }, [filterKind]);

  useEffect(() => {
    void loadArtifacts();
  }, [loadArtifacts]);

  useEffect(() => {
    void byomApi.getVoices().then((res) => {
      setVoicesPayload(res);
      if (res.voices.length > 0 && !res.voices.includes(voice)) {
        setVoice(res.voices[0]);
      }
    });
  }, [voice]);

  const handleGenerateImage = async () => {
    if (!prompt.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      if (files.length === 0) {
        await byomApi.generateImage({
          prompt: prompt.trim(),
          size,
          steps: Number(steps) || undefined,
          guidance: Number(guidance) || undefined,
          output_dir: outputDir.trim() || undefined,
        });
      } else {
        const form = new FormData();
        form.append("prompt", prompt.trim());
        form.append("size", size);
        if (steps) form.append("steps", steps);
        if (guidance) form.append("guidance", guidance);
        if (outputDir.trim()) form.append("output_dir", outputDir.trim());
        for (const file of files) {
          form.append("files", file);
        }
        await byomApi.editImage(form);
      }
      await loadArtifacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao processar imagem.");
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateAudio = async () => {
    if (!ttsText.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await byomApi.generateAudio({
        text: ttsText.trim(),
        voice,
        language,
        output_dir: outputDir.trim() || undefined,
      });
      await loadArtifacts();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Erro ao sintetizar áudio.");
    } finally {
      setBusy(false);
    }
  };

  const visionCapable = session?.vision_capability;

  return (
    <div className="space-y-6">
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-1 text-xs">
            <button
              type="button"
              onClick={() => setTab("image")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium ${
                tab === "image" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-white"
              }`}
            >
              <ImageIcon className="h-3.5 w-3.5" />
              Imagem & Edição
            </button>
            <button
              type="button"
              onClick={() => setTab("audio")}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium ${
                tab === "audio" ? "bg-sky-600 text-white" : "text-slate-400 hover:text-white"
              }`}
            >
              <Volume2 className="h-3.5 w-3.5" />
              Áudio (TTS)
            </button>
          </div>
          <span className="text-xs text-slate-400">
            Proxy alvo: <code className="font-mono text-slate-200">{session?.endpoints.base_url}</code>
          </span>
        </div>

        {tab === "image" ? (
          <div className="space-y-3">
            {visionCapable === false && (
              <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 px-3 py-2 text-xs text-amber-200">
                O perfil de imagem ativo não declara papel <code>vision</code>; use apenas geração do zero
                ou troque para Qwen-Image-2.1 em Sessão & Modelos para edição com referências.
              </div>
            )}

            <textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={3}
              placeholder="Descreva a imagem a gerar ou editar..."
              className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
            />

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Tamanho</label>
                <select
                  value={size}
                  onChange={(e) => setSize(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                >
                  <option value="1024x1024">1024x1024</option>
                  <option value="1152x864">1152x864</option>
                  <option value="864x1152">864x1152</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Passos</label>
                <input
                  type="number"
                  min={1}
                  value={steps}
                  onChange={(e) => setSteps(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Guidance</label>
                <input
                  type="number"
                  step="0.1"
                  value={guidance}
                  onChange={(e) => setGuidance(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Pasta de saída (opcional)</label>
                <input
                  type="text"
                  value={outputDir}
                  onChange={(e) => setOutputDir(e.target.value)}
                  placeholder="Padrão BYOM_HOME/images"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-slate-700 bg-slate-950/60 p-3">
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300 hover:text-white">
                <Upload className="h-4 w-4 text-sky-400" />
                <span>
                  {files.length > 0
                    ? `${files.length} imagem(ns) selecionada(s) para edição (/v1/images/edits)`
                    : "Anexar imagens de referência para edição (opcional)"}
                </span>
                <input
                  type="file"
                  multiple
                  accept=".png,.jpg,.jpeg,.webp,.bmp"
                  onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
                  className="hidden"
                />
              </label>

              <div className="flex items-center gap-2">
                {files.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setFiles([])}
                    className="rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:bg-slate-800"
                  >
                    Limpar anexos
                  </button>
                )}
                <button
                  type="button"
                  disabled={busy || !prompt.trim()}
                  onClick={() => void handleGenerateImage()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
                >
                  <Sparkles className="h-3.5 w-3.5" />
                  {busy ? "Processando..." : files.length > 0 ? "Editar imagem" : "Gerar imagem"}
                </button>
              </div>
            </div>
          </div>
        ) : (
          <div className="space-y-3">
            {voicesPayload && !voicesPayload.live && (
              <div className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-400">
                Lista padrão de vozes em uso (proxy TTS offline no momento).
              </div>
            )}
            <textarea
              value={ttsText}
              onChange={(e) => setTtsText(e.target.value)}
              rows={3}
              placeholder="Texto para síntese de fala..."
              className="w-full rounded-xl border border-slate-700 bg-slate-950 p-3 text-sm text-slate-100 placeholder-slate-500 focus:border-sky-500 focus:outline-none"
            />
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Voz</label>
                <select
                  value={voice}
                  onChange={(e) => setVoice(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                >
                  {(voicesPayload?.voices ?? ["vivian"]).map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Idioma</label>
                <select
                  value={language}
                  onChange={(e) => setLanguage(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200"
                >
                  {(voicesPayload?.languages ?? ["Portuguese", "English"]).map((lang) => (
                    <option key={lang} value={lang}>
                      {lang}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex items-end">
                <button
                  type="button"
                  disabled={busy || !ttsText.trim()}
                  onClick={() => void handleGenerateAudio()}
                  className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white hover:bg-sky-500 disabled:opacity-50"
                >
                  <Mic className="h-3.5 w-3.5" />
                  {busy ? "Sintetizando..." : "Sintetizar áudio"}
                </button>
              </div>
            </div>
          </div>
        )}

        {error && (
          <div className="mt-3 rounded-lg border border-rose-500/40 bg-rose-950/30 px-3 py-2 text-xs text-rose-200">
            {error}
          </div>
        )}
      </section>

      {/* Galeria unificada de artefatos */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-100">
            Galeria de artefatos ({artifacts.length})
          </h3>
          <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
            {(
              [
                { id: "all", label: "Todos" },
                { id: "image", label: "Imagens" },
                { id: "audio", label: "Áudios" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setFilterKind(opt.id)}
                className={`rounded-md px-2.5 py-1 ${
                  filterKind === opt.id ? "bg-sky-600 text-white" : "text-slate-400 hover:text-white"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        {artifacts.length === 0 ? (
          <p className="py-6 text-center text-xs text-slate-500">
            Nenhum artefato gerado ainda.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {artifacts.map((art) =>
              art.kind === "audio" ? (
                <div key={art.id} className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                  <div className="mb-1.5 truncate text-xs font-medium text-slate-200">
                    {art.prompt || "Áudio TTS"}
                  </div>
                  <audio controls src={art.url} className="w-full" />
                  <div className="mt-1.5 truncate font-mono text-[10px] text-slate-500">
                    {art.path}
                  </div>
                </div>
              ) : (
                <button
                  key={art.id}
                  type="button"
                  onClick={() => setLightbox({ url: art.url, caption: art.prompt ?? undefined })}
                  className="overflow-hidden rounded-xl border border-slate-800 bg-slate-950 text-left hover:border-sky-500/50"
                >
                  <img
                    src={art.url}
                    alt={art.prompt ?? "Imagem"}
                    className="h-44 w-full object-cover"
                  />
                  <div className="p-2.5">
                    <div className="truncate text-xs text-slate-200">{art.prompt || "Imagem"}</div>
                    <div className="mt-0.5 truncate font-mono text-[10px] text-slate-500">
                      {art.path}
                    </div>
                  </div>
                </button>
              ),
            )}
          </div>
        )}
      </section>

      <MediaLightbox
        url={lightbox?.url ?? null}
        caption={lightbox?.caption}
        onClose={() => setLightbox(null)}
      />
    </div>
  );
}
