import { useState } from "react";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { Check, Copy } from "lucide-react";

interface Segment {
  kind: "text" | "code";
  lang?: string;
  content: string;
}

function splitMarkdownSegments(raw: string): Segment[] {
  const segments: Segment[] = [];
  const fenceRe = /```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = fenceRe.exec(raw)) !== null) {
    if (match.index > lastIndex) {
      segments.push({ kind: "text", content: raw.slice(lastIndex, match.index) });
    }
    segments.push({
      kind: "code",
      lang: match[1] || "texto",
      content: match[2].replace(/\n$/, ""),
    });
    lastIndex = fenceRe.lastIndex;
  }

  if (lastIndex < raw.length) {
    segments.push({ kind: "text", content: raw.slice(lastIndex) });
  }
  return segments;
}

function CodeBlock({ lang, content }: { lang: string; content: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(content);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  return (
    <div className="my-2 overflow-hidden rounded-lg border border-slate-700 bg-slate-950">
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-900/80 px-3 py-1.5 text-xs text-slate-400">
        <span className="font-mono uppercase tracking-wider">{lang}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 rounded px-2 py-0.5 text-slate-300 hover:bg-slate-800 hover:text-white"
        >
          {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
          <span>{copied ? "Copiado" : "Copiar"}</span>
        </button>
      </div>
      <pre className="overflow-x-auto p-3 text-xs leading-relaxed text-slate-100">
        <code>{content}</code>
      </pre>
    </div>
  );
}

export function MarkdownView({ content }: { content: string }) {
  if (!content.trim()) return null;
  const segments = splitMarkdownSegments(content);

  return (
    <div className="byom-markdown space-y-2 text-sm text-slate-100">
      {segments.map((seg, idx) => {
        if (seg.kind === "code") {
          return <CodeBlock key={idx} lang={seg.lang ?? "texto"} content={seg.content} />;
        }
        const rendered = marked.parse(seg.content, { async: false, breaks: true });
        const safeHtml = DOMPurify.sanitize(typeof rendered === "string" ? rendered : "");
        return <div key={idx} dangerouslySetInnerHTML={{ __html: safeHtml }} />;
      })}
    </div>
  );
}
