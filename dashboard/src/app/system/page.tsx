"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  Cpu,
  FolderOpen,
  RefreshCw,
  Save,
  Server,
  Settings,
  Terminal,
  Trash2,
} from "lucide-react";
import { api } from "@/lib/api";
import type { SystemInfo } from "@/lib/types";
import { useUltron } from "@/components/UltronProvider";
import { JsonViewer } from "@/components/JsonViewer";

export default function SystemConfigPage() {
  const {
    systemStatus,
    rootInfo,
    actionLogs,
    clearLogs,
    logAction,
    refreshAll,
  } = useUltron();

  const [info, setInfo] = useState<SystemInfo | null>(null);
  const [preferences, setPreferences] = useState<Record<string, unknown>>({});
  const [patchJson, setPatchJson] = useState(
    JSON.stringify({ user_notes: ["Remote preferred"] }, null, 2)
  );
  const [healthChecks, setHealthChecks] = useState<Record<string, unknown> | null>(
    null
  );
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(
    null
  );

  const loadSystemData = useCallback(async () => {
    try {
      const [infoRes, prefsRes] = await Promise.all([
        api.system.info(),
        api.system.getPreferences(),
      ]);
      setInfo(infoRes);
      setPreferences(prefsRes);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to load system info",
      });
    }
  }, []);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void loadSystemData();
    }, 0);
    return () => window.clearTimeout(id);
  }, [loadSystemData]);

  const handlePatchPreferences = async (e: React.FormEvent) => {
    e.preventDefault();
    setFeedback(null);
    let parsed: Record<string, unknown>;
    try {
      parsed = JSON.parse(patchJson);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        throw new Error("Preferences update must be a JSON object.");
      }
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Invalid JSON",
      });
      return;
    }

    try {
      const updated = await api.system.patchPreferences(parsed);
      setPreferences(updated);
      logAction({
        method: "PATCH",
        endpoint: "/system/preferences",
        ok: true,
        summary: "Merged preferences update",
        payload: updated,
      });
      setFeedback({
        ok: true,
        text: "Preferences updated and merged into ~/.ultron/preferences.json.",
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({
        method: "PATCH",
        endpoint: "/system/preferences",
        ok: false,
        summary: msg,
      });
      setFeedback({ ok: false, text: msg });
    }
  };

  const runHealthDiagnostics = async () => {
    try {
      const [root, getH, postH, sysH] = await Promise.all([
        api.getRoot(),
        api.getHealth(),
        api.postHealth(),
        api.system.health(),
      ]);
      const bundle = {
        "GET /": root,
        "GET /health": getH,
        "POST /health": postH,
        "GET /system/health": sysH,
      };
      setHealthChecks(bundle);
      logAction({
        method: "GET/POST",
        endpoint: "/health & /system/health",
        ok: true,
        summary: "All health probes passed",
        payload: bundle,
      });
      await refreshAll();
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white flex items-center gap-2">
            <Server className="w-5 h-5 text-cyan-400" />
            System Info, Preferences &amp; Diagnostics
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Inspect server environment, edit{" "}
            <code className="font-mono">~/.ultron/preferences.json</code>, run
            health probes, and review live API telemetry.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void runHealthDiagnostics()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-medium text-white cursor-pointer"
          >
            <Activity className="w-3.5 h-3.5" />
            Run Health Probes
          </button>
          <button
            type="button"
            onClick={() => void loadSystemData()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-xs text-zinc-200 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>
      </div>

      {feedback && (
        <div
          className={`rounded-lg border px-3.5 py-2 text-xs ${
            feedback.ok
              ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-300"
              : "border-rose-500/40 bg-rose-950/40 text-rose-300"
          }`}
        >
          {feedback.text}
        </div>
      )}

      {healthChecks && (
        <JsonViewer
          data={healthChecks}
          title="Health Probe Results (GET /, GET /health, POST /health, GET /system/health)"
          maxHeight="max-h-60"
        />
      )}

      {/* System Info Cards */}
      {info && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Cpu className="w-4 h-4 text-cyan-400" />
              Runtime &amp; Paths (GET /system/info)
            </h2>
            <div className="space-y-2 text-xs">
              {[
                ["Service", `${info.name} v${info.version}`],
                ["Python", info.python],
                ["Platform", info.platform],
                ["Working Dir", info.working_directory],
                ["Ultron Home", info.ultron_home],
                ["Database Path", info.database_path],
                ["Preferences Path", info.preferences_path],
              ].map(([k, v]) => (
                <div
                  key={k}
                  className="flex items-start justify-between gap-4 border-b border-zinc-800/60 pb-1.5"
                >
                  <span className="text-zinc-400 shrink-0">{k}</span>
                  <span className="font-mono text-zinc-200 text-right break-all">
                    {v}
                  </span>
                </div>
              ))}
            </div>

            <div className="pt-2">
              <div className="text-xs font-medium text-zinc-400 mb-2">
                Environment Flags
              </div>
              <div className="flex flex-wrap gap-2">
                <span
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border text-[11px] font-mono ${
                    info.environment.deepseek_configured
                      ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                      : "border-rose-500/30 bg-rose-500/10 text-rose-300"
                  }`}
                >
                  <CheckCircle2 className="w-3 h-3" />
                  DEEPSEEK_API_KEY:{" "}
                  {info.environment.deepseek_configured ? "SET" : "MISSING"}
                </span>
                <span className="px-2.5 py-1 rounded-md border border-zinc-800 bg-zinc-950 text-[11px] font-mono text-zinc-300">
                  Vision: {info.environment.vision_provider || "none"}
                </span>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <FolderOpen className="w-4 h-4 text-emerald-400" />
              Browser Configuration &amp; Aggregate Status
            </h2>
            <JsonViewer
              data={info.browser}
              title="info.browser"
              maxHeight="max-h-52"
            />
            <JsonViewer
              data={{ root: rootInfo, status: systemStatus }}
              title="GET / & GET /system/status"
              maxHeight="max-h-52"
            />
          </div>
        </div>
      )}

      {/* Preferences Editor */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Settings className="w-4 h-4 text-amber-400" />
              Current Preferences (GET /system/preferences)
            </h2>
            <button
              type="button"
              onClick={() =>
                setPatchJson(JSON.stringify(preferences, null, 2))
              }
              className="text-xs text-cyan-400 hover:underline cursor-pointer"
            >
              Copy to editor
            </button>
          </div>
          <JsonViewer
            data={preferences}
            title="preferences.json"
            maxHeight="max-h-80"
          />
        </div>

        <form
          onSubmit={handlePatchPreferences}
          className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3"
        >
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Deep-Merge Update (PATCH /system/preferences)
            </h2>
          </div>
          <p className="text-xs text-zinc-400">
            Any JSON object submitted here is deep-merged into{" "}
            <code className="font-mono text-zinc-300">
              ~/.ultron/preferences.json
            </code>
            .
          </p>
          <textarea
            rows={10}
            value={patchJson}
            onChange={(e) => setPatchJson(e.target.value)}
            className="w-full p-3 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 focus:outline-none focus:border-cyan-500"
          />
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white cursor-pointer"
          >
            <Save className="w-3.5 h-3.5" />
            Merge Preferences
          </button>
        </form>
      </div>

      {/* Session API Action Log */}
      <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <Terminal className="w-4 h-4 text-zinc-400" />
            Session API Call History ({actionLogs.length})
          </h2>
          <button
            type="button"
            onClick={clearLogs}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-xs text-zinc-400 cursor-pointer"
          >
            <Trash2 className="w-3 h-3" />
            Clear
          </button>
        </div>

        {actionLogs.length === 0 ? (
          <div className="text-xs text-zinc-500 py-6 text-center">
            API calls triggered from the dashboard will appear here with
            response payloads.
          </div>
        ) : (
          <div className="space-y-2 max-h-96 overflow-auto">
            {actionLogs.map((entry) => (
              <details
                key={entry.id}
                className="rounded-lg border border-zinc-800 bg-zinc-950/90 p-2.5 text-xs"
              >
                <summary className="flex items-center justify-between gap-2 cursor-pointer list-none">
                  <div className="flex items-center gap-2 font-mono min-w-0">
                    <span
                      className={`px-1.5 py-0.5 rounded text-[10px] ${
                        entry.ok
                          ? "bg-emerald-500/15 text-emerald-300"
                          : "bg-rose-500/15 text-rose-300"
                      }`}
                    >
                      {entry.method}
                    </span>
                    <span className="text-zinc-200 truncate">
                      {entry.endpoint}
                    </span>
                    <span className="text-zinc-500 truncate">
                      — {entry.summary}
                    </span>
                  </div>
                  <span className="text-[10px] font-mono text-zinc-500 shrink-0">
                    {new Date(entry.timestamp).toLocaleTimeString()}
                  </span>
                </summary>
                {entry.payload !== undefined && (
                  <div className="mt-2">
                    <JsonViewer data={entry.payload} maxHeight="max-h-48" />
                  </div>
                )}
              </details>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
