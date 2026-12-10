import type {
  AgentPromptRequest,
  AgentResult,
  AgentRunRequest,
  AgentStatus,
  ApplicationCreate,
  ApplicationRecord,
  ApplicationUpdate,
  BrowserSnapshot,
  BrowserStatus,
  BrowserTab,
  BrowserToolSpec,
  DbStats,
  HealthResponse,
  JobCreate,
  JobRecord,
  JobUpdate,
  QueueFlushResult,
  QueueStatus,
  RootInfo,
  SystemInfo,
  SystemStatus,
} from "./types";

const STORAGE_KEY = "ultron_api_url";
export const DEFAULT_API_URL =
  process.env.NEXT_PUBLIC_ULTRON_API_URL || "http://127.0.0.1:8000";

export function getApiBaseUrl(): string {
  if (typeof window !== "undefined") {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved && saved.trim()) {
      return saved.trim().replace(/\/+$/, "");
    }
  }
  return DEFAULT_API_URL.replace(/\/+$/, "");
}

export function setApiBaseUrl(url: string): string {
  const normalized = url.trim().replace(/\/+$/, "") || DEFAULT_API_URL;
  if (typeof window !== "undefined") {
    window.localStorage.setItem(STORAGE_KEY, normalized);
  }
  return normalized;
}

export function getWsBaseUrl(): string {
  const base = getApiBaseUrl();
  if (base.startsWith("https://")) {
    return "wss://" + base.slice("https://".length);
  }
  if (base.startsWith("http://")) {
    return "ws://" + base.slice("http://".length);
  }
  return `ws://${base}`;
}

export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

function formatDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const obj = detail as Record<string, unknown>;
    if (typeof obj.error === "string") return obj.error;
    if (typeof obj.detail === "string") return obj.detail;
    try {
      return JSON.stringify(detail);
    } catch {
      return String(detail);
    }
  }
  return String(detail ?? "Request failed");
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  query?: Record<string, string | number | boolean | undefined | null>
): Promise<T> {
  const url = new URL(`${getApiBaseUrl()}${path}`);
  if (query) {
    for (const [k, v] of Object.entries(query)) {
      if (v !== undefined && v !== null && v !== "") {
        url.searchParams.set(k, String(v));
      }
    }
  }

  const headers = new Headers(options.headers);
  if (
    options.body !== undefined &&
    !(options.body instanceof FormData) &&
    !headers.has("Content-Type")
  ) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(url.toString(), {
    ...options,
    headers,
    cache: "no-store",
  });

  const contentType = response.headers.get("content-type") || "";
  let data: unknown = null;
  if (contentType.includes("application/json")) {
    data = await response.json();
  } else {
    const text = await response.text();
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }

  if (!response.ok) {
    const detail =
      data && typeof data === "object" && "detail" in data
        ? (data as { detail: unknown }).detail
        : data;
    throw new ApiError(
      formatDetail(detail) || `HTTP ${response.status}`,
      response.status,
      detail
    );
  }

  return data as T;
}

