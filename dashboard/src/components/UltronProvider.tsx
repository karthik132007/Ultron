"use client";

import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  DEFAULT_API_URL,
  api,
  getApiBaseUrl,
  setApiBaseUrl,
} from "@/lib/api";
import type {
  ActionLogEntry,
  AgentStatus,
  BrowserStatus,
  QueueFlushResult,
  QueueStatus,
  RootInfo,
  SystemStatus,
} from "@/lib/types";

interface UltronContextValue {
  apiUrl: string;
  updateApiUrl: (url: string) => void;
  connected: boolean;
  loading: boolean;
  lastError: string | null;
  lastUpdatedAt: string | null;
  pollMs: number;
  setPollMs: (ms: number) => void;
  rootInfo: RootInfo | null;
  systemStatus: SystemStatus | null;
  queueStatus: QueueStatus | null;
  actionLogs: ActionLogEntry[];
  clearLogs: () => void;
  logAction: (entry: Omit<ActionLogEntry, "id" | "timestamp">) => void;
  refreshAll: () => Promise<void>;
  stopAgent: (closeBrowser?: boolean) => Promise<AgentStatus | null>;
  takeoverBrowser: () => Promise<{
    agent: AgentStatus;
    browser: BrowserStatus;
  } | null>;
  resetAgent: () => Promise<AgentStatus | null>;
  flushQueue: () => Promise<QueueFlushResult | null>;
}

const UltronContext = createContext<UltronContextValue | null>(null);

export function UltronProvider({ children }: { children: React.ReactNode }) {
  const [apiUrl, setApiUrlState] = useState<string>(DEFAULT_API_URL);
  const [connected, setConnected] = useState(false);
  const [loading, setLoading] = useState(true);
  const [lastError, setLastError] = useState<string | null>(null);
  const [lastUpdatedAt, setLastUpdatedAt] = useState<string | null>(null);
  const [pollMs, setPollMs] = useState<number>(2500);
  const [rootInfo, setRootInfo] = useState<RootInfo | null>(null);
  const [systemStatus, setSystemStatus] = useState<SystemStatus | null>(null);
  const [queueStatus, setQueueStatus] = useState<QueueStatus | null>(null);
  const [actionLogs, setActionLogs] = useState<ActionLogEntry[]>([]);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    const saved = getApiBaseUrl();
    const timer = window.setTimeout(() => {
      if (!mountedRef.current) return;
      setApiUrlState((prev) => (prev === saved ? prev : saved));
    }, 0);
    return () => {
      mountedRef.current = false;
      window.clearTimeout(timer);
    };
  }, []);

  const logAction = useCallback(
    (entry: Omit<ActionLogEntry, "id" | "timestamp">) => {
      const full: ActionLogEntry = {
        ...entry,
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        timestamp: new Date().toISOString(),
      };
      setActionLogs((prev) => [full, ...prev].slice(0, 80));
    },
    []
  );

  const clearLogs = useCallback(() => {
    setActionLogs([]);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [statusRes, queueRes, rootRes] = await Promise.all([
        api.system.status(),
        api.db.queue().catch(() => null),
        rootInfo ? Promise.resolve(rootInfo) : api.getRoot().catch(() => null),
      ]);
      if (!mountedRef.current) return;
      setSystemStatus(statusRes);
      if (queueRes) setQueueStatus(queueRes);
      if (rootRes) setRootInfo(rootRes);
      setConnected(true);
      setLastError(null);
      setLastUpdatedAt(new Date().toISOString());
    } catch (err) {
      if (!mountedRef.current) return;
      setConnected(false);
      setLastError(err instanceof Error ? err.message : "Failed to reach API");
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [rootInfo]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void refreshAll();
    }, 0);
    return () => window.clearTimeout(id);
  }, [apiUrl, refreshAll]);

  useEffect(() => {
    if (!pollMs || pollMs <= 0) return;
    const id = window.setInterval(() => {
      void refreshAll();
    }, pollMs);
    return () => window.clearInterval(id);
  }, [pollMs, refreshAll]);

  const updateApiUrl = useCallback(
    (url: string) => {
      const normalized = setApiBaseUrl(url);
      setApiUrlState(normalized);
      setRootInfo(null);
      setLoading(true);
    },
    []
  );

  const stopAgent = useCallback(
    async (closeBrowser = false) => {
      try {
        const res = await api.agent.stop(closeBrowser);
        logAction({
          method: "POST",
          endpoint: `/agent/stop?close_browser=${closeBrowser}`,
          ok: true,
          summary: `Agent state: ${res.state}`,
          payload: res,
        });
        await refreshAll();
        return res;
      } catch (err) {
        const msg = err instanceof Error ? err.message : String(err);
        logAction({
          method: "POST",
          endpoint: `/agent/stop?close_browser=${closeBrowser}`,
          ok: false,
          summary: msg,
        });
        return null;
      }
    },
    [logAction, refreshAll]
  );

  const takeoverBrowser = useCallback(async () => {
    try {
      const res = await api.browser.takeover();
      logAction({
        method: "POST",
        endpoint: "/browser/takeover",
        ok: true,
        summary: `Taken over browser (agent: ${res.agent.state})`,
        payload: res,
      });
      await refreshAll();
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({
        method: "POST",
        endpoint: "/browser/takeover",
        ok: false,
        summary: msg,
      });
      return null;
    }
  }, [logAction, refreshAll]);

  const resetAgent = useCallback(async () => {
    try {
      const res = await api.agent.reset();
      logAction({
        method: "POST",
        endpoint: "/agent/reset",
        ok: true,
        summary: `Agent reset to ${res.state}`,
        payload: res,
      });
      await refreshAll();
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({
        method: "POST",
        endpoint: "/agent/reset",
        ok: false,
        summary: msg,
      });
      return null;
    }
  }, [logAction, refreshAll]);

  const flushQueue = useCallback(async () => {
    try {
      const res = await api.db.flushQueue();
      logAction({
        method: "POST",
        endpoint: "/db/queue/flush",
        ok: true,
        summary: `Flushed ${res.attempted} items (${res.applications} apps, ${res.job_status_updates} status updates, ${res.pending} pending)`,
        payload: res,
      });
      await refreshAll();
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({
        method: "POST",
        endpoint: "/db/queue/flush",
        ok: false,
        summary: msg,
      });
      return null;
    }
  }, [logAction, refreshAll]);

  const value = useMemo<UltronContextValue>(
    () => ({
      apiUrl,
      updateApiUrl,
      connected,
      loading,
      lastError,
      lastUpdatedAt,
      pollMs,
      setPollMs,
      rootInfo,
      systemStatus,
      queueStatus,
      actionLogs,
      clearLogs,
      logAction,
      refreshAll,
      stopAgent,
      takeoverBrowser,
      resetAgent,
      flushQueue,
    }),
    [
      apiUrl,
      updateApiUrl,
      connected,
      loading,
      lastError,
      lastUpdatedAt,
      pollMs,
      rootInfo,
      systemStatus,
      queueStatus,
      actionLogs,
      clearLogs,
      logAction,
      refreshAll,
      stopAgent,
      takeoverBrowser,
      resetAgent,
      flushQueue,
    ]
  );

  return (
    <UltronContext.Provider value={value}>{children}</UltronContext.Provider>
  );
}

export function useUltron() {
  const ctx = useContext(UltronContext);
  if (!ctx) {
    throw new Error("useUltron must be used inside UltronProvider");
  }
  return ctx;
}
