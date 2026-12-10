"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  Bot,
  Briefcase,
  Database,
  FileCheck2,
  Globe,
  Hand,
  Layers,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  Square,
  Terminal,
  Zap,
} from "lucide-react";
import { api } from "@/lib/api";
import type { ApplicationRecord, JobRecord } from "@/lib/types";
import { useUltron } from "@/components/UltronProvider";
import { StateBadge } from "@/components/DashboardShell";
import { AgentResultInspector } from "@/components/AgentResultInspector";

export default function CommandCenterPage() {
  const {
    systemStatus,
    queueStatus,
    actionLogs,
    logAction,
    refreshAll,
    stopAgent,
    takeoverBrowser,
    resetAgent,
    flushQueue,
  } = useUltron();

  const [promptInput, setPromptInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [recentJobs, setRecentJobs] = useState<JobRecord[]>([]);
  const [recentApps, setRecentApps] = useState<ApplicationRecord[]>([]);
  const [previewTick, setPreviewTick] = useState(0);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);

  const agent = systemStatus?.agent;
  const browser = systemStatus?.browser;
  const db = systemStatus?.database;

  const loadDbPreview = useCallback(async () => {
    try {
      const [jobs, apps] = await Promise.all([
        api.db.jobs.list({ limit: 5, offset: 0 }),
        api.db.applications.list({ limit: 5, offset: 0 }),
      ]);
      setRecentJobs(jobs);
      setRecentApps(apps);
    } catch {
      // ignore if DB unavailable
    }
  }, []);

  const refreshBrowserPreview = useCallback(async () => {
    if (!browser?.running) {
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      return;
    }
    try {
      const { blob, pageUrl } = await api.browser.fetchScreenshot(false);
      const nextUrl = URL.createObjectURL(blob);
      setPreviewUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return nextUrl;
      });
      setPreviewError(pageUrl ? `Live: ${pageUrl}` : null);
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : "No screenshot");
    }
  }, [browser?.running]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void loadDbPreview();
    }, 0);
    return () => window.clearTimeout(id);
  }, [loadDbPreview, db?.jobs, db?.applications]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void refreshBrowserPreview();
    }, 0);
    return () => window.clearTimeout(id);
  }, [refreshBrowserPreview, previewTick]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  const handleStartLoop = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await api.agent.run({});
      logAction({
        method: "POST",
        endpoint: "/agent/run",
        ok: true,
        summary: `Started discovery loop (${res.state})`,
        payload: res,
      });
      setFeedback({ ok: true, text: "Agent discovery loop started." });
      await refreshAll();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({ method: "POST", endpoint: "/agent/run", ok: false, summary: msg });
      setFeedback({ ok: false, text: msg });
    } finally {
      setBusy(false);
    }
  };

  const handleQuickPrompt = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!promptInput.trim()) return;
    setBusy(true);
    setFeedback(null);
    try {
      const res = await api.agent.prompt({
        prompt: promptInput.trim(),
        close_browser_on_finish: false,
      });
      logAction({
        method: "POST",
        endpoint: "/agent/prompt",
        ok: true,
        summary: `Started prompt (${res.state})`,
        payload: res,
      });
      setFeedback({ ok: true, text: "Prompt dispatched to agent." });
      setPromptInput("");
      await refreshAll();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({
        method: "POST",
        endpoint: "/agent/prompt",
        ok: false,
        summary: msg,
      });
      setFeedback({ ok: false, text: msg });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white">
            Command Center
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Real-time overview of the Ultron agent, browser session, database,
            and write queue.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link
            href="/browser"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white transition-colors"
          >
            <Globe className="w-3.5 h-3.5" />
            Open Remote Browser
          </Link>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400 flex items-center gap-1.5">
              <Bot className="w-4 h-4 text-cyan-400" />
              Agent Controller
            </span>
            <StateBadge state={agent?.state} />
          </div>
          <div className="text-lg font-mono text-white">
            {agent?.mode ? `Mode: ${agent.mode}` : "Ready / Idle"}
          </div>
          <div className="text-[11px] font-mono text-zinc-500">
            {agent?.duration_seconds !== null && agent?.duration_seconds !== undefined
              ? `Duration: ${agent.duration_seconds.toFixed(1)}s`
              : "No active run"}
          </div>
        </div>

        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400 flex items-center gap-1.5">
              <Globe className="w-4 h-4 text-emerald-400" />
              Browser Session
            </span>
            <span
              className={`text-[11px] font-mono px-2 py-0.5 rounded-full border ${
                browser?.running
                  ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                  : "border-zinc-700 bg-zinc-800 text-zinc-400"
              }`}
            >
              {browser?.running ? "ACTIVE" : "STOPPED"}
            </span>
          </div>
          <div className="text-sm font-medium text-white truncate">
            {browser?.title || (browser?.running ? "(blank tab)" : "Not launched")}
          </div>
          <div className="text-[11px] font-mono text-zinc-500 truncate">
            {browser?.url || "Start or run agent to launch Chromium"}
          </div>
        </div>

        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400 flex items-center gap-1.5">
              <Database className="w-4 h-4 text-blue-400" />
              SQLite Records
            </span>
            <Link
              href="/database"
              className="text-[11px] text-cyan-400 hover:underline inline-flex items-center gap-0.5"
            >
              Explore <ArrowRight className="w-3 h-3" />
            </Link>
          </div>
          <div className="flex items-baseline gap-4">
            <div>
              <span className="text-2xl font-mono font-semibold text-white">
                {db?.jobs ?? "—"}
              </span>
              <span className="text-xs text-zinc-400 ml-1.5">jobs</span>
            </div>
            <div>
              <span className="text-2xl font-mono font-semibold text-white">
                {db?.applications ?? "—"}
              </span>
              <span className="text-xs text-zinc-400 ml-1.5">apps</span>
            </div>
          </div>
          <div className="text-[11px] font-mono text-zinc-500">
            {db?.error ? `DB error: ${db.error}` : "GET /db/stats synchronized"}
          </div>
        </div>

        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-4 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium text-zinc-400 flex items-center gap-1.5">
              <Layers className="w-4 h-4 text-amber-400" />
              Agent Write Queue
            </span>
            <button
              type="button"
              onClick={() => void flushQueue()}
              className="text-[11px] font-mono px-2 py-0.5 rounded bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 cursor-pointer"
            >
              Flush Now
            </button>
          </div>
          <div className="text-2xl font-mono font-semibold text-white">
            {queueStatus?.pending ?? 0}{" "}
            <span className="text-xs font-normal text-zinc-400">pending</span>
          </div>
          <div className="text-[11px] font-mono text-zinc-500">
            Queued application &amp; job updates
          </div>
        </div>
      </div>

      {/* Middle Grid: Quick Agent Control + Mini Browser Stream */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Agent Quick Control */}
        <div className="lg:col-span-7 rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Zap className="w-4 h-4 text-cyan-400" />
              Agent Quick Control
            </h2>
            <div className="flex items-center gap-2 flex-wrap">
              <button
                type="button"
                disabled={busy || agent?.running}
                onClick={handleStartLoop}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
              >
                <Play className="w-3.5 h-3.5" />
                Start Loop
              </button>
              <button
                type="button"
                disabled={!agent?.running}
                onClick={() => void takeoverBrowser()}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 disabled:opacity-40 text-xs font-medium cursor-pointer"
              >
                <Hand className="w-3.5 h-3.5" />
                Takeover
              </button>
              <button
                type="button"
                disabled={!agent?.running}
                onClick={() => void stopAgent(false)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-300 hover:bg-rose-500/25 disabled:opacity-40 text-xs font-medium cursor-pointer"
              >
                <Square className="w-3.5 h-3.5" />
                Stop
              </button>
              <button
                type="button"
                disabled={agent?.running}
                onClick={() => void resetAgent()}
                className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-zinc-700 bg-zinc-800/80 hover:bg-zinc-800 disabled:opacity-40 text-xs text-zinc-200 cursor-pointer"
              >
                <RotateCcw className="w-3.5 h-3.5" />
                Reset
              </button>
            </div>
          </div>

          <form onSubmit={handleQuickPrompt} className="flex gap-2">
            <input
              value={promptInput}
              onChange={(e) => setPromptInput(e.target.value)}
              placeholder="Run a free-form prompt via POST /agent/prompt..."
              className="flex-1 px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-500 focus:outline-none focus:border-cyan-500"
            />
            <button
              type="submit"
              disabled={busy || agent?.running || !promptInput.trim()}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
            >
              <Send className="w-3.5 h-3.5" />
              Run Prompt
            </button>
          </form>

          {feedback && (
            <div
              className={`rounded-lg border px-3 py-2 text-xs ${
                feedback.ok
                  ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-300"
                  : "border-rose-500/30 bg-rose-950/30 text-rose-300"
              }`}
            >
              {feedback.text}
            </div>
          )}

          {agent?.error && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-950/40 p-3 text-xs font-mono text-rose-200">
              {agent.error}
            </div>
          )}

          <div className="pt-1">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-medium text-zinc-400">
                Latest Agent Run Peek
              </span>
              <Link
                href="/agent"
                className="text-xs text-cyan-400 hover:underline inline-flex items-center gap-1"
              >
                Full Run Studio <ArrowRight className="w-3 h-3" />
              </Link>
            </div>
            <AgentResultInspector result={agent?.result} />
          </div>
        </div>

        {/* Mini Live Browser Preview */}
        <div className="lg:col-span-5 rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Globe className="w-4 h-4 text-emerald-400" />
              Browser Live Preview
            </h2>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setPreviewTick((t) => t + 1)}
                className="inline-flex items-center gap-1 px-2 py-1 rounded border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-[11px] text-zinc-300 cursor-pointer"
              >
                <RefreshCw className="w-3 h-3" />
                Snap
              </button>
              <Link
                href="/browser"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-[11px] text-zinc-100"
              >
                Remote Control <ArrowRight className="w-3 h-3" />
              </Link>
            </div>
          </div>

          <div className="relative aspect-[16/10] w-full rounded-lg border border-zinc-800 bg-zinc-950 overflow-hidden flex items-center justify-center">
            {previewUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img
                src={previewUrl}
                alt="Browser preview"
                className="w-full h-full object-contain"
              />
            ) : (
              <div className="text-center px-6 space-y-2">
                <Globe className="w-8 h-8 text-zinc-700 mx-auto" />
                <p className="text-xs text-zinc-500">
                  {browser?.running
                    ? previewError || "Click Snap to capture screenshot"
                    : "Browser is not running. Launch it in Remote Browser or start the agent."}
                </p>
                {!browser?.running && (
                  <button
                    type="button"
                    onClick={async () => {
                      await api.browser.start();
                      await refreshAll();
                      setPreviewTick((t) => t + 1);
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-medium text-white cursor-pointer"
                  >
                    <Play className="w-3.5 h-3.5" />
                    Launch Browser
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="text-[11px] font-mono text-zinc-500 truncate">
            {browser?.url || previewError || "No active URL"}
          </div>

          {/* Recent API Action Log */}
          <div className="mt-1 border-t border-zinc-800/80 pt-3">
            <div className="flex items-center justify-between mb-2">
              <span className="text-xs font-medium text-zinc-400 flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5" />
                Recent Dashboard Actions
              </span>
              <Link
                href="/system"
                className="text-[11px] text-cyan-400 hover:underline"
              >
                All logs
              </Link>
            </div>
            <div className="space-y-1.5 max-h-40 overflow-auto">
              {actionLogs.length === 0 ? (
                <div className="text-xs text-zinc-600">
                  No actions dispatched yet in this session.
                </div>
              ) : (
                actionLogs.slice(0, 5).map((entry) => (
                  <div
                    key={entry.id}
                    className="flex items-center justify-between gap-2 text-[11px] font-mono px-2 py-1 rounded bg-zinc-950 border border-zinc-800/70"
                  >
                    <span
                      className={
                        entry.ok ? "text-emerald-400" : "text-rose-400"
                      }
                    >
                      {entry.method} {entry.endpoint}
                    </span>
                    <span className="text-zinc-500 truncate">
                      {entry.summary}
                    </span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>

      {/* Bottom Grid: Recent Jobs & Applications */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <Briefcase className="w-4 h-4 text-blue-400" />
              Recent Jobs
            </h2>
            <Link
              href="/database"
              className="text-xs text-cyan-400 hover:underline"
            >
              Manage all
            </Link>
          </div>
          {recentJobs.length === 0 ? (
            <div className="text-xs text-zinc-500 py-4 text-center">
              No jobs in database yet.
            </div>
          ) : (
            <div className="divide-y divide-zinc-800/80">
              {recentJobs.map((job) => (
                <div
                  key={job.id}
                  className="py-2.5 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-zinc-100 truncate">
                      #{job.id} · {job.title}
                    </div>
                    <div className="text-[11px] text-zinc-400 truncate">
                      {job.company || "Unknown company"} ·{" "}
                      {job.location || "Remote/N/A"} ·{" "}
                      <span className="font-mono text-zinc-500">
                        {job.job_source || "source?"}
                      </span>
                    </div>
                  </div>
                  <span className="shrink-0 text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-800 text-zinc-300">
                    {job.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <FileCheck2 className="w-4 h-4 text-emerald-400" />
              Recent Applications
            </h2>
            <Link
              href="/database?tab=applications"
              className="text-xs text-cyan-400 hover:underline"
            >
              Manage all
            </Link>
          </div>
          {recentApps.length === 0 ? (
            <div className="text-xs text-zinc-500 py-4 text-center">
              No applications recorded yet.
            </div>
          ) : (
            <div className="divide-y divide-zinc-800/80">
              {recentApps.map((app) => (
                <div
                  key={app.id}
                  className="py-2.5 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-medium text-zinc-100">
                      Application #{app.id} → Job #{app.job_id}
                    </div>
                    <div className="text-[11px] text-zinc-400 truncate">
                      Resume modified: {app.resume_modified ? "Yes" : "No"}{" "}
                      {app.summary_of_resume_change
                        ? `· ${app.summary_of_resume_change}`
                        : ""}
                    </div>
                  </div>
                  <span className="shrink-0 text-[11px] font-mono px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-300">
                    {app.status}
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
