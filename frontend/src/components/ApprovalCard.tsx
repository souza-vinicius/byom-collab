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
    <pre className="max-h-72 overflow-auto rounded-md border border-line bg-code p-3 font-mono text-xs leading-relaxed text-code-ink">
      {lines.map((line, idx) => {
        let cls = "";
        if (line.startsWith("+") && !line.startsWith("+++")) {
          cls = "byom-diff-add";
        } else if (line.startsWith("-") && !line.startsWith("---")) {
          cls = "byom-diff-del";
        } else if (line.startsWith("@@")) {
          cls = "byom-diff-hunk";
        }
        return (
          <div key={idx} className={`whitespace-pre-wrap px-1.5 ${cls}`}>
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
      className="my-3 rounded-lg border border-warn-border border-l-4 border-l-warn bg-raised p-4"
    >
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {isExec ? (
            <ShieldAlert className="h-4 w-4 text-warn" />
          ) : (
            <AlertTriangle className="h-4 w-4 text-warn" />
          )}
          <span className="text-sm font-semibold text-ink">
            Aprovação necessária:{" "}
            <code className="rounded bg-code px-1.5 py-0.5 font-mono text-xs text-code-ink">
              {approval.tool}
            </code>
          </span>
        </div>
        <span className="rounded-md border border-warn-border bg-warn-bg px-2 py-0.5 text-xs font-medium text-warn">
          {isExec ? "Execução / Alto impacto" : "Escrita no workspace"}
        </span>
      </div>

      {approval.description && (
        <p className="mb-3 text-xs text-ink-secondary">{approval.description}</p>
      )}

      {approval.diff_preview ? (
        <div className="mb-3">
          <div className="mb-1 text-xs font-medium text-ink-secondary">Prévia do diff</div>
          <DiffLines diff={approval.diff_preview} />
        </div>
      ) : (
        <div className="mb-3">
          <div className="mb-1 text-xs font-medium text-ink-secondary">Argumentos propostos</div>
          <pre className="max-h-56 overflow-auto rounded-md border border-line bg-code p-3 font-mono text-xs text-code-ink">
            {JSON.stringify(approval.arguments, null, 2)}
          </pre>
        </div>
      )}

      {editing && (
        <div className="mb-3 space-y-2 rounded-md border border-line bg-panel p-3">
          <label className="block text-xs font-medium text-ink-secondary">
            Editar argumentos (JSON)
          </label>
          <textarea
            value={argsText}
            onChange={(e) => setArgsText(e.target.value)}
            rows={5}
            className="w-full rounded-md border border-line-strong bg-raised p-2 font-mono text-xs text-ink focus:border-accent focus:outline-none"
          />
          {jsonError && <p className="text-xs text-danger">{jsonError}</p>}
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleConfirmEdit}
              className="rounded-md bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover disabled:opacity-50"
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
              className="rounded-md border border-line-strong bg-raised px-3 py-1.5 text-xs text-ink-secondary hover:text-ink"
            >
              Cancelar
            </button>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button
          type="button"
          disabled={busy}
          onClick={() => submit({ decision: "approve" })}
          className="inline-flex items-center gap-1.5 rounded-md bg-ok px-3.5 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
        >
          <Check className="h-3.5 w-3.5" />
          Aprovar
        </button>

        <button
          type="button"
          disabled={busy}
          onClick={() => setEditing((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-md border border-line-strong bg-panel px-3 py-1.5 text-xs font-medium text-ink transition-colors hover:bg-sunken disabled:opacity-50"
        >
          <Edit3 className="h-3.5 w-3.5" />
          Editar argumentos
        </button>

        <div className="flex min-w-[220px] flex-1 items-center gap-2">
          <input
            type="text"
            value={rejectReason}
            onChange={(e) => setRejectReason(e.target.value)}
            placeholder="Motivo opcional da recusa..."
            className="flex-1 rounded-md border border-line-strong bg-raised px-2.5 py-1.5 text-xs text-ink placeholder-ink-muted focus:border-danger focus:outline-none"
          />
          <button
            type="button"
            disabled={busy}
            onClick={() => submit({ decision: "reject", reason: rejectReason })}
            className="inline-flex items-center gap-1 rounded-md bg-danger px-3 py-1.5 text-xs font-semibold text-white transition-opacity hover:opacity-90 disabled:opacity-50"
          >
            <X className="h-3.5 w-3.5" />
            Recusar
          </button>
        </div>
      </div>
    </div>
  );
}
