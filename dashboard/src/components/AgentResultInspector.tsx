"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Code2,
  Globe,
  Layers,
  Terminal,
  User,
  Wrench,
} from "lucide-react";
import { JsonViewer } from "./JsonViewer";

interface MessageLike {
  type?: string;
  role?: string;
  name?: string;
  content?: unknown;
  tool_calls?: Array<{
    id?: string;
    name?: string;
    args?: unknown;
  }>;
  additional_kwargs?: Record<string, unknown>;
}

function normalizeMessage(msg: unknown): MessageLike | null {
  if (!msg || typeof msg !== "object") return null;
  const obj = msg as Record<string, unknown>;
  return {
    type: typeof obj.type === "string" ? obj.type : undefined,
    role: typeof obj.role === "string" ? obj.role : undefined,
    name: typeof obj.name === "string" ? obj.name : undefined,
    content: obj.content,
    tool_calls: Array.isArray(obj.tool_calls)
      ? (obj.tool_calls as MessageLike["tool_calls"])
      : undefined,
    additional_kwargs:
      obj.additional_kwargs && typeof obj.additional_kwargs === "object"
        ? (obj.additional_kwargs as Record<string, unknown>)
        : undefined,
  };
}

function renderContent(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .map((part) => {
        if (typeof part === "string") return part;
        if (part && typeof part === "object" && "text" in part) {
          return String((part as { text: unknown }).text);
        }
        return JSON.stringify(part);
      })
      .join("\n");
  }
  if (content == null) return "";
  return JSON.stringify(content, null, 2);
}

