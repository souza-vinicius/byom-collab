import { useState } from "react";
import { AlertTriangle, Check, Edit3, ShieldAlert, X } from "lucide-react";
import type { PendingApproval } from "../api/types";

interface ApprovalCardProps {
  approval: PendingApproval;
  disabled?: boolean;
  onResolve: (
    approvalId: string,
    payload: {
      decision: "approve" | "reject" | "edit";
      edited_args?: Record<string, unknown>;
      reason?: string;
    },
  ) => Promise<void> | void;
}

function DiffLines({ diff }: { diff: string }) {
  const lines = diff.split("\n");
  return (
    <pre className="max-h-72 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-xs leading-relaxed">
      {lines.map((line, idx) => {
        let cls = "text-slate-300";
        if (line.startsWith("+") && !line.startsWith("+++")) {
          cls = "bg-emerald-950/60 text-emerald-300";
        } else if (line.startsWith("-") && !line.startsWith("---")) {
          cls = "bg-rose-950/60 text-rose-300";
        } else if (line.startsWith("@@")) {
          cls = "text-sky-400";
        }
        return (
          <div key={idx} className={`whitespace-pre-wrap px-1 ${cls}`}>
            {line || " "}
          </div>
        );
      })}
    </pre>
  );
}

export function ApprovalCard({ approval, disabled = false, onResolve }: ApprovalCardProps) {
  const [editing, setEditing] = useState(false);
  const [argsText, setArgsText] = useState(() =>
    JSON.stringify(approval.arguments, null, 2),
  );
  const [rejectReason, setRejectReason] = useState("");
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const isExec = approval.risk_level === "confirm_exec";
  const busy = disabled || submitting;

  const submit = async (payload: {
    decision: "approve" | "reject" | "edit";
    edited_args?: Record<string, unknown>;
    reason?: string;
  }) => {
    setSubmitting(true);
    try {
      await onResolve(approval.id, payload);
    } finally {
      setSubmitting(false);
    }
  };

  const handleConfirmEdit = async () => {
    try {
      const parsed = JSON.parse(argsText) as unknown;
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        setJsonError("Os argumentos editados devem ser um objeto JSON.");
        return;
      }
      setJsonError(null);
      await submit({ decision: "edit", edited_args: parsed as Record<string, unknown> });
      setEditing(false);
    } catch (err) {
      setJsonError(err instanceof Error ? err.message : "JSON inválido.");
    }
  };

  return (
    <div
      data-testid={`approval-card-${approval.id}`}
      className="my-3 rounded-xl border border-amber-500/50 bg-amber-950/20 p-4 shadow-lg"
    >
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {isExec ? (
            <ShieldAlert className="h-5 w-5 text-amber-400" />
          ) : (
            <AlertTriangle className="h-5 w-5 text-amber-400" />
          )}
          <span className="font-semibold text-amber-200">
            Aprovação necessária: <code className="font-mono text-amber-100">{approval.tool}</code>
          </span>
        </div>
        <span className="rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 text-xs font-medium text-amber-300">
          {isExec ? "Execução / Alto impacto" : "Escrita no workspace"}
        </span>
      </div>

      {approval.description && (
        <p className="mb-2 text-xs text-slate-300">{approval.description}</p>
      )}

      {approval.diff_preview ? (
        <div className="mb-3">
          <div className="mb-1 text-xs font-medium text-slate-400">Prévia do diff</div>
          <DiffLines diff={approval.diff_preview} />
        </div>
      ) : (
        <div className="mb-3">
          <div className="mb-1 text-xs font-medium text-slate-400">Argumentos propostos</div>
          <pre className="max-h-56 overflow-auto rounded-lg border border-slate-800 bg-slate-950 p-3 font-mono text-xs text-slate-200">
            {JSON.stringify(approval.arguments, null, 2)}
          </pre>
        </div>
      )}

      {editing && (
        <div className="mb-3 space-y-2 rounded-lg border border-slate-700 bg-slate-900/90 p-3">
          <label className="block text-xs font-medium text-slate-300">
            Editar argumentos (JSON)
          </label>
          <textarea
            value={argsText}
            onChange={(e) => setArgsText(e.target.value)}
            rows={5}
            className="w-full rounded border border-slate-700 bg-slate-950 p-2 font-mono text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
          />
          {jsonError && <p className="text-xs text-rose-400">{jsonError}</p>}
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleConfirmEdit}
              className="rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
            >
              Aplicar edição e executar
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                setEditing(false);
                setJsonError(null);
              }}
              className="rounded-lg border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={busy}
          onClick={() => submit({ decision: "approve" })}
          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
        >
          <Check className="h-4 w-4" />
          Aprovar
        </button>

        <button
          type="button"
          disabled={busy}
          onClick={() => setEditing((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-600 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
        >
          <Edit3 className="h-3.5 w-3.5" />
          Editar argumentos
        </button>

        <div className="flex flex-1 items-center gap-2 min-w-[200px]">
          <input
            type="text"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Motivo opcional da recusa..."
            className="flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-rose-500 focus:outline-none"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => submit({ decision: "reject", reason: rejectReason })}
            className="inline-flex items-center gap-1 rounded-lg bg-rose-700/90 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-600 disabled:opacity-50"
          >
            <X className="h-4 w-4" />
            Recusar
          </button>
        </div>
      </div>
    </div>
  );
}
