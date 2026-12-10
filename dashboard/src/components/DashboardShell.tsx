"use client";

import React, { useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  Bot,
  Cpu,
  Database,
  Globe,
  Hand,
  LayoutDashboard,
  RefreshCw,
  Server,
  Settings2,
  Square,
  Wifi,
  WifiOff,
  Zap,
} from "lucide-react";
import { useUltron } from "./UltronProvider";

const NAV_ITEMS = [
  { href: "/", label: "Command Center", icon: LayoutDashboard },
  { href: "/agent", label: "Agent Runs", icon: Bot },
  { href: "/browser", label: "Remote Browser", icon: Globe },
  { href: "/database", label: "Database Explorer", icon: Database },
  { href: "/system", label: "System & Config", icon: Server },
];

export function StateBadge({ state }: { state?: string | null }) {
  const s = (state || "unknown").toLowerCase();
  const styles: Record<string, string> = {
    running: "border-cyan-500/40 bg-cyan-500/15 text-cyan-300",
    stopping: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    completed: "border-emerald-500/40 bg-emerald-500/15 text-emerald-300",
    cancelled: "border-amber-500/40 bg-amber-500/15 text-amber-300",
    failed: "border-rose-500/40 bg-rose-500/15 text-rose-300",
    idle: "border-zinc-700 bg-zinc-800/80 text-zinc-300",
  };
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full border text-[11px] font-mono uppercase tracking-wider ${
        styles[s] || styles.idle
      }`}
    >
      <span
        className={`w-1.5 h-1.5 rounded-full ${
          s === "running"
            ? "bg-cyan-400 animate-pulse"
            : s === "completed"
            ? "bg-emerald-400"
            : s === "failed"
            ? "bg-rose-400"
            : s === "cancelled" || s === "stopping"
            ? "bg-amber-400"
            : "bg-zinc-500"
        }`}
      />
      {s}
    </span>
  );
}

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const {
    apiUrl,
    updateApiUrl,
    connected,
    lastError,
    pollMs,
    setPollMs,
    systemStatus,
    queueStatus,
    refreshAll,
    stopAgent,
    takeoverBrowser,
    flushQueue,
  } = useUltron();

  const [editingUrl, setEditingUrl] = useState(false);
  const [draftUrl, setDraftUrl] = useState(apiUrl);

  const agentRunning = systemStatus?.agent?.running ?? false;
  const browserRunning = systemStatus?.browser?.running ?? false;
  const pendingQueue = queueStatus?.pending ?? 0;

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-zinc-950 text-zinc-100">
      {/* Sidebar */}
      <aside className="lg:w-64 shrink-0 border-b lg:border-b-0 lg:border-r border-zinc-800/90 bg-zinc-950/95 flex flex-col">
        <div className="px-4 py-4 border-b border-zinc-800/80 flex items-center justify-between lg:justify-start gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-cyan-500 to-blue-600 flex items-center justify-center shadow-lg shadow-cyan-500/20">
              <Cpu className="w-4 h-4 text-white" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight text-white">
                ULTRON
              </div>
              <div className="text-[10px] font-mono uppercase tracking-widest text-zinc-500">
                Mission Control
              </div>
            </div>
          </div>
          <div className="lg:hidden flex items-center gap-2">
            <StateBadge state={systemStatus?.agent?.state} />
          </div>
        </div>

        <nav className="p-2.5 flex lg:flex-col gap-1 overflow-x-auto">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname.startsWith(item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium whitespace-nowrap transition-colors ${
                  active
                    ? "bg-zinc-800/90 text-white border border-zinc-700/80"
                    : "text-zinc-400 hover:text-zinc-100 hover:bg-zinc-900 border border-transparent"
                }`}
              >
                <Icon
                  className={`w-4 h-4 ${
                    active ? "text-cyan-400" : "text-zinc-500"
                  }`}
                />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>

        {/* Live Telemetry Sidebar Card */}
        <div className="hidden lg:flex flex-col gap-2.5 mt-auto p-3 border-t border-zinc-800/80 text-xs">
          <div className="rounded-lg border border-zinc-800/80 bg-zinc-900/50 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-zinc-400">Agent</span>
              <StateBadge state={systemStatus?.agent?.state} />
            </div>
            <div className="flex items-center justify-between">
              <span className="text-zinc-400">Browser</span>
              <span
                className={`font-mono text-[11px] ${
                  browserRunning ? "text-emerald-400" : "text-zinc-500"
                }`}
              >
                {browserRunning
                  ? systemStatus?.browser?.headless
                    ? "HEADLESS ON"
                    : "HEADED ON"
                  : "STOPPED"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-zinc-400">Jobs / Apps</span>
              <span className="font-mono text-zinc-200">
                {systemStatus?.database?.jobs ?? "—"} /{" "}
                {systemStatus?.database?.applications ?? "—"}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-zinc-400">Write Queue</span>
              <span
                className={`font-mono ${
                  pendingQueue > 0 ? "text-amber-400" : "text-zinc-400"
                }`}
              >
                {pendingQueue} pending
              </span>
            </div>
          </div>
          {pendingQueue > 0 && (
            <button
              type="button"
              onClick={() => void flushQueue()}
              className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 text-xs font-medium cursor-pointer"
            >
              <Zap className="w-3.5 h-3.5" />
              Flush {pendingQueue} Queued Writes
            </button>
          )}
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Bar */}
        <header className="sticky top-0 z-20 border-b border-zinc-800/90 bg-zinc-950/90 backdrop-blur px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 flex-wrap">
            <div
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-mono ${
                connected
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-rose-500/40 bg-rose-500/15 text-rose-300"
              }`}
              title={lastError || "Connected to Ultron API"}
            >
              {connected ? (
                <Wifi className="w-3.5 h-3.5" />
              ) : (
                <WifiOff className="w-3.5 h-3.5" />
              )}
              <span>{connected ? "API ONLINE" : "OFFLINE"}</span>
            </div>

            {editingUrl ? (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  updateApiUrl(draftUrl);
                  setEditingUrl(false);
                }}
                className="flex items-center gap-1.5"
              >
                <input
                  value={draftUrl}
                  onChange={(e) => setDraftUrl(e.target.value)}
                  placeholder="http://127.0.0.1:8000"
                  className="px-2.5 py-1 rounded-md bg-zinc-900 border border-zinc-700 text-xs font-mono text-zinc-100 w-56 focus:outline-none focus:border-cyan-500"
                />
                <button
                  type="submit"
                  className="px-2.5 py-1 rounded-md bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white cursor-pointer"
                >
                  Save
                </button>
                <button
                  type="button"
                  onClick={() => setEditingUrl(false)}
                  className="px-2 py-1 rounded-md bg-zinc-800 hover:bg-zinc-700 text-xs text-zinc-300 cursor-pointer"
                >
                  Cancel
                </button>
              </form>
            ) : (
              <button
                type="button"
                onClick={() => {
                  setDraftUrl(apiUrl);
                  setEditingUrl(true);
                }}
                className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-zinc-800 bg-zinc-900/70 hover:bg-zinc-800 text-xs font-mono text-zinc-300 cursor-pointer"
                title="Change Backend API URL"
              >
                <Settings2 className="w-3.5 h-3.5 text-zinc-400" />
                <span>{apiUrl}</span>
              </button>
            )}

            {systemStatus?.uptime_seconds !== undefined && (
              <span className="hidden sm:inline-flex items-center gap-1 text-xs font-mono text-zinc-500">
                <Activity className="w-3.5 h-3.5" />
                uptime {Math.floor(systemStatus.uptime_seconds)}s
              </span>
            )}
          </div>

          <div className="flex items-center gap-2 flex-wrap">
            {agentRunning && (
              <>
                <button
                  type="button"
                  onClick={() => void takeoverBrowser()}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 text-xs font-medium cursor-pointer"
                  title="Stop agent and keep browser open for manual takeover"
                >
                  <Hand className="w-3.5 h-3.5" />
                  Takeover Browser
                </button>
                <button
                  type="button"
                  onClick={() => void stopAgent(false)}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md bg-rose-500/15 border border-rose-500/40 text-rose-300 hover:bg-rose-500/25 text-xs font-medium cursor-pointer"
                >
                  <Square className="w-3.5 h-3.5" />
                  Stop Agent
                </button>
              </>
            )}

            <select
              value={pollMs}
              onChange={(e) => setPollMs(Number(e.target.value))}
              aria-label="Polling interval"
              className="px-2 py-1.5 rounded-md border border-zinc-800 bg-zinc-900 text-xs font-mono text-zinc-300 focus:outline-none focus:border-cyan-500"
            >
              <option value={1000}>Poll: 1s</option>
              <option value={2500}>Poll: 2.5s</option>
              <option value={5000}>Poll: 5s</option>
              <option value={10000}>Poll: 10s</option>
              <option value={0}>Poll: Off</option>
            </select>

            <button
              type="button"
              onClick={() => void refreshAll()}
              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-xs text-zinc-200 cursor-pointer"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Sync
            </button>
          </div>
        </header>

        {!connected && lastError && (
          <div className="bg-rose-950/50 border-b border-rose-500/30 px-4 py-2 text-xs text-rose-200 flex items-center justify-between gap-3">
            <span>
              Cannot reach Ultron backend at{" "}
              <code className="font-mono text-rose-100">{apiUrl}</code>:{" "}
              {lastError}. Start it with{" "}
              <code className="font-mono bg-rose-900/50 px-1.5 py-0.5 rounded">
                uv run uvicorn ultron.backend.app:app --host 127.0.0.1 --port 8000
              </code>
            </span>
          </div>
        )}

        <main className="flex-1 p-4 md:p-6 max-w-[1600px] w-full mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
