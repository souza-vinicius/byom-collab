import { useCallback, useEffect, useRef, useState } from "react";
import { byomApi, streamSse } from "../api/client";
import type { SessionEventItem, SessionSnapshot } from "../api/types";

export interface ColabUpController {
  running: boolean;
  step: string | null;
  logs: string[];
  statusMessage: string | null;
  errorMessage: string | null;
  start: (force: boolean) => Promise<void>;
  clearFeedback: () => void;
}

export function useColabSessionUp(
  session: SessionSnapshot | null,
  onRefreshSession: (probeColab?: boolean) => Promise<void>,
  enabled = true,
): ColabUpController {
  const [running, setRunning] = useState(false);
  const [step, setStep] = useState<string | null>(null);
  const [logs, setLogs] = useState<string[]>([]);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const attachedJobIdRef = useRef<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const onRefreshRef = useRef(onRefreshSession);
  onRefreshRef.current = onRefreshSession;

  const attachToJob = useCallback(async (jobId: string) => {
    if (attachedJobIdRef.current === jobId) return;
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    attachedJobIdRef.current = jobId;

    setRunning(true);
    setStep("1/5");
    setLogs([]);
    setStatusMessage(null);
    setErrorMessage(null);

    try {
      await streamSse(`/api/session/jobs/${jobId}/events`, {
        signal: controller.signal,
        onEvent: (ev) => {
          const item = ev.data as unknown as SessionEventItem & {
            message?: string;
            step?: string;
            session?: string;
          };
          if (ev.event === "done") {
            setStep("5/5");
            setLogs((prev) => [...prev, `Sessão pronta: ${String(ev.data.session ?? "")}`]);
            setStatusMessage("Sessão do Colab pronta para uso.");
            return;
          }
          if (ev.event === "error") {
            setErrorMessage(String(ev.data.message ?? "Falha ao iniciar sessão."));
            return;
          }
          if (item.step) setStep(item.step);
          if (item.message) {
            const msg = item.message;
            setLogs((prev) => [...prev.slice(-120), msg]);
          }
        },
      });
      if (!controller.signal.aborted) {
        await onRefreshRef.current(true);
      }
    } catch (err) {
      if (!controller.signal.aborted) {
        setErrorMessage(err instanceof Error ? err.message : "Falha ao iniciar sessão.");
      }
    } finally {
      if (attachedJobIdRef.current === jobId) {
        attachedJobIdRef.current = null;
        setRunning(false);
      }
    }
  }, []);

  const start = useCallback(
    async (force: boolean) => {
      setErrorMessage(null);
      setStatusMessage(null);
      setLogs([]);
      setStep("1/5");
      setRunning(true);
      try {
        const job = await byomApi.startSessionUp(force);
        await attachToJob(job.job_id);
      } catch (err) {
        setErrorMessage(err instanceof Error ? err.message : "Falha ao iniciar sessão.");
        setRunning(false);
      }
    },
    [attachToJob],
  );

  const clearFeedback = useCallback(() => {
    setStatusMessage(null);
    setErrorMessage(null);
  }, []);

  useEffect(() => {
    if (!enabled) return;
    const activeJobId = session?.active_job_id;
    if (activeJobId && attachedJobIdRef.current !== activeJobId) {
      void attachToJob(activeJobId);
    }
  }, [enabled, session?.active_job_id, attachToJob]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  return {
    running,
    step,
    logs,
    statusMessage,
    errorMessage,
    start,
    clearFeedback,
  };
}
