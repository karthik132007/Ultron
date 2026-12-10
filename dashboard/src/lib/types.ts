export type AgentState =
  | "idle"
  | "running"
  | "stopping"
  | "completed"
  | "cancelled"
  | "failed";

export interface RootInfo {
  name: string;
  version: string;
  docs: string;
  openapi: string;
}

export interface HealthResponse {
  status: string;
  service?: string;
  time?: string;
}

export interface AgentStatus {
  state: AgentState;
  running: boolean;
  mode: "loop" | "prompt" | string | null;
  started_at: string | null;
  finished_at: string | null;
  duration_seconds: number | null;
  params: Record<string, unknown>;
  has_result: boolean;
  result: unknown;
  error: string | null;
}

export interface AgentResult {
  state: AgentState;
  started_at: string | null;
  finished_at: string | null;
  result: unknown;
  error: string | null;
}

export interface AgentRunRequest {
  prompt?: string | null;
  sites?: string[] | null;
  limit?: number | null;
  close_browser_on_finish?: boolean;
}

export interface AgentPromptRequest {
  prompt: string;
  close_browser_on_finish?: boolean;
}

export interface BrowserTab {
  index: number;
  url: string;
  title: string;
  active: boolean;
}

export interface BrowserStatus {
  ok?: boolean;
  running: boolean;
  headless?: boolean;
  profile?: string;
  url?: string;
  title?: string;
  tabs?: BrowserTab[];
  last_download?: string | null;
  whitelist_enforced?: boolean;
  allowed_domains?: string[];
  error?: string;
}

export interface BrowserElement {
  ref: string;
  tag: string;
  role: string;
  type: string;
  name: string;
  href: string;
  placeholder: string;
  value: string;
  checked: boolean;
  disabled: boolean;
  in_viewport: boolean;
  x: number;
  y: number;
  frame_index: number;
}

export interface BrowserSnapshot {
  ok?: boolean;
  url: string;
  title: string;
  elements: BrowserElement[];
  tabs: BrowserTab[];
  truncated: boolean;
  text?: string;
  aria?: string;
}

export interface BrowserToolSpec {
  name: string;
  description: string;
  parameters: {
    type: string;
    properties?: Record<
      string,
      {
        type?: string;
        description?: string;
        enum?: string[];
        default?: unknown;
        items?: unknown;
      }
    >;
    required?: string[];
  };
}

export interface DbStats {
  jobs: number;
  applications: number;
  error?: string;
}

export interface QueueStatus {
  pending: number;
}

export interface QueueFlushResult {
  attempted: number;
  applications: number;
  job_status_updates: number;
  failed: number;
  dropped: number;
  pending: number;
}

export interface SystemStatus {
  time: string;
  uptime_seconds: number;
  agent: AgentStatus;
  browser: BrowserStatus;
  database: DbStats;
}

export interface SystemInfo {
  name: string;
  version: string;
  python: string;
  platform: string;
  working_directory: string;
  ultron_home: string;
  database_path: string;
  preferences_path: string;
  browser: {
    headless?: boolean;
    profile?: string;
    downloads?: string;
    screenshots?: string;
    whitelist?: string;
    enforce_whitelist?: boolean;
    stealth?: boolean;
    error?: string;
  };
  environment: {
    deepseek_configured: boolean;
    vision_provider: string | null;
    cors_origins: string | null;
  };
}

export interface JobRecord {
  id: number;
  title: string;
  company: string | null;
  job_description: string | null;
  location: string | null;
  job_url: string | null;
  job_source: string | null;
  status: string;
  created_at: string | null;
  updated_at: string | null;
}

export interface JobCreate {
  title: string;
  company?: string | null;
  job_description?: string | null;
  location?: string | null;
  job_url: string;
  job_source?: string | null;
  status?: string;
}

export interface JobUpdate {
  title?: string | null;
  company?: string | null;
  job_description?: string | null;
  location?: string | null;
  job_url?: string | null;
  job_source?: string | null;
  status?: string | null;
}

export interface ApplicationRecord {
  id: number;
  job_id: number;
  status: string;
  resume_modified: boolean;
  summary_of_resume_change: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ApplicationCreate {
  job_id: number;
  status?: string;
  resume_modified?: boolean;
  summary_of_resume_change?: string | null;
}

export interface ApplicationUpdate {
  job_id?: number | null;
  status?: string | null;
  resume_modified?: boolean | null;
  summary_of_resume_change?: string | null;
}

export interface ActionLogEntry {
  id: string;
  timestamp: string;
  method: string;
  endpoint: string;
  ok: boolean;
  status?: number;
  summary: string;
  payload?: unknown;
}
