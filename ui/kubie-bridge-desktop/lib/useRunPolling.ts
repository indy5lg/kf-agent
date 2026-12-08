"use client";

import { useEffect, useState } from "react";
import { getRunStatus, type RunStatus } from "./api";

export function useRunPolling(runId: string | null) {
  const [snapshot, setSnapshot] = useState<{id: string; status: RunStatus | null; failed: boolean} | null>(null);
  const [retryCount, setRetryCount] = useState(0);
  useEffect(() => {
    if (!runId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function poll() {
      try {
        const status = await getRunStatus(runId!);
        if (cancelled) return;
        setSnapshot({id: runId!, status, failed: false});
        if (status.status === "queued" || status.status === "running") timer = setTimeout(poll, 2000);
      } catch {
        if (!cancelled) setSnapshot(previous => ({id: runId!, status: previous?.id === runId ? previous.status : null, failed: true}));
      }
    }
    void poll();
    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [runId, retryCount]);
  return {
    status: snapshot?.id === runId ? snapshot.status : null,
    pollingFailed: snapshot?.id === runId && snapshot.failed,
    retry: () => setRetryCount(value => value + 1),
  };
}