function MessageTimeline({ messages }: { messages: unknown[] }) {
  return (
    <div className="space-y-2.5">
      {messages.map((raw, idx) => {
        const msg = normalizeMessage(raw);
        if (!msg) {
          return (
            <div
              key={idx}
              className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-3 text-xs font-mono text-zinc-300"
            >
              {String(raw)}
            </div>
          );
        }

        const kind = (msg.type || msg.role || "message").toLowerCase();
        const isHuman = kind === "human" || kind === "user";
        const isTool = kind === "tool";
        const text = renderContent(msg.content);

        return (
          <div
            key={idx}
            className={`rounded-lg border p-3 text-xs ${
              isHuman
                ? "border-cyan-500/30 bg-cyan-950/20"
                : isTool
                ? "border-amber-500/30 bg-amber-950/15"
                : "border-zinc-800 bg-zinc-900/60"
            }`}
          >
            <div className="flex items-center justify-between gap-2 mb-1.5">
              <div className="flex items-center gap-1.5 font-medium">
                {isHuman ? (
                  <User className="w-3.5 h-3.5 text-cyan-400" />
                ) : isTool ? (
                  <Wrench className="w-3.5 h-3.5 text-amber-400" />
                ) : (
                  <Bot className="w-3.5 h-3.5 text-emerald-400" />
                )}
                <span className="uppercase tracking-wider text-[11px] text-zinc-300">
                  {kind}
                  {msg.name ? ` · ${msg.name}` : ""}
                </span>
              </div>
              <span className="text-[10px] font-mono text-zinc-500">
                #{idx + 1}
              </span>
            </div>

            {text && (
              <div className="whitespace-pre-wrap font-mono text-zinc-200 leading-relaxed max-h-60 overflow-auto">
                {text}
              </div>
            )}

            {msg.tool_calls && msg.tool_calls.length > 0 && (
              <div className="mt-2 space-y-1.5">
                {msg.tool_calls.map((tc, tIdx) => (
                  <div
                    key={tc.id || tIdx}
                    className="rounded border border-zinc-800 bg-zinc-950/90 p-2 font-mono"
                  >
                    <div className="flex items-center gap-1.5 text-cyan-300 font-medium">
                      <Terminal className="w-3 h-3" />
                      <span>{tc.name || "tool_call"}</span>
                    </div>
                    {tc.args !== undefined && (
                      <pre className="mt-1 text-[11px] text-zinc-400 overflow-x-auto">
                        {JSON.stringify(tc.args, null, 2)}
                      </pre>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function CollapsibleUnit({
  title,
  badge,
  statusOk,
  children,
}: {
  title: string;
  badge?: string;
  statusOk?: boolean;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/40 overflow-hidden">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="w-full flex items-center justify-between px-3 py-2 text-left hover:bg-zinc-900/80 transition-colors cursor-pointer"
      >
        <div className="flex items-center gap-2 min-w-0">
          {open ? (
            <ChevronDown className="w-4 h-4 text-zinc-400 shrink-0" />
          ) : (
            <ChevronRight className="w-4 h-4 text-zinc-400 shrink-0" />
          )}
          <span className="text-xs font-mono text-zinc-200 truncate">
            {title}
          </span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          {badge && (
            <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-zinc-800 text-zinc-300">
              {badge}
            </span>
          )}
          {statusOk !== undefined &&
            (statusOk ? (
              <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
            ) : (
              <AlertTriangle className="w-3.5 h-3.5 text-rose-400" />
            ))}
        </div>
      </button>
      {open && <div className="p-3 border-t border-zinc-800/80">{children}</div>}
    </div>
  );
}

export function AgentResultInspector({ result }: { result: unknown }) {
  const [showRaw, setShowRaw] = useState(false);

  if (result === null || result === undefined) {
    return (
      <div className="rounded-lg border border-dashed border-zinc-800 p-6 text-center text-xs text-zinc-500">
        No agent output payload recorded yet.
      </div>
    );
  }

  const obj =
    typeof result === "object" && !Array.isArray(result)
      ? (result as Record<string, unknown>)
      : null;

  const hasMessages = obj && Array.isArray(obj.messages);
  const isLoopResult =
    obj &&
    ("discovery" in obj || "sites" in obj || "greenhouse_jobs" in obj);

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-zinc-400 uppercase tracking-wider">
          {isLoopResult
            ? "Main Loop Execution Breakdown"
            : hasMessages
            ? "Agent Conversation & Tool Trace"
            : "Execution Payload"}
        </span>
        <button
          type="button"
          onClick={() => setShowRaw((v) => !v)}
          className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-xs text-zinc-300 transition-colors cursor-pointer"
        >
          <Code2 className="w-3.5 h-3.5" />
          {showRaw ? "Structured View" : "Raw JSON"}
        </button>
      </div>

      {showRaw ? (
        <JsonViewer data={result} maxHeight="max-h-[32rem]" title="result" />
      ) : isLoopResult && obj ? (
        <div className="space-y-3">
          {obj.discovery != null && (
            <div className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-3">
              <div className="flex items-center gap-2 text-xs font-medium text-cyan-300 mb-2">
                <Globe className="w-3.5 h-3.5" />
                Greenhouse Discovery Phase
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                {Object.entries(
                  obj.discovery as Record<string, unknown>
                ).map(([k, v]) => (
                  <div
                    key={k}
                    className="rounded border border-zinc-800/80 bg-zinc-950 px-2.5 py-1.5"
                  >
                    <div className="text-[10px] uppercase text-zinc-500">
                      {k}
                    </div>
                    <div className="text-sm font-mono text-zinc-100">
                      {String(v)}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {Array.isArray(obj.sites) && obj.sites.length > 0 && (
            <div className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                <Layers className="w-3.5 h-3.5 text-emerald-400" />
                Discovery Sites ({obj.sites.length})
              </div>
              {(obj.sites as Array<Record<string, unknown>>).map((u, i) => {
                const resp = u.response as Record<string, unknown> | undefined;
                return (
                  <CollapsibleUnit
                    key={i}
                    title={String(u.site || `Site #${i + 1}`)}
                    statusOk={!u.error}
                    badge={u.error ? "error" : "ok"}
                  >
                    <div className="space-y-2">
                      {u.error ? (
                        <div className="text-xs text-rose-400 font-mono">
                          {String(u.error)}
                        </div>
                      ) : null}
                      {u.grounding ? (
                        <JsonViewer
                          data={u.grounding}
                          title="grounding"
                          maxHeight="max-h-40"
                        />
                      ) : null}
                      {u.flush ? (
                        <JsonViewer
                          data={u.flush}
                          title="queue_flush"
                          maxHeight="max-h-40"
                        />
                      ) : null}
                      {resp && Array.isArray(resp.messages) ? (
                        <MessageTimeline messages={resp.messages} />
                      ) : resp ? (
                        <JsonViewer data={resp} title="response" />
                      ) : null}
                    </div>
                  </CollapsibleUnit>
                );
              })}
            </div>
          )}

          {Array.isArray(obj.greenhouse_jobs) &&
            obj.greenhouse_jobs.length > 0 && (
              <div className="space-y-2">
                <div className="flex items-center gap-1.5 text-xs font-medium text-zinc-300">
                  <Layers className="w-3.5 h-3.5 text-cyan-400" />
                  Greenhouse Jobs Processed ({obj.greenhouse_jobs.length})
                </div>
                {(obj.greenhouse_jobs as Array<Record<string, unknown>>).map(
                  (u, i) => {
                    const resp = u.response as
                      | Record<string, unknown>
                      | undefined;
                    return (
                      <CollapsibleUnit
                        key={i}
                        title={`Job ID #${String(u.job_id ?? i + 1)}`}
                        statusOk={!u.error}
                        badge={u.error ? "error" : "processed"}
                      >
                        <div className="space-y-2">
                          {u.error ? (
                            <div className="text-xs text-rose-400 font-mono">
                              {String(u.error)}
                            </div>
                          ) : null}
                          {u.grounding ? (
                            <JsonViewer
                              data={u.grounding}
                              title="grounding"
                              maxHeight="max-h-40"
                            />
                          ) : null}
                          {u.flush ? (
                            <JsonViewer
                              data={u.flush}
                              title="queue_flush"
                              maxHeight="max-h-40"
                            />
                          ) : null}
                          {resp && Array.isArray(resp.messages) ? (
                            <MessageTimeline messages={resp.messages} />
                          ) : resp ? (
                            <JsonViewer data={resp} title="response" />
                          ) : null}
                        </div>
                      </CollapsibleUnit>
                    );
                  }
                )}
              </div>
            )}

          {Array.isArray(obj.errors) && obj.errors.length > 0 && (
            <div className="rounded-lg border border-rose-500/30 bg-rose-950/20 p-3">
              <div className="text-xs font-medium text-rose-300 mb-2">
                Errors ({obj.errors.length})
              </div>
              <JsonViewer
                data={obj.errors}
                title="errors"
                maxHeight="max-h-48"
              />
            </div>
          )}

          {obj.final_flush != null && (
            <JsonViewer
              data={obj.final_flush}
              title="final_flush"
              maxHeight="max-h-40"
            />
          )}
        </div>
      ) : hasMessages && obj ? (
        <MessageTimeline messages={obj.messages as unknown[]} />
      ) : (
        <JsonViewer data={result} maxHeight="max-h-[32rem]" title="result" />
      )}
    </div>
  );
}
