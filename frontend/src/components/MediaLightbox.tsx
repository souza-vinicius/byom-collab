import { Download, X } from "lucide-react";

interface MediaLightboxProps {
  url: string | null;
  caption?: string | null;
  onClose: () => void;
}

export function MediaLightbox({ url, caption, onClose }: MediaLightboxProps) {
  if (!url) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="relative max-h-[90vh] max-w-4xl overflow-hidden rounded-xl border border-slate-700 bg-slate-900 p-3 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-2 flex items-center justify-between gap-4">
          <span className="truncate text-xs text-slate-300">{caption || "Imagem gerada"}</span>
          <div className="flex items-center gap-2">
            <a
              href={url}
              download
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-200 hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" />
              Baixar
            </a>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-white"
              aria-label="Fechar prévia"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
        <img
          src={url}
          alt={caption || "Prévia da imagem"}
          className="max-h-[80vh] w-auto rounded-lg object-contain"
        />
      </div>
    </div>
  );
}
