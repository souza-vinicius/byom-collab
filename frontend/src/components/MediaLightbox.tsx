import { useEffect } from "react";
import { Download, X } from "lucide-react";

interface MediaLightboxProps {
  url: string | null;
  caption?: string | null;
  onClose: () => void;
}

export function MediaLightbox({ url, caption, onClose }: MediaLightboxProps) {
  useEffect(() => {
    if (!url) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [url, onClose]);

  if (!url) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={caption || "Prévia de mídia"}
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
      onClick={onClose}
    >
      <div
        className="relative max-h-[90vh] max-w-4xl overflow-hidden rounded-lg border border-line bg-raised p-3 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="mb-2.5 flex items-center justify-between gap-4 border-b border-line pb-2">
          <span className="truncate text-xs font-medium text-ink-secondary">
            {caption || "Imagem gerada"}
          </span>
          <div className="flex items-center gap-2">
            <a
              href={url}
              download
              className="inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-panel px-2.5 py-1 text-xs font-medium text-ink hover:bg-sunken"
            >
              <Download className="h-3.5 w-3.5" />
              Baixar
            </a>
            <button
              type="button"
              onClick={onClose}
              className="rounded-md p-1 text-ink-secondary hover:bg-sunken hover:text-ink"
              aria-label="Fechar prévia"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>
        <img
          src={url}
          alt={caption || "Prévia da imagem"}
          className="max-h-[78vh] w-auto rounded-md object-contain"
        />
      </div>
    </div>
  );
}
