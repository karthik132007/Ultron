"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Camera,
  Code2,
  Crosshair,
  Eye,
  Globe,
  Hand,
  Keyboard,
  Layers,
  MousePointerClick,
  Pause,
  Play,
  Plus,
  Power,
  Radio,
  RefreshCw,
  RotateCw,
  Search,
  Send,
  ShieldCheck,
  Terminal,
  Wrench,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import type {
  BrowserElement,
  BrowserSnapshot,
  BrowserStatus,
  BrowserTab,
  BrowserToolSpec,
} from "@/lib/types";
import { useUltron } from "@/components/UltronProvider";
import { JsonViewer } from "@/components/JsonViewer";

type StreamMode = "ws" | "mjpeg" | "manual";

export default function RemoteBrowserPage() {
  const { systemStatus, logAction, refreshAll, takeoverBrowser } = useUltron();
  const agentRunning = systemStatus?.agent?.running ?? false;

  const [browserStatus, setBrowserStatus] = useState<BrowserStatus | null>(
    null
  );
  const [tabs, setTabs] = useState<BrowserTab[]>([]);
  const [tools, setTools] = useState<BrowserToolSpec[]>([]);
  const [snapshot, setSnapshot] = useState<BrowserSnapshot | null>(null);

  // Stream controls
  const [streamMode, setStreamMode] = useState<StreamMode>("ws");
  const [streaming, setStreaming] = useState(true);
  const [fps, setFps] = useState<number>(4);
  const [fullPage, setFullPage] = useState(false);
  const [wsConnected, setWsConnected] = useState(false);
  const [wsError, setWsError] = useState<string | null>(null);
  const [frameCount, setFrameCount] = useState(0);
  const [frameSrc, setFrameSrc] = useState<string | null>(null);
  const [imgNatural, setImgNatural] = useState<{ w: number; h: number }>({
    w: 1440,
    h: 900,
  });

  // Remote interaction controls
  const [forceMode, setForceMode] = useState(false);
  const [interactiveClick, setInteractiveClick] = useState(true);
  const [preferRefClick, setPreferRefClick] = useState(true);
  const [showOverlay, setShowOverlay] = useState(false);
  const [lastClickMarker, setLastClickMarker] = useState<{
    x: number;
    y: number;
    label: string;
  } | null>(null);

  // Navigation & remote inputs
  const [urlInput, setUrlInput] = useState("https://in.indeed.com/");
  const [newTabUrl, setNewTabUrl] = useState("");
  const [targetRef, setTargetRef] = useState("");
  const [inputText, setInputText] = useState("");
  const [inputMode, setInputMode] = useState<"fill" | "type">("type");
  const [customKey, setCustomKey] = useState("Enter");

  // Inspector panel tabs
  const [inspectorTab, setInspectorTab] = useState<
    "snapshot" | "tools" | "eval" | "info"
  >("snapshot");
  const [elementSearch, setElementSearch] = useState("");
  const [includeAria, setIncludeAria] = useState(false);
  const [includeText, setIncludeText] = useState(false);

  // Generic tool runner
  const [selectedToolName, setSelectedToolName] = useState("browser_scroll");
  const [toolArgsJson, setToolArgsJson] = useState(
    JSON.stringify({ direction: "down", amount: 500 }, null, 2)
  );
  const [useGenericActionEndpoint, setUseGenericActionEndpoint] =
    useState(false);

  // JS Eval
  const [evalExpr, setEvalExpr] = useState(
    "() => ({ title: document.title, url: location.href, scrollY: window.scrollY })"
  );

  // Output / errors
  const [actionOutput, setActionOutput] = useState<unknown>(null);
  const [feedback, setFeedback] = useState<{
    ok: boolean;
    text: string;
  } | null>(null);
  const [busy, setBusy] = useState(false);

  const imgRef = useRef<HTMLImageElement | null>(null);
  const prevObjectUrlRef = useRef<string | null>(null);

  const updateFrameUrl = useCallback((blob: Blob) => {
    const next = URL.createObjectURL(blob);
    if (prevObjectUrlRef.current) {
      URL.revokeObjectURL(prevObjectUrlRef.current);
    }
    prevObjectUrlRef.current = next;
    setFrameSrc(next);
    setFrameCount((c) => c + 1);
  }, []);

  useEffect(() => {
    return () => {
      if (prevObjectUrlRef.current) {
        URL.revokeObjectURL(prevObjectUrlRef.current);
      }
    };
  }, []);

  const loadBrowserMeta = useCallback(async () => {
    try {
      const [statusRes, toolsRes] = await Promise.all([
        api.browser.status(),
        tools.length > 0 ? Promise.resolve(tools) : api.browser.tools(),
      ]);
      setBrowserStatus(statusRes);
      setTabs(statusRes.tabs ?? []);
      if (statusRes.url) {
        setUrlInput((prev) => (prev ? prev : statusRes.url || ""));
      }
      if (tools.length === 0 && Array.isArray(toolsRes)) {
        setTools(toolsRes);
      }
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to load browser status",
      });
    }
  }, [tools]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void loadBrowserMeta();
    }, 0);
    return () => window.clearTimeout(id);
  }, [loadBrowserMeta]);

  const effectiveBrowserStatus = browserStatus ?? systemStatus?.browser ?? null;
  const effectiveTabs = tabs.length > 0 ? tabs : systemStatus?.browser?.tabs ?? [];
  const isWsLive = streamMode === "ws" && streaming && wsConnected;

  // WebSocket live stream
  useEffect(() => {
    if (streamMode !== "ws" || !streaming) {
      return;
    }

    let closed = false;
    const wsUrl = api.browser.liveWsUrl(fps, fullPage);
    const ws = new WebSocket(wsUrl);
    ws.binaryType = "blob";

    ws.onopen = () => {
      if (!closed) {
        setWsConnected(true);
        setWsError(null);
      }
    };

    ws.onmessage = (event) => {
      if (closed) return;
      if (event.data instanceof Blob) {
        updateFrameUrl(event.data);
      }
    };

    ws.onerror = () => {
      if (!closed) {
        setWsError("WebSocket stream error (check if browser is running)");
      }
    };

    ws.onclose = (ev) => {
      if (!closed) {
        setWsConnected(false);
        if (ev.reason) setWsError(`Stream closed: ${ev.reason}`);
      }
    };

    return () => {
      closed = true;
      setWsConnected(false);
      ws.close();
    };
  }, [streamMode, streaming, fps, fullPage, updateFrameUrl]);

  const fetchManualScreenshot = useCallback(async () => {
    try {
      const { blob, pageUrl } = await api.browser.fetchScreenshot(fullPage);
      updateFrameUrl(blob);
      if (pageUrl) setUrlInput(pageUrl);
      setWsError(null);
    } catch (err) {
      setWsError(err instanceof Error ? err.message : "Screenshot failed");
    }
  }, [fullPage, updateFrameUrl]);

  useEffect(() => {
    if (streamMode !== "manual") return;
    const id = window.setTimeout(() => {
      void fetchManualScreenshot();
    }, 0);
    return () => window.clearTimeout(id);
  }, [streamMode, fetchManualScreenshot]);

  const runBrowserCall = async (
    label: string,
    endpoint: string,
    fn: () => Promise<unknown>,
    refreshSnapshotAfter = false
  ) => {
    setBusy(true);
    setFeedback(null);
    try {
      const res = await fn();
      setActionOutput(res);
      logAction({
        method: "POST",
        endpoint,
        ok: true,
        summary: label,
        payload: res,
      });
      setFeedback({ ok: true, text: label });
      await Promise.all([loadBrowserMeta(), refreshAll()]);
      if (streamMode === "manual") {
        void fetchManualScreenshot();
      }
      if (refreshSnapshotAfter) {
        void handleFetchSnapshot();
      }
      return res;
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({ method: "POST", endpoint, ok: false, summary: msg });
      setFeedback({ ok: false, text: msg });
      return null;
    } finally {
      setBusy(false);
    }
  };

  const handleFetchSnapshot = useCallback(async () => {
    try {
      const res = await api.browser.snapshot({
        max_elements: 250,
        include_aria: includeAria,
        include_text: includeText,
        max_text_chars: 8000,
      });
      setSnapshot(res);
      setTabs(res.tabs ?? []);
      if (res.url) setUrlInput(res.url);
      logAction({
        method: "GET",
        endpoint: "/browser/snapshot",
        ok: true,
        summary: `${res.elements?.length ?? 0} interactive elements`,
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedback({ ok: false, text: msg });
    }
  }, [includeAria, includeText, logAction]);

  const handleFetchTabs = async () => {
    try {
      const res = await api.browser.tabs();
      setTabs(res.tabs ?? []);
      setActionOutput(res);
      logAction({
        method: "GET",
        endpoint: "/browser/tabs",
        ok: true,
        summary: `${res.tabs?.length ?? 0} tabs`,
      });
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleCanvasClick = async (e: React.MouseEvent<HTMLImageElement>) => {
    if (!interactiveClick || !imgRef.current) return;
    const rect = imgRef.current.getBoundingClientRect();
    if (!rect.width || !rect.height) return;

    const naturalW = imgRef.current.naturalWidth || imgNatural.w || 1440;
    const naturalH = imgRef.current.naturalHeight || imgNatural.h || 900;
    const x = Math.round(((e.clientX - rect.left) * naturalW) / rect.width);
    const y = Math.round(((e.clientY - rect.top) * naturalH) / rect.height);

    // Check if there is a close element in the snapshot
    let matchedEl: BrowserElement | null = null;
    if (preferRefClick && snapshot?.elements?.length) {
      let bestDist = 28;
      for (const el of snapshot.elements) {
        if (el.frame_index !== 0 || !el.in_viewport) continue;
        const d = Math.hypot(el.x - x, el.y - y);
        if (d < bestDist) {
          bestDist = d;
          matchedEl = el;
        }
      }
    }

    if (matchedEl) {
      setTargetRef(matchedEl.ref);
      setLastClickMarker({
        x: matchedEl.x,
        y: matchedEl.y,
        label: `ref ${matchedEl.ref} (${matchedEl.tag})`,
      });
      await runBrowserCall(
        `Clicked ${matchedEl.ref} (${matchedEl.name || matchedEl.tag})`,
        "/browser/click",
        () => api.browser.click({ ref: matchedEl!.ref }, forceMode)
      );
    } else {
      setLastClickMarker({ x, y, label: `coord (${x}, ${y})` });
      await runBrowserCall(
        `Clicked page at (${x}, ${y})`,
        "/browser/eval",
        () =>
          api.browser.eval(
            {
              expression: `(([px, py]) => {
                const el = document.elementFromPoint(px, py);
                if (!el) return { clicked: false, x: px, y: py };
                if (typeof el.focus === 'function') el.focus();
                if (typeof el.click === 'function') el.click();
                return {
                  clicked: true,
                  x: px,
                  y: py,
                  tag: el.tagName.toLowerCase(),
                  id: el.id || '',
                  name: el.getAttribute('name') || '',
                  text: (el.innerText || el.value || '').slice(0, 80)
                };
              })`,
              arg: [x, y],
            },
            forceMode
          )
      );
    }
  };

  const handleSendInput = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inputText) return;
    if (targetRef.trim()) {
      const ref = targetRef.trim();
      if (inputMode === "fill") {
        await runBrowserCall(
          `Filled ${ref}`,
          "/browser/fill",
          () => api.browser.fill({ ref, value: inputText }, forceMode)
        );
      } else {
        await runBrowserCall(
          `Typed into ${ref}`,
          "/browser/type",
          () => api.browser.type({ ref, text: inputText }, forceMode)
        );
      }
    } else {
      // Type into currently focused activeElement via eval
      await runBrowserCall(
        `Injected text into focused element`,
        "/browser/eval",
        () =>
          api.browser.eval(
            {
              expression: `((text) => {
                const el = document.activeElement;
                if (!el || el === document.body) {
                  return { ok: false, reason: 'No element focused. Click an input on the stream or choose a ref.' };
                }
                if ('value' in el) {
                  el.value = text;
                  el.dispatchEvent(new Event('input', { bubbles: true }));
                  el.dispatchEvent(new Event('change', { bubbles: true }));
                  return { ok: true, tag: el.tagName.toLowerCase(), value: el.value };
                }
                if (el.isContentEditable) {
                  el.textContent = text;
                  el.dispatchEvent(new Event('input', { bubbles: true }));
                  return { ok: true, tag: el.tagName.toLowerCase(), contentEditable: true };
                }
                return { ok: false, reason: 'Active element is not editable' };
              })`,
              arg: inputText,
            },
            forceMode
          )
      );
    }
  };

  const filteredElements = useMemo(() => {
    const list = snapshot?.elements ?? [];
    const q = elementSearch.trim().toLowerCase();
    if (!q) return list;
    return list.filter((el) =>
      `${el.ref} ${el.tag} ${el.role} ${el.name} ${el.placeholder} ${el.value} ${el.href}`
        .toLowerCase()
        .includes(q)
    );
  }, [snapshot?.elements, elementSearch]);

  const selectedToolSpec = useMemo(
    () => tools.find((t) => t.name === selectedToolName) || null,
    [tools, selectedToolName]
  );

  const handleSelectTool = (name: string) => {
    setSelectedToolName(name);
    const spec = tools.find((t) => t.name === name);
    if (spec?.parameters?.properties) {
      const sample: Record<string, unknown> = {};
      for (const [k, prop] of Object.entries(spec.parameters.properties)) {
        if (prop.default !== undefined) {
          sample[k] = prop.default;
        } else if (spec.parameters.required?.includes(k)) {
          sample[k] = prop.type === "integer" ? 0 : prop.type === "array" ? [] : "";
        }
      }
      setToolArgsJson(JSON.stringify(sample, null, 2));
    } else {
      setToolArgsJson("{}");
    }
  };

  return (
    <div className="space-y-5">
      {/* Header & Lifecycle Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white flex items-center gap-2">
            <Globe className="w-5 h-5 text-emerald-400" />
            Remote Browser Stream &amp; Control
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Watch the agent&apos;s Chromium session live via WebSocket or MJPEG,
            click directly on the canvas, inspect DOM refs, and execute any
            browser tool.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 text-xs text-zinc-300 cursor-pointer">
            <input
              type="checkbox"
              checked={forceMode}
              onChange={(e) => setForceMode(e.target.checked)}
              className="rounded border-zinc-700"
            />
            <span>Force (override agent lock)</span>
          </label>

          {agentRunning && (
            <button
              type="button"
              onClick={() => void takeoverBrowser()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 text-xs font-medium cursor-pointer"
            >
              <Hand className="w-3.5 h-3.5" />
              Takeover
            </button>
          )}

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runBrowserCall("Started browser", "/browser/start", () =>
                api.browser.start()
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
          >
            <Power className="w-3.5 h-3.5" />
            Start
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runBrowserCall(
                "Restarted browser",
                "/browser/restart",
                () => api.browser.restart(forceMode)
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-700 bg-zinc-800 hover:bg-zinc-700 disabled:opacity-40 text-xs text-zinc-200 cursor-pointer"
          >
            <RotateCw className="w-3.5 h-3.5" />
            Restart
          </button>

          <button
            type="button"
            disabled={busy}
            onClick={() =>
              void runBrowserCall("Stopped browser", "/browser/stop", () =>
                api.browser.stop(forceMode)
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-500/15 border border-rose-500/40 text-rose-300 hover:bg-rose-500/25 disabled:opacity-40 text-xs font-medium cursor-pointer"
          >
            Stop
          </button>
        </div>
      </div>

      {agentRunning && !forceMode && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-950/30 px-3.5 py-2 text-xs text-amber-200 flex items-center justify-between gap-2">
          <span>
            Agent is currently running — mutating browser actions are guarded
            (HTTP 409) unless you click <strong>Takeover</strong> or enable{" "}
            <strong>Force</strong>.
          </span>
        </div>
      )}

      {feedback && (
        <div
          className={`rounded-lg border px-3.5 py-2 text-xs flex items-center justify-between gap-2 ${
            feedback.ok
              ? "border-emerald-500/30 bg-emerald-950/30 text-emerald-300"
              : "border-rose-500/40 bg-rose-950/40 text-rose-300"
          }`}
        >
          <span>{feedback.text}</span>
          <button
            type="button"
            onClick={() => setFeedback(null)}
            className="text-zinc-400 hover:text-white cursor-pointer"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Main Split: Stream + Controls (left) | Snapshot & Tools (right) */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Left: Live Browser Viewport */}
        <div className="xl:col-span-8 space-y-3">
          {/* Navigation & Tabs Bar */}
          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-3 space-y-2.5">
            {/* Tabs Strip */}
            <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
              <button
                type="button"
                onClick={() => void handleFetchTabs()}
                className="shrink-0 inline-flex items-center gap-1 px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-[11px] font-mono text-zinc-300 cursor-pointer"
                title="Refresh tabs (GET /browser/tabs)"
              >
                <Layers className="w-3 h-3" />
                Tabs ({effectiveTabs.length})
              </button>

              {effectiveTabs.map((tab) => (
                <div
                  key={tab.index}
                  className={`shrink-0 inline-flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] ${
                    tab.active
                      ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                      : "border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200"
                  }`}
                >
                  <button
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        `Switched to tab #${tab.index}`,
                        "/browser/actions/browser_tabs",
                        () =>
                          api.browser.actionByName(
                            "browser_tabs",
                            { action: "switch", index: tab.index },
                            forceMode
                          ),
                        true
                      )
                    }
                    className="max-w-[160px] truncate cursor-pointer"
                    title={tab.url}
                  >
                    [{tab.index}] {tab.title || tab.url || "Tab"}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        `Closed tab #${tab.index}`,
                        "/browser/actions/browser_tabs",
                        () =>
                          api.browser.actionByName(
                            "browser_tabs",
                            { action: "close", index: tab.index },
                            forceMode
                          ),
                        true
                      )
                    }
                    className="text-zinc-500 hover:text-rose-400 cursor-pointer"
                    title="Close tab"
                  >
                    <X className="w-3 h-3" />
                  </button>
                </div>
              ))}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void runBrowserCall(
                    `Opened new tab`,
                    "/browser/actions/browser_tabs",
                    () =>
                      api.browser.actionByName(
                        "browser_tabs",
                        {
                          action: "new",
                          ...(newTabUrl.trim() ? { url: newTabUrl.trim() } : {}),
                        },
                        forceMode
                      ),
                    true
                  );
                  setNewTabUrl("");
                }}
                className="shrink-0 flex items-center gap-1 ml-auto"
              >
                <input
                  value={newTabUrl}
                  onChange={(e) => setNewTabUrl(e.target.value)}
                  placeholder="New tab URL..."
                  className="w-32 px-2 py-1 rounded bg-zinc-950 border border-zinc-800 text-[11px] font-mono text-zinc-200 focus:outline-none focus:border-cyan-500"
                />
                <button
                  type="submit"
                  className="p-1 rounded bg-zinc-800 hover:bg-zinc-700 text-zinc-200 cursor-pointer"
                  title="New Tab"
                >
                  <Plus className="w-3.5 h-3.5" />
                </button>
              </form>
            </div>

            {/* URL Bar */}
            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!urlInput.trim()) return;
                void runBrowserCall(
                  `Navigated to ${urlInput.trim()}`,
                  "/browser/open",
                  () => api.browser.open({ url: urlInput.trim() }, forceMode),
                  true
                );
              }}
              className="flex items-center gap-2"
            >
              <button
                type="button"
                onClick={() =>
                  void runBrowserCall(
                    "Back",
                    "/browser/actions/browser_back",
                    () =>
                      api.browser.actionByName("browser_back", {}, forceMode),
                    true
                  )
                }
                className="p-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-zinc-300 cursor-pointer"
                title="Back"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() =>
                  void runBrowserCall(
                    "Forward",
                    "/browser/actions/browser_forward",
                    () =>
                      api.browser.actionByName(
                        "browser_forward",
                        {},
                        forceMode
                      ),
                    true
                  )
                }
                className="p-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-zinc-300 cursor-pointer"
                title="Forward"
              >
                <ArrowRight className="w-4 h-4" />
              </button>
              <button
                type="button"
                onClick={() =>
                  void runBrowserCall(
                    "Reloaded page",
                    "/browser/actions/browser_reload",
                    () =>
                      api.browser.actionByName("browser_reload", {}, forceMode),
                    true
                  )
                }
                className="p-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-zinc-300 cursor-pointer"
                title="Reload"
              >
                <RefreshCw className="w-4 h-4" />
              </button>

              <input
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                placeholder="https://in.indeed.com/"
                className="flex-1 px-3 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 focus:outline-none focus:border-cyan-500"
              />
              <button
                type="submit"
                disabled={busy}
                className="px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
              >
                Open
              </button>
            </form>

            {/* Stream Settings Bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs pt-1 border-t border-zinc-800/70">
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-lg border border-zinc-800 bg-zinc-950 p-0.5">
                  {(
                    [
                      ["ws", "WebSocket (/live)"],
                      ["mjpeg", "MJPEG (/stream)"],
                      ["manual", "PNG (/screenshot)"],
                    ] as const
                  ).map(([mode, label]) => (
                    <button
                      key={mode}
                      type="button"
                      onClick={() => setStreamMode(mode)}
                      className={`px-2.5 py-1 rounded-md text-[11px] font-mono cursor-pointer transition-colors ${
                        streamMode === mode
                          ? "bg-zinc-800 text-cyan-300"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>

                {streamMode !== "manual" ? (
                  <button
                    type="button"
                    onClick={() => setStreaming((s) => !s)}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-md border text-[11px] font-mono cursor-pointer ${
                      streaming
                        ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                        : "border-zinc-700 bg-zinc-800 text-zinc-300"
                    }`}
                  >
                    {streaming ? (
                      <>
                        <Pause className="w-3 h-3" /> Pause
                      </>
                    ) : (
                      <>
                        <Play className="w-3 h-3" /> Resume
                      </>
                    )}
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => void fetchManualScreenshot()}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-zinc-700 bg-zinc-800 text-[11px] font-mono text-zinc-200 cursor-pointer"
                  >
                    <RefreshCw className="w-3 h-3" /> Capture PNG
                  </button>
                )}

                <label className="inline-flex items-center gap-1.5 text-[11px] font-mono text-zinc-400">
                  FPS:
                  <select
                    value={fps}
                    onChange={(e) => setFps(Number(e.target.value))}
                    className="px-1.5 py-0.5 rounded bg-zinc-950 border border-zinc-800 text-zinc-200"
                  >
                    {[0.5, 1, 2, 4, 6, 10, 15].map((v) => (
                      <option key={v} value={v}>
                        {v}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="inline-flex items-center gap-1 text-[11px] text-zinc-400 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={fullPage}
                    onChange={(e) => setFullPage(e.target.checked)}
                  />
                  Full page
                </label>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setInteractiveClick((v) => !v)}
                  className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-[11px] cursor-pointer ${
                    interactiveClick
                      ? "border-cyan-500/40 bg-cyan-500/15 text-cyan-300"
                      : "border-zinc-800 bg-zinc-950 text-zinc-500"
                  }`}
                  title="Click directly on stream to interact"
                >
                  <MousePointerClick className="w-3 h-3" />
                  Click-to-Control
                </button>

                {interactiveClick && (
                  <button
                    type="button"
                    onClick={() => setPreferRefClick((v) => !v)}
                    className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-[11px] cursor-pointer ${
                      preferRefClick
                        ? "border-blue-500/40 bg-blue-500/15 text-blue-300"
                        : "border-zinc-800 bg-zinc-950 text-zinc-400"
                    }`}
                    title="When snapshot is loaded, snap canvas clicks to nearby element refs"
                  >
                    {preferRefClick ? "Snap to Ref" : "Raw Coords"}
                  </button>
                )}

                <button
                  type="button"
                  onClick={() => {
                    if (!snapshot && !showOverlay) {
                      void handleFetchSnapshot();
                    }
                    setShowOverlay((v) => !v);
                  }}
                  className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-[11px] cursor-pointer ${
                    showOverlay
                      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
                      : "border-zinc-800 bg-zinc-950 text-zinc-400"
                  }`}
                >
                  <Crosshair className="w-3 h-3" />
                  Ref Overlay
                </button>

                <button
                  type="button"
                  onClick={() =>
                    void runBrowserCall(
                      "Saved screenshot on server",
                      "/browser/screenshot (POST)",
                      () => api.browser.saveScreenshot({ full_page: fullPage }, forceMode)
                    )
                  }
                  className="inline-flex items-center gap-1 px-2 py-1 rounded border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-[11px] text-zinc-300 cursor-pointer"
                  title="Save screenshot file on server (POST /browser/screenshot)"
                >
                  <Camera className="w-3 h-3" />
                  Save PNG
                </button>
              </div>
            </div>
          </div>

          {/* Live Video / Canvas Viewport */}
          <div className="rounded-xl border border-zinc-800 bg-black overflow-hidden">
            <div className="px-3 py-1.5 border-b border-zinc-800/80 bg-zinc-900/70 flex items-center justify-between text-[11px] font-mono text-zinc-400">
              <div className="flex items-center gap-2 truncate">
                <Radio
                  className={`w-3.5 h-3.5 ${
                    isWsLive || (streamMode === "mjpeg" && streaming)
                      ? "text-emerald-400 animate-pulse"
                      : "text-zinc-500"
                  }`}
                />
                <span>
                  {streamMode === "ws"
                    ? isWsLive
                      ? `WS LIVE · ${frameCount} frames`
                      : wsError || "WS disconnected"
                    : streamMode === "mjpeg"
                    ? streaming
                      ? "MJPEG STREAM"
                      : "MJPEG PAUSED"
                    : "MANUAL PNG"}
                </span>
                <span className="text-zinc-600">|</span>
                <span>
                  {imgNatural.w}×{imgNatural.h}
                </span>
              </div>
              {lastClickMarker && (
                <span className="text-cyan-400 truncate">
                  Last click: {lastClickMarker.label}
                </span>
              )}
            </div>

            <div className="relative w-full bg-zinc-950 min-h-[360px] flex items-center justify-center">
              {streamMode === "mjpeg" && streaming ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  ref={imgRef}
                  src={api.browser.streamUrl(fps, fullPage)}
                  alt="MJPEG browser stream"
                  onClick={handleCanvasClick}
                  onLoad={(e) => {
                    const el = e.currentTarget;
                    if (el.naturalWidth && el.naturalHeight) {
                      setImgNatural({ w: el.naturalWidth, h: el.naturalHeight });
                    }
                  }}
                  className={`w-full h-auto block select-none ${
                    interactiveClick ? "cursor-crosshair" : "cursor-default"
                  }`}
                />
              ) : frameSrc ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img
                  ref={imgRef}
                  src={frameSrc}
                  alt="Browser live feed"
                  onClick={handleCanvasClick}
                  onLoad={(e) => {
                    const el = e.currentTarget;
                    if (el.naturalWidth && el.naturalHeight) {
                      setImgNatural({ w: el.naturalWidth, h: el.naturalHeight });
                    }
                  }}
                  className={`w-full h-auto block select-none ${
                    interactiveClick ? "cursor-crosshair" : "cursor-default"
                  }`}
                />
              ) : (
                <div className="py-24 px-6 text-center space-y-2">
                  <Globe className="w-10 h-10 text-zinc-700 mx-auto" />
                  <p className="text-xs text-zinc-500">
                    {wsError ||
                      (effectiveBrowserStatus?.running
                        ? "Waiting for first frame..."
                        : "Browser is stopped. Click Start above to launch Chromium.")}
                  </p>
                </div>
              )}

              {/* Snapshot Element Overlay */}
              {showOverlay && snapshot?.elements && frameSrc && (
                <div className="pointer-events-none absolute inset-0">
                  {snapshot.elements
                    .filter((el) => el.frame_index === 0 && el.in_viewport)
                    .slice(0, 120)
                    .map((el) => {
                      const leftPct = (el.x / imgNatural.w) * 100;
                      const topPct = (el.y / imgNatural.h) * 100;
                      if (
                        leftPct < 0 ||
                        leftPct > 100 ||
                        topPct < 0 ||
                        topPct > 100
                      ) {
                        return null;
                      }
                      return (
                        <button
                          key={el.ref}
                          type="button"
                          onClick={(ev) => {
                            ev.stopPropagation();
                            setTargetRef(el.ref);
                            void runBrowserCall(
                              `Clicked overlay ref ${el.ref}`,
                              "/browser/click",
                              () => api.browser.click({ ref: el.ref }, forceMode)
                            );
                          }}
                          style={{
                            left: `${leftPct}%`,
                            top: `${topPct}%`,
                          }}
                          title={`${el.ref} [${el.tag}] ${el.name}`}
                          className="pointer-events-auto -translate-x-1/2 -translate-y-1/2 absolute px-1 py-0.5 rounded bg-cyan-500/85 hover:bg-amber-400 text-zinc-950 font-mono text-[9px] font-bold shadow cursor-pointer"
                        >
                          {el.ref}
                        </button>
                      );
                    })}
                </div>
              )}

              {/* Last click indicator */}
              {lastClickMarker && frameSrc && (
                <div
                  style={{
                    left: `${(lastClickMarker.x / imgNatural.w) * 100}%`,
                    top: `${(lastClickMarker.y / imgNatural.h) * 100}%`,
                  }}
                  className="pointer-events-none absolute -translate-x-1/2 -translate-y-1/2 w-4 h-4 rounded-full border-2 border-amber-400 bg-amber-400/20"
                />
              )}
            </div>
          </div>

          {/* Remote Keyboard, Input & Scroll Deck */}
          <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-3 space-y-3">
            <form
              onSubmit={handleSendInput}
              className="flex flex-wrap items-center gap-2"
            >
              <div className="flex items-center gap-1.5">
                <Keyboard className="w-4 h-4 text-cyan-400 shrink-0" />
                <input
                  value={targetRef}
                  onChange={(e) => setTargetRef(e.target.value)}
                  placeholder="ref (optional)"
                  className="w-28 px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-200 placeholder:text-zinc-600 focus:outline-none focus:border-cyan-500"
                />
              </div>

              <select
                value={inputMode}
                onChange={(e) =>
                  setInputMode(e.target.value as "fill" | "type")
                }
                className="px-2 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-300"
              >
                <option value="type">Type</option>
                <option value="fill">Fill</option>
              </select>

              <input
                value={inputText}
                onChange={(e) => setInputText(e.target.value)}
                placeholder={
                  targetRef
                    ? `Value for ${targetRef}...`
                    : "Type into focused element (click stream first or set ref)..."
                }
                className="flex-1 min-w-[200px] px-3 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-cyan-500"
              />

              <button
                type="submit"
                disabled={busy || !inputText}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
              >
                <Send className="w-3.5 h-3.5" />
                Send Text
              </button>
            </form>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-zinc-800/70">
              {/* Keys */}
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] font-mono text-zinc-500 mr-1">
                  KEYS:
                </span>
                {["Enter", "Tab", "Escape", "Backspace", "PageDown", "PageUp"].map(
                  (k) => (
                    <button
                      key={k}
                      type="button"
                      onClick={() =>
                        void runBrowserCall(
                          `Pressed ${k}`,
                          "/browser/press",
                          () =>
                            api.browser.press(
                              {
                                key: k,
                                ...(targetRef.trim()
                                  ? { ref: targetRef.trim() }
                                  : {}),
                              },
                              forceMode
                            )
                        )
                      }
                      className="px-2 py-1 rounded border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-[11px] font-mono text-zinc-300 cursor-pointer"
                    >
                      {k}
                    </button>
                  )
                )}
                <div className="flex items-center gap-1 ml-1">
                  <input
                    value={customKey}
                    onChange={(e) => setCustomKey(e.target.value)}
                    className="w-24 px-2 py-1 rounded bg-zinc-950 border border-zinc-800 text-[11px] font-mono text-zinc-200"
                    placeholder="Control+A"
                  />
                  <button
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        `Pressed ${customKey}`,
                        "/browser/press",
                        () => api.browser.press({ key: customKey }, forceMode)
                      )
                    }
                    className="px-2 py-1 rounded bg-zinc-800 hover:bg-zinc-700 text-[11px] text-zinc-200 cursor-pointer"
                  >
                    Press
                  </button>
                </div>
              </div>

              {/* Scroll */}
              <div className="flex items-center gap-1">
                <span className="text-[11px] font-mono text-zinc-500 mr-1">
                  SCROLL:
                </span>
                {(
                  [
                    ["top", "Top", null],
                    ["up", "Up", ArrowUp],
                    ["down", "Down", ArrowDown],
                    ["bottom", "Bottom", null],
                  ] as const
                ).map(([dir, label, Icon]) => (
                  <button
                    key={dir}
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        `Scrolled ${dir}`,
                        "/browser/actions/browser_scroll",
                        () =>
                          api.browser.actionByName(
                            "browser_scroll",
                            { direction: dir, amount: 600 },
                            forceMode
                          )
                      )
                    }
                    className="inline-flex items-center gap-1 px-2 py-1 rounded border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-[11px] font-mono text-zinc-300 cursor-pointer"
                  >
                    {Icon && <Icon className="w-3 h-3" />}
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </div>

        {/* Right: Inspector (Snapshot, All 26 Tools, Eval, Status) */}
        <div className="xl:col-span-4 rounded-xl border border-zinc-800/90 bg-zinc-900/40 flex flex-col overflow-hidden max-h-[920px]">
          <div className="flex border-b border-zinc-800 bg-zinc-900/80">
            {(
              [
                ["snapshot", "Snapshot", Eye],
                ["tools", `Tools (${tools.length})`, Wrench],
                ["eval", "JS Eval", Code2],
                ["info", "Status", ShieldCheck],
              ] as const
            ).map(([tab, label, Icon]) => (
              <button
                key={tab}
                type="button"
                onClick={() => setInspectorTab(tab)}
                className={`flex-1 flex items-center justify-center gap-1.5 px-2 py-2.5 text-xs font-medium border-b-2 transition-colors cursor-pointer ${
                  inspectorTab === tab
                    ? "border-cyan-400 text-white bg-zinc-950/60"
                    : "border-transparent text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                <span>{label}</span>
              </button>
            ))}
          </div>

          <div className="p-3.5 flex-1 overflow-auto space-y-3">
            {inspectorTab === "snapshot" && (
              <div className="space-y-3">
                <div className="flex items-center gap-2 flex-wrap">
                  <button
                    type="button"
                    onClick={() => void handleFetchSnapshot()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    Capture Snapshot
                  </button>
                  <label className="inline-flex items-center gap-1 text-[11px] text-zinc-400 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={includeAria}
                      onChange={(e) => setIncludeAria(e.target.checked)}
                    />
                    ARIA
                  </label>
                  <label className="inline-flex items-center gap-1 text-[11px] text-zinc-400 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={includeText}
                      onChange={(e) => setIncludeText(e.target.checked)}
                    />
                    Text
                  </label>
                </div>

                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-2.5 top-2.5" />
                  <input
                    value={elementSearch}
                    onChange={(e) => setElementSearch(e.target.value)}
                    placeholder="Filter refs, tags, names, href..."
                    className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-600 focus:outline-none focus:border-cyan-500"
                  />
                </div>

                {snapshot ? (
                  <div className="space-y-2">
                    <div className="text-[11px] font-mono text-zinc-400">
                      {filteredElements.length} / {snapshot.elements.length}{" "}
                      elements {snapshot.truncated ? "(truncated)" : ""}
                    </div>
                    <div className="space-y-1.5 max-h-[520px] overflow-auto pr-1">
                      {filteredElements.map((el) => (
                        <div
                          key={el.ref}
                          className={`rounded-lg border p-2 text-xs space-y-1.5 ${
                            targetRef === el.ref
                              ? "border-cyan-500/50 bg-cyan-950/20"
                              : "border-zinc-800 bg-zinc-950/70"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 min-w-0">
                              <span className="px-1.5 py-0.5 rounded bg-cyan-500/15 text-cyan-300 font-mono text-[10px] font-semibold">
                                {el.ref}
                              </span>
                              <span className="font-mono text-[11px] text-zinc-300">
                                {el.tag}
                                {el.type ? `[${el.type}]` : ""}
                              </span>
                              {!el.in_viewport && (
                                <span className="text-[10px] text-zinc-500">
                                  offscreen
                                </span>
                              )}
                            </div>
                            <div className="flex items-center gap-1 shrink-0">
                              <button
                                type="button"
                                onClick={() => {
                                  setTargetRef(el.ref);
                                  void runBrowserCall(
                                    `Clicked ${el.ref}`,
                                    "/browser/click",
                                    () =>
                                      api.browser.click(
                                        { ref: el.ref },
                                        forceMode
                                      )
                                  );
                                }}
                                className="px-2 py-0.5 rounded bg-zinc-800 hover:bg-zinc-700 text-[10px] text-zinc-200 cursor-pointer"
                              >
                                Click
                              </button>
                              <button
                                type="button"
                                onClick={() => setTargetRef(el.ref)}
                                className="px-2 py-0.5 rounded border border-zinc-700 hover:bg-zinc-800 text-[10px] text-zinc-300 cursor-pointer"
                              >
                                Target
                              </button>
                            </div>
                          </div>
                          {el.name && (
                            <div className="text-[11px] text-zinc-200 truncate">
                              {el.name}
                            </div>
                          )}
                          {(el.value || el.placeholder || el.href) && (
                            <div className="text-[10px] font-mono text-zinc-500 truncate">
                              {el.value ? `val="${el.value}" ` : ""}
                              {el.placeholder
                                ? `ph="${el.placeholder}" `
                                : ""}
                              {el.href ? `href=${el.href}` : ""}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>

                    {snapshot.text && includeText && (
                      <JsonViewer
                        data={snapshot.text}
                        title="snapshot.text"
                        maxHeight="max-h-48"
                      />
                    )}
                  </div>
                ) : (
                  <div className="text-xs text-zinc-500 py-8 text-center">
                    Click &ldquo;Capture Snapshot&rdquo; to inspect every
                    interactive ref on the current page.
                  </div>
                )}
              </div>
            )}

            {inspectorTab === "tools" && (
              <div className="space-y-3">
                <div>
                  <label className="block text-xs text-zinc-400 mb-1">
                    Browser Tool (from GET /browser/tools)
                  </label>
                  <select
                    value={selectedToolName}
                    onChange={(e) => handleSelectTool(e.target.value)}
                    className="w-full px-2.5 py-2 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100"
                  >
                    {tools.map((t) => (
                      <option key={t.name} value={t.name}>
                        {t.name}
                      </option>
                    ))}
                  </select>
                </div>

                {selectedToolSpec && (
                  <p className="text-xs text-zinc-400 leading-relaxed">
                    {selectedToolSpec.description}
                  </p>
                )}

                <div>
                  <label className="block text-xs text-zinc-400 mb-1">
                    Arguments (JSON)
                  </label>
                  <textarea
                    rows={7}
                    value={toolArgsJson}
                    onChange={(e) => setToolArgsJson(e.target.value)}
                    className="w-full p-2.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 focus:outline-none focus:border-cyan-500"
                  />
                </div>

                <div className="flex items-center justify-between gap-2">
                  <label className="inline-flex items-center gap-1.5 text-[11px] text-zinc-400 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={useGenericActionEndpoint}
                      onChange={(e) =>
                        setUseGenericActionEndpoint(e.target.checked)
                      }
                    />
                    Use POST /browser/action
                  </label>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => {
                      let parsed: Record<string, unknown> = {};
                      try {
                        parsed = JSON.parse(toolArgsJson || "{}");
                      } catch {
                        setFeedback({
                          ok: false,
                          text: "Invalid JSON arguments",
                        });
                        return;
                      }
                      if (useGenericActionEndpoint) {
                        void runBrowserCall(
                          `Ran ${selectedToolName}`,
                          "/browser/action",
                          () =>
                            api.browser.action(
                              selectedToolName,
                              parsed,
                              forceMode
                            )
                        );
                      } else {
                        void runBrowserCall(
                          `Ran ${selectedToolName}`,
                          `/browser/actions/${selectedToolName}`,
                          () =>
                            api.browser.actionByName(
                              selectedToolName,
                              parsed,
                              forceMode
                            )
                        );
                      }
                    }}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-40 text-xs font-medium text-white cursor-pointer"
                  >
                    <Play className="w-3.5 h-3.5" />
                    Execute Tool
                  </button>
                </div>

                {actionOutput != null && (
                  <JsonViewer
                    data={actionOutput}
                    title="tool_output"
                    maxHeight="max-h-60"
                  />
                )}
              </div>
            )}

            {inspectorTab === "eval" && (
              <div className="space-y-3">
                <div className="text-xs text-zinc-400">
                  Run JavaScript inside the active tab via{" "}
                  <code className="font-mono text-zinc-300">
                    POST /browser/eval
                  </code>
                  .
                </div>
                <textarea
                  rows={6}
                  value={evalExpr}
                  onChange={(e) => setEvalExpr(e.target.value)}
                  className="w-full p-2.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 focus:outline-none focus:border-cyan-500"
                />
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void runBrowserCall(
                        "Evaluated JS expression",
                        "/browser/eval",
                        () =>
                          api.browser.eval({ expression: evalExpr }, forceMode)
                      )
                    }
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white cursor-pointer"
                  >
                    <Terminal className="w-3.5 h-3.5" />
                    Run Eval
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        "Extracted page text",
                        "/browser/actions/browser_extract_text",
                        () =>
                          api.browser.actionByName(
                            "browser_extract_text",
                            { max_chars: 12000 },
                            forceMode
                          )
                      )
                    }
                    className="px-2.5 py-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-xs text-zinc-300 cursor-pointer"
                  >
                    Extract Text
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        "Listed page links",
                        "/browser/actions/browser_links",
                        () =>
                          api.browser.actionByName(
                            "browser_links",
                            { limit: 100 },
                            forceMode
                          )
                      )
                    }
                    className="px-2.5 py-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-xs text-zinc-300 cursor-pointer"
                  >
                    Links
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void runBrowserCall(
                        "Listed downloads",
                        "/browser/actions/browser_downloads",
                        () =>
                          api.browser.actionByName(
                            "browser_downloads",
                            {},
                            forceMode
                          )
                      )
                    }
                    className="px-2.5 py-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-xs text-zinc-300 cursor-pointer"
                  >
                    Downloads
                  </button>
                </div>

                {actionOutput != null && (
                  <JsonViewer
                    data={actionOutput}
                    title="result"
                    maxHeight="max-h-72"
                  />
                )}
              </div>
            )}

            {inspectorTab === "info" && (
              <div className="space-y-3">
                <button
                  type="button"
                  onClick={() => void loadBrowserMeta()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-950 hover:bg-zinc-800 text-xs text-zinc-200 cursor-pointer"
                >
                  <RefreshCw className="w-3.5 h-3.5" />
                  Refresh /browser/status
                </button>
                <JsonViewer
                  data={effectiveBrowserStatus}
                  title="GET /browser/status"
                  maxHeight="max-h-[540px]"
                />
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