export const api = {
  // Root & Health
  getRoot: () => request<RootInfo>("/"),
  getHealth: () => request<HealthResponse>("/health"),
  postHealth: () => request<HealthResponse>("/health", { method: "POST" }),
  runLegacy: () => request<AgentStatus>("/run", { method: "POST" }),

  system: {
    health: () => request<HealthResponse>("/system/health"),
    status: () => request<SystemStatus>("/system/status"),
    info: () => request<SystemInfo>("/system/info"),
    getPreferences: () =>
      request<Record<string, unknown>>("/system/preferences"),
    patchPreferences: (updates: Record<string, unknown>) =>
      request<Record<string, unknown>>("/system/preferences", {
        method: "PATCH",
        body: JSON.stringify(updates),
      }),
  },

  agent: {
    status: () => request<AgentStatus>("/agent/status"),
    result: () => request<AgentResult>("/agent/result"),
    run: (body?: AgentRunRequest) =>
      request<AgentStatus>("/agent/run", {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      }),
    start: (body?: AgentRunRequest) =>
      request<AgentStatus>("/agent/start", {
        method: "POST",
        body: JSON.stringify(body ?? {}),
      }),
    prompt: (body: AgentPromptRequest) =>
      request<AgentStatus>("/agent/prompt", {
        method: "POST",
        body: JSON.stringify(body),
      }),
    stop: (closeBrowser = false) =>
      request<AgentStatus>(
        "/agent/stop",
        { method: "POST" },
        { close_browser: closeBrowser }
      ),
    reset: () => request<AgentStatus>("/agent/reset", { method: "POST" }),
  },

  db: {
    stats: () => request<DbStats>("/db/stats"),
    queue: () => request<QueueStatus>("/db/queue"),
    flushQueue: () =>
      request<QueueFlushResult>("/db/queue/flush", { method: "POST" }),
    jobs: {
      list: (params?: {
        status?: string;
        company?: string;
        limit?: number;
        offset?: number;
      }) => request<JobRecord[]>("/db/jobs", {}, params),
      byUrl: (url: string) =>
        request<JobRecord>("/db/jobs/by-url", {}, { url }),
      get: (jobId: number) => request<JobRecord>(`/db/jobs/${jobId}`),
      applications: (
        jobId: number,
        params?: { limit?: number; offset?: number }
      ) =>
        request<ApplicationRecord[]>(
          `/db/jobs/${jobId}/applications`,
          {},
          params
        ),
      create: (payload: JobCreate) =>
        request<{ message: string; job: JobRecord }>("/db/jobs", {
          method: "POST",
          body: JSON.stringify(payload),
        }),
      patch: (jobId: number, payload: JobUpdate) =>
        request<{ message: string; job: JobRecord }>(`/db/jobs/${jobId}`, {
          method: "PATCH",
          body: JSON.stringify(payload),
        }),
      delete: (jobId: number) =>
        request<{ message: string; job_id: number }>(`/db/jobs/${jobId}`, {
          method: "DELETE",
        }),
    },
    applications: {
      list: (params?: {
        status?: string;
        job_id?: number;
        limit?: number;
        offset?: number;
      }) => request<ApplicationRecord[]>("/db/applications", {}, params),
      get: (applicationId: number) =>
        request<ApplicationRecord>(`/db/applications/${applicationId}`),
      create: (payload: ApplicationCreate) =>
        request<{ message: string; application: ApplicationRecord }>(
          "/db/applications",
          {
            method: "POST",
            body: JSON.stringify(payload),
          }
        ),
      patch: (applicationId: number, payload: ApplicationUpdate) =>
        request<{ message: string; application: ApplicationRecord }>(
          `/db/applications/${applicationId}`,
          {
            method: "PATCH",
            body: JSON.stringify(payload),
          }
        ),
      delete: (applicationId: number) =>
        request<{ message: string; application_id: number }>(
          `/db/applications/${applicationId}`,
          { method: "DELETE" }
        ),
    },
  },

  browser: {
    status: () => request<BrowserStatus>("/browser/status"),
    tools: () => request<BrowserToolSpec[]>("/browser/tools"),
    start: () => request<BrowserStatus>("/browser/start", { method: "POST" }),
    stop: (force = false) =>
      request<{ ok: boolean; running: boolean }>(
        "/browser/stop",
        { method: "POST" },
        { force }
      ),
    restart: (force = false) =>
      request<BrowserStatus>(
        "/browser/restart",
        { method: "POST" },
        { force }
      ),
    takeover: () =>
      request<{ agent: AgentStatus; browser: BrowserStatus }>(
        "/browser/takeover",
        { method: "POST" }
      ),
    snapshot: (params?: {
      max_elements?: number;
      include_aria?: boolean;
      include_text?: boolean;
      max_text_chars?: number;
    }) => request<BrowserSnapshot>("/browser/snapshot", {}, params),
    tabs: () =>
      request<{ ok: boolean; tabs: BrowserTab[] }>("/browser/tabs"),
    screenshotUrl: (fullPage = false, cacheBust = true) => {
      const url = new URL(`${getApiBaseUrl()}/browser/screenshot`);
      url.searchParams.set("full_page", String(fullPage));
      if (cacheBust) url.searchParams.set("t", String(Date.now()));
      return url.toString();
    },
    fetchScreenshot: async (fullPage = false) => {
      const url = new URL(`${getApiBaseUrl()}/browser/screenshot`);
      url.searchParams.set("full_page", String(fullPage));
      url.searchParams.set("t", String(Date.now()));
      const res = await fetch(url.toString(), { cache: "no-store" });
      if (!res.ok) {
        let detail: unknown = `HTTP ${res.status}`;
        try {
          const json = await res.json();
          detail = json.detail ?? json;
        } catch {
          // ignore
        }
        throw new ApiError(formatDetail(detail), res.status, detail);
      }
      const blob = await res.blob();
      const pageUrl = res.headers.get("X-Ultron-Page-Url");
      return {
        blob,
        pageUrl: pageUrl ? decodeURIComponent(pageUrl) : null,
      };
    },
    streamUrl: (fps = 2, fullPage = false) => {
      const url = new URL(`${getApiBaseUrl()}/browser/stream`);
      url.searchParams.set("fps", String(fps));
      url.searchParams.set("full_page", String(fullPage));
      return url.toString();
    },
    liveWsUrl: (fps = 4, fullPage = false) => {
      const url = new URL(`${getWsBaseUrl()}/browser/live`);
      url.searchParams.set("fps", String(fps));
      url.searchParams.set("full_page", String(fullPage));
      return url.toString();
    },
    action: (
      name: string,
      args: Record<string, unknown> = {},
      force = false
    ) =>
      request<Record<string, unknown>>(
        "/browser/action",
        {
          method: "POST",
          body: JSON.stringify({ name, arguments: args }),
        },
        { force }
      ),
    actionByName: (
      name: string,
      args: Record<string, unknown> = {},
      force = false
    ) =>
      request<Record<string, unknown>>(
        `/browser/actions/${encodeURIComponent(name)}`,
        {
          method: "POST",
          body: JSON.stringify(args),
        },
        { force }
      ),
    open: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/open",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    navigate: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/navigate",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    saveScreenshot: (args: Record<string, unknown> = {}, force = false) =>
      request<Record<string, unknown>>(
        "/browser/screenshot",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    click: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/click",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    fill: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/fill",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    type: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/type",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    press: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/press",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
    eval: (args: Record<string, unknown>, force = false) =>
      request<Record<string, unknown>>(
        "/browser/eval",
        { method: "POST", body: JSON.stringify(args) },
        { force }
      ),
  },
};
