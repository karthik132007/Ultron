"use client";

import React, { useState } from "react";
import {
  AlertCircle,
  Bot,
  Clock,
  Download,
  Hand,
  Play,
  RefreshCw,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  Terminal,
} from "lucide-react";
import { api } from "@/lib/api";
import type { AgentResult, AgentStatus } from "@/lib/types";
import { useUltron } from "@/components/UltronProvider";
import { StateBadge } from "@/components/DashboardShell";
import { AgentResultInspector } from "@/components/AgentResultInspector";
import { JsonViewer } from "@/components/JsonViewer";

const PROMPT_PRESETS = [
  "Check browser status and list all open tabs.",
  "Inspect the current page in the browser and summarize all visible interactive form fields.",
  "Fetch recent Greenhouse job listings and tell me the top 5 matching roles.",
  "Check my unread job-application emails and summarize any interview invitations or rejections.",
];

export default function AgentRunsPage() {
  const {
    systemStatus,
    logAction,
    refreshAll,
    stopAgent,
    takeoverBrowser,
    resetAgent,
  } = useUltron();

  const agent = systemStatus?.agent;

  const [sitesText, setSitesText] = useState("");
  const [limitText, setLimitText] = useState("");
  const [closeBrowserOnFinish, setCloseBrowserOnFinish] = useState(false);
  const [promptText, setPromptText] = useState("");
  const [promptCloseBrowser, setPromptCloseBrowser] = useState(false);
  const [stopCloseBrowser, setStopCloseBrowser] = useState(false);

  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [explicitStatus, setExplicitStatus] = useState<AgentStatus | null>(
    null
  );
  const [explicitResult, setExplicitResult] = useState<AgentResult | null>(
    null
  );

  const currentStatus = explicitStatus ?? agent ?? null;

  const parseSites = (raw: string): string[] | null => {
    const list = raw
      .split(/[\n,]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    return list.length > 0 ? list : null;
  };

  const runAction = async (
    label: string,
    endpoint: string,
    fn: () => Promise<AgentStatus>
  ) => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fn();
      setExplicitStatus(res);
      logAction({
        method: "POST",
        endpoint,
        ok: true,
        summary: `${label} -> ${res.state}`,
        payload: res,
      });
      setFeedback({ ok: true, text: `${label}: state is now "${res.state}".` });
      await refreshAll();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({ method: "POST", endpoint, ok: false, summary: msg });
      setFeedback({ ok: false, text: msg });
    } finally {
      setBusy(false);
    }
  };

  const handleFetchStatus = async () => {
    try {
      const res = await api.agent.status();
      setExplicitStatus(res);
      logAction({
        method: "GET",
        endpoint: "/agent/status",
        ok: true,
        summary: `state=${res.state}`,
        payload: res,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({ method: "GET", endpoint: "/agent/status", ok: false, summary: msg });
      setFeedback({ ok: false, text: msg });
    }
  };

  const handleFetchResult = async () => {
    try {
      const res = await api.agent.result();
      setExplicitResult(res);
      logAction({
        method: "GET",
        endpoint: "/agent/result",
        ok: true,
        summary: `Fetched result (state=${res.state})`,
        payload: res,
      });
      setFeedback({ ok: true, text: "Fetched latest /agent/result payload." });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({ method: "GET", endpoint: "/agent/result", ok: false, summary: msg });
      setFeedback({ ok: false, text: msg });
    }
  };

  const buildLoopPayload = () => {
    const parsedLimit =
      limitText.trim() !== "" ? Number(limitText.trim()) : null;
    if (
      parsedLimit !== null &&
      (!Number.isInteger(parsedLimit) || parsedLimit < 0)
    ) {
      throw new Error("Limit must be a non-negative integer.");
    }
    return {
      sites: parseSites(sitesText),
      limit: parsedLimit,
      close_browser_on_finish: closeBrowserOnFinish,
    };
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white flex items-center gap-2">
            <Bot className="w-5 h-5 text-cyan-400" />
            Agent Runs &amp; Execution Inspector
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Launch discovery loops or custom prompts, peek into live state,
            stop/takeover, and inspect full execution traces.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleFetchStatus()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-xs text-zinc-200 cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            GET /agent/status
          </button>
          <button
            type="button"
            onClick={() => void handleFetchResult()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-xs text-zinc-200 cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            GET /agent/result
          </button>
        </div>
      </div>

      {feedback && (
        <div
          className={`rounded-lg border px-3.5 py-2.5 text-xs flex items-center gap-2 ${
            feedback.ok
              ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-300"
              : "border-rose-500/40 bg-rose-950/40 text-rose-300"
          }`}
        >
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Control Forms Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Discovery & Apply Loop */}
        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white">
              Discovery &amp; Application Loop
            </h2>
            <span className="text-[11px] font-mono text-zinc-500">
              POST /agent/run · /agent/start · /run
            </span>
          </div>

          <div className="space-y-3">
            <div>
              <label className="block text-xs text-zinc-400 mb-1">
                Target Sites (optional, comma or newline separated URLs; blank =
                default whitelist sites)
              </label>
              <textarea
                rows={2}
                value={sitesText}
                onChange={(e) => setSitesText(e.target.value)}
                placeholder="https://in.indeed.com/, https://wellfound.com/"
                className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-cyan-500"
              />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 items-end">
              <div>
                <label className="block text-xs text-zinc-400 mb-1">
                  Greenhouse Job Limit (optional)
                </label>
                <input
                  type="number"
                  min={0}
                  value={limitText}
                  onChange={(e) => setLimitText(e.target.value)}
                  placeholder="Unlimited"
                  className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-cyan-500"
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-zinc-300 py-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={closeBrowserOnFinish}
                  onChange={(e) => setCloseBrowserOnFinish(e.target.checked)}
                  className="rounded border-zinc-700 bg-zinc-950"
                />
                Close browser when finished
              </label>
            </div>

            <div className="flex flex-wrap gap-2 pt-1">
              <button
                type="button"
                disabled={busy || currentStatus?.running}
                onClick={() => {
                  try {
                    const payload = buildLoopPayload();
                    void runAction("POST /agent/run", "/agent/run", () =>
                      api.agent.run(payload)
                    );
                  } catch (e) {
                    setFeedback({
                      ok: false,
                      text: e instanceof Error ? e.message : String(e),
                    });
                  }
                }}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
              >
                <Play className="w-3.5 h-3.5" />
                Run Loop (/agent/run)
              </button>

              <button
                type="button"
                disabled={busy || currentStatus?.running}
                onClick={() => {
                  try {
                    const payload = buildLoopPayload();
                    void runAction("POST /agent/start", "/agent/start", () =>
                      api.agent.start(payload)
                    );
                  } catch (e) {
                    setFeedback({
                      ok: false,
                      text: e instanceof Error ? e.message : String(e),
                    });
                  }
                }}
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-zinc-700 bg-zinc-800 hover:bg-zinc-700 disabled:opacity-40 text-xs text-zinc-200 cursor-pointer"
              >
                Start (/agent/start)
              </button>

              <button
                type="button"
                disabled={busy || currentStatus?.running}
                onClick={() =>
                  void runAction("POST /run (legacy)", "/run", () =>
                    api.runLegacy()
                  )
                }
                className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 disabled:opacity-40 text-xs font-mono text-zinc-400 cursor-pointer"
                title="Compatibility alias POST /run with default options"
              >
                POST /run
              </button>
            </div>
          </div>
        </div>

        {/* Free-form Prompt Mode */}
        <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-white flex items-center gap-1.5">
              <Sparkles className="w-4 h-4 text-cyan-400" />
              Single Prompt Execution
            </h2>
            <span className="text-[11px] font-mono text-zinc-500">
              POST /agent/prompt
            </span>
          </div>

          <textarea
            rows={3}
            value={promptText}
            onChange={(e) => setPromptText(e.target.value)}
            placeholder="Instruct the Ultron agent directly..."
            className="w-full px-3 py-2 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-cyan-500"
          />

          <div className="flex flex-wrap gap-1.5">
            {PROMPT_PRESETS.map((preset, i) => (
              <button
                key={i}
                type="button"
                onClick={() => setPromptText(preset)}
                className="text-[11px] px-2 py-1 rounded border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-zinc-400 hover:text-zinc-200 transition-colors cursor-pointer text-left"
              >
                {preset.slice(0, 48)}…
              </button>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs text-zinc-300 cursor-pointer">
              <input
                type="checkbox"
                checked={promptCloseBrowser}
                onChange={(e) => setPromptCloseBrowser(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-950"
              />
              Close browser on finish
            </label>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={busy || currentStatus?.running || !promptText.trim()}
                onClick={() =>
                  void runAction("POST /agent/prompt", "/agent/prompt", () =>
                    api.agent.prompt({
                      prompt: promptText.trim(),
                      close_browser_on_finish: promptCloseBrowser,
                    })
                  )
                }
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
              >
                <Send className="w-3.5 h-3.5" />
                Execute Prompt
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Lifecycle Controls & Live Telemetry */}
      <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <h2 className="text-sm font-semibold text-white">
              Active Run Telemetry
            </h2>
            <StateBadge state={currentStatus?.state} />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-xs text-zinc-400 mr-1 cursor-pointer">
              <input
                type="checkbox"
                checked={stopCloseBrowser}
                onChange={(e) => setStopCloseBrowser(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-950"
              />
              Close browser on stop
            </label>
            <button
              type="button"
              onClick={() => void takeoverBrowser()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 text-xs font-medium cursor-pointer"
            >
              <Hand className="w-3.5 h-3.5" />
              Takeover (/browser/takeover)
            </button>
            <button
              type="button"
              onClick={() => void stopAgent(stopCloseBrowser)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-300 hover:bg-rose-500/25 text-xs font-medium cursor-pointer"
            >
              <Square className="w-3.5 h-3.5" />
              Stop (/agent/stop)
            </button>
            <button
              type="button"
              disabled={currentStatus?.running}
              onClick={() => void resetAgent()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-700 bg-zinc-800 hover:bg-zinc-700 disabled:opacity-40 text-xs text-zinc-200 cursor-pointer"
            >
              <RotateCcw className="w-3.5 h-3.5" />
              Reset (/agent/reset)
            </button>
          </div>
        </div>

        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
            <div className="text-[10px] uppercase text-zinc-500">State</div>
            <div className="text-xs font-mono text-zinc-100 mt-0.5">
              {currentStatus?.state ?? "—"}
            </div>
          </div>
          <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
            <div className="text-[10px] uppercase text-zinc-500">Mode</div>
            <div className="text-xs font-mono text-zinc-100 mt-0.5">
              {currentStatus?.mode ?? "—"}
            </div>
          </div>
          <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
            <div className="text-[10px] uppercase text-zinc-500">Running</div>
            <div className="text-xs font-mono text-zinc-100 mt-0.5">
              {String(currentStatus?.running ?? false)}
            </div>
          </div>
          <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
            <div className="text-[10px] uppercase text-zinc-500 flex items-center gap-1">
              <Clock className="w-3 h-3" /> Duration
            </div>
            <div className="text-xs font-mono text-zinc-100 mt-0.5">
              {currentStatus?.duration_seconds !== null &&
              currentStatus?.duration_seconds !== undefined
                ? `${currentStatus.duration_seconds.toFixed(2)}s`
                : "—"}
            </div>
          </div>
          <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
            <div className="text-[10px] uppercase text-zinc-500">
              Started At
            </div>
            <div className="text-[11px] font-mono text-zinc-300 mt-0.5 truncate">
              {currentStatus?.started_at
                ? new Date(currentStatus.started_at).toLocaleTimeString()
                : "—"}
            </div>
          </div>
          <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-2.5">
            <div className="text-[10px] uppercase text-zinc-500">
              Finished At
            </div>
            <div className="text-[11px] font-mono text-zinc-300 mt-0.5 truncate">
              {currentStatus?.finished_at
                ? new Date(currentStatus.finished_at).toLocaleTimeString()
                : "—"}
            </div>
          </div>
        </div>

        {currentStatus?.params &&
          Object.keys(currentStatus.params).length > 0 && (
            <JsonViewer
              data={currentStatus.params}
              title="run_params"
              maxHeight="max-h-36"
            />
          )}

        {currentStatus?.error && (
          <div className="rounded-lg border border-rose-500/40 bg-rose-950/30 p-3 text-xs font-mono text-rose-200">
            <div className="font-semibold text-rose-300 mb-1 flex items-center gap-1.5">
              <Terminal className="w-3.5 h-3.5" /> Error
            </div>
            {currentStatus.error}
          </div>
        )}

        <AgentResultInspector
          result={explicitResult?.result ?? currentStatus?.result}
        />
      </div>
    </div>
  );
}
