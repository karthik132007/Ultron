"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Briefcase,
  Database,
  Edit3,
  ExternalLink,
  Eye,
  FileCheck2,
  Layers,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  X,
  Zap,
} from "lucide-react";
import { api } from "@/lib/api";
import type {
  ApplicationCreate,
  ApplicationRecord,
  DbStats,
  JobCreate,
  JobRecord,
  QueueFlushResult,
} from "@/lib/types";
import { useUltron } from "@/components/UltronProvider";
import { JsonViewer } from "@/components/JsonViewer";

export default function DatabaseExplorerPage() {
  const { queueStatus, flushQueue, logAction, refreshAll } = useUltron();

  const [activeTab, setActiveTab] = useState<"jobs" | "applications">("jobs");
  const [stats, setStats] = useState<DbStats | null>(null);
  const [flushResult, setFlushResult] = useState<QueueFlushResult | null>(null);

  // Jobs state & filters
  const [jobs, setJobs] = useState<JobRecord[]>([]);
  const [jobStatusFilter, setJobStatusFilter] = useState("");
  const [jobCompanyFilter, setJobCompanyFilter] = useState("");
  const [jobLimit, setJobLimit] = useState(100);
  const [jobOffset, setJobOffset] = useState(0);
  const [lookupUrl, setLookupUrl] = useState("");

  // Applications state & filters
  const [applications, setApplications] = useState<ApplicationRecord[]>([]);
  const [appStatusFilter, setAppStatusFilter] = useState("");
  const [appJobIdFilter, setAppJobIdFilter] = useState("");
  const [appLimit, setAppLimit] = useState(100);
  const [appOffset, setAppOffset] = useState(0);

  // Selected detail drawer
  const [selectedJob, setSelectedJob] = useState<JobRecord | null>(null);
  const [selectedJobApps, setSelectedJobApps] = useState<ApplicationRecord[]>(
    []
  );
  const [selectedApp, setSelectedApp] = useState<ApplicationRecord | null>(
    null
  );

  // Create / Edit modals
  const [jobModal, setJobModal] = useState<{
    mode: "create" | "edit";
    id?: number;
    form: JobCreate;
  } | null>(null);

  const [appModal, setAppModal] = useState<{
    mode: "create" | "edit";
    id?: number;
    form: ApplicationCreate;
  } | null>(null);

  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(
    null
  );
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    if (params.get("tab") === "applications") {
      const id = window.setTimeout(() => setActiveTab("applications"), 0);
      return () => window.clearTimeout(id);
    }
  }, []);

  const loadStatsAndLists = useCallback(async () => {
    setLoading(true);
    try {
      const [statsRes, jobsRes, appsRes] = await Promise.all([
        api.db.stats(),
        api.db.jobs.list({
          status: jobStatusFilter || undefined,
          company: jobCompanyFilter || undefined,
          limit: jobLimit,
          offset: jobOffset,
        }),
        api.db.applications.list({
          status: appStatusFilter || undefined,
          job_id: appJobIdFilter ? Number(appJobIdFilter) : undefined,
          limit: appLimit,
          offset: appOffset,
        }),
      ]);
      setStats(statsRes);
      setJobs(jobsRes);
      setApplications(appsRes);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : "Failed to load database",
      });
    } finally {
      setLoading(false);
    }
  }, [
    jobStatusFilter,
    jobCompanyFilter,
    jobLimit,
    jobOffset,
    appStatusFilter,
    appJobIdFilter,
    appLimit,
    appOffset,
  ]);

  useEffect(() => {
    const id = window.setTimeout(() => {
      void loadStatsAndLists();
    }, 0);
    return () => window.clearTimeout(id);
  }, [loadStatsAndLists]);

  const handleInspectJob = async (jobId: number) => {
    try {
      const [job, jobApps] = await Promise.all([
        api.db.jobs.get(jobId),
        api.db.jobs.applications(jobId, { limit: 100, offset: 0 }),
      ]);
      setSelectedJob(job);
      setSelectedJobApps(jobApps);
      setSelectedApp(null);
      logAction({
        method: "GET",
        endpoint: `/db/jobs/${jobId}`,
        ok: true,
        summary: `Inspected job #${jobId} (${jobApps.length} applications)`,
      });
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleInspectApp = async (appId: number) => {
    try {
      const app = await api.db.applications.get(appId);
      setSelectedApp(app);
      setSelectedJob(null);
      logAction({
        method: "GET",
        endpoint: `/db/applications/${appId}`,
        ok: true,
        summary: `Inspected application #${appId}`,
      });
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleLookupByUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!lookupUrl.trim()) return;
    try {
      const job = await api.db.jobs.byUrl(lookupUrl.trim());
      setSelectedJob(job);
      const jobApps = await api.db.jobs.applications(job.id);
      setSelectedJobApps(jobApps);
      logAction({
        method: "GET",
        endpoint: "/db/jobs/by-url",
        ok: true,
        summary: `Found job #${job.id}`,
      });
      setFeedback({ ok: true, text: `Found Job #${job.id}: ${job.title}` });
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      logAction({
        method: "GET",
        endpoint: "/db/jobs/by-url",
        ok: false,
        summary: msg,
      });
      setFeedback({ ok: false, text: msg });
    }
  };

  const handleSaveJob = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!jobModal) return;
    try {
      if (jobModal.mode === "create") {
        const res = await api.db.jobs.create(jobModal.form);
        logAction({
          method: "POST",
          endpoint: "/db/jobs",
          ok: true,
          summary: `Created job #${res.job.id}`,
          payload: res,
        });
        setFeedback({ ok: true, text: res.message || "Job created" });
      } else if (jobModal.id) {
        const res = await api.db.jobs.patch(jobModal.id, jobModal.form);
        logAction({
          method: "PATCH",
          endpoint: `/db/jobs/${jobModal.id}`,
          ok: true,
          summary: `Updated job #${jobModal.id}`,
          payload: res,
        });
        setFeedback({ ok: true, text: res.message || "Job updated" });
        if (selectedJob?.id === jobModal.id) {
          setSelectedJob(res.job);
        }
      }
      setJobModal(null);
      await Promise.all([loadStatsAndLists(), refreshAll()]);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleDeleteJob = async (jobId: number) => {
    try {
      const res = await api.db.jobs.delete(jobId);
      logAction({
        method: "DELETE",
        endpoint: `/db/jobs/${jobId}`,
        ok: true,
        summary: res.message,
      });
      setFeedback({ ok: true, text: res.message });
      if (selectedJob?.id === jobId) setSelectedJob(null);
      await Promise.all([loadStatsAndLists(), refreshAll()]);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleSaveApp = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!appModal) return;
    try {
      if (appModal.mode === "create") {
        const res = await api.db.applications.create(appModal.form);
        logAction({
          method: "POST",
          endpoint: "/db/applications",
          ok: true,
          summary: `Created application #${res.application.id}`,
          payload: res,
        });
        setFeedback({ ok: true, text: res.message || "Application created" });
      } else if (appModal.id) {
        const res = await api.db.applications.patch(appModal.id, appModal.form);
        logAction({
          method: "PATCH",
          endpoint: `/db/applications/${appModal.id}`,
          ok: true,
          summary: `Updated application #${appModal.id}`,
          payload: res,
        });
        setFeedback({ ok: true, text: res.message || "Application updated" });
        if (selectedApp?.id === appModal.id) {
          setSelectedApp(res.application);
        }
      }
      setAppModal(null);
      await Promise.all([loadStatsAndLists(), refreshAll()]);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  const handleDeleteApp = async (appId: number) => {
    try {
      const res = await api.db.applications.delete(appId);
      logAction({
        method: "DELETE",
        endpoint: `/db/applications/${appId}`,
        ok: true,
        summary: res.message,
      });
      setFeedback({ ok: true, text: res.message });
      if (selectedApp?.id === appId) setSelectedApp(null);
      await Promise.all([loadStatsAndLists(), refreshAll()]);
    } catch (err) {
      setFeedback({
        ok: false,
        text: err instanceof Error ? err.message : String(err),
      });
    }
  };

  return (
    <div className="space-y-5">
      {/* Header & Queue Controls */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight text-white flex items-center gap-2">
            <Database className="w-5 h-5 text-blue-400" />
            Database Explorer &amp; Write Queue
          </h1>
          <p className="text-xs text-zinc-400 mt-0.5">
            Browse, filter, inspect, create, update, and delete jobs &amp;
            applications, and flush pending agent writes.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 text-xs font-mono text-zinc-300">
            Jobs: <span className="text-white">{stats?.jobs ?? "—"}</span> ·
            Apps:{" "}
            <span className="text-white">{stats?.applications ?? "—"}</span> ·
            Queue:{" "}
            <span className="text-amber-300">{queueStatus?.pending ?? 0}</span>
          </div>

          <button
            type="button"
            onClick={async () => {
              const res = await flushQueue();
              if (res) {
                setFlushResult(res);
                await loadStatsAndLists();
              }
            }}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/15 border border-amber-500/40 text-amber-300 hover:bg-amber-500/25 text-xs font-medium cursor-pointer"
          >
            <Zap className="w-3.5 h-3.5" />
            Flush Queue
          </button>

          <button
            type="button"
            onClick={() => void loadStatsAndLists()}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-800 bg-zinc-900 hover:bg-zinc-800 text-xs text-zinc-200 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {flushResult && (
        <JsonViewer
          data={flushResult}
          title="POST /db/queue/flush result"
          maxHeight="max-h-40"
        />
      )}

      {feedback && (
        <div
          className={`rounded-lg border px-3.5 py-2 text-xs flex items-center justify-between ${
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

      {/* Tabs + Create CTA */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-800 pb-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setActiveTab("jobs")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium cursor-pointer ${
              activeTab === "jobs"
                ? "bg-zinc-800 text-white border border-zinc-700"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <Briefcase className="w-3.5 h-3.5 text-blue-400" />
            Jobs ({jobs.length})
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("applications")}
            className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg text-xs font-medium cursor-pointer ${
              activeTab === "applications"
                ? "bg-zinc-800 text-white border border-zinc-700"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            <FileCheck2 className="w-3.5 h-3.5 text-emerald-400" />
            Applications ({applications.length})
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() =>
              setJobModal({
                mode: "create",
                form: {
                  title: "",
                  company: "",
                  location: "",
                  job_url: "",
                  job_source: "manual",
                  status: "discovered",
                  job_description: "",
                },
              })
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-500 text-xs font-medium text-white cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            New Job
          </button>
          <button
            type="button"
            onClick={() =>
              setAppModal({
                mode: "create",
                form: {
                  job_id: jobs[0]?.id ?? 1,
                  status: "Applied",
                  resume_modified: false,
                  summary_of_resume_change: "",
                },
              })
            }
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-medium text-white cursor-pointer"
          >
            <Plus className="w-3.5 h-3.5" />
            New Application
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Table Column */}
        <div
          className={
            selectedJob || selectedApp ? "xl:col-span-8 space-y-4" : "xl:col-span-12 space-y-4"
          }
        >
          {activeTab === "jobs" ? (
            <>
              {/* Jobs Filters & URL Lookup */}
              <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-3">
                <input
                  value={jobStatusFilter}
                  onChange={(e) => setJobStatusFilter(e.target.value)}
                  placeholder="Filter status (e.g. discovered)"
                  className="lg:col-span-3 px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-600"
                />
                <input
                  value={jobCompanyFilter}
                  onChange={(e) => setJobCompanyFilter(e.target.value)}
                  placeholder="Filter exact company"
                  className="lg:col-span-3 px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-600"
                />
                <div className="lg:col-span-2 flex items-center gap-1.5">
                  <input
                    type="number"
                    min={1}
                    max={1000}
                    value={jobLimit}
                    onChange={(e) => setJobLimit(Number(e.target.value) || 100)}
                    className="w-full px-2 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-200"
                    title="Limit"
                  />
                  <input
                    type="number"
                    min={0}
                    value={jobOffset}
                    onChange={(e) => setJobOffset(Number(e.target.value) || 0)}
                    className="w-full px-2 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-200"
                    title="Offset"
                  />
                </div>
                <form
                  onSubmit={handleLookupByUrl}
                  className="lg:col-span-4 flex items-center gap-1.5"
                >
                  <input
                    value={lookupUrl}
                    onChange={(e) => setLookupUrl(e.target.value)}
                    placeholder="Lookup exact job URL (/by-url)"
                    className="flex-1 px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 placeholder:text-zinc-600"
                  />
                  <button
                    type="submit"
                    className="p-1.5 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-200 cursor-pointer"
                    title="Find by URL"
                  >
                    <Search className="w-3.5 h-3.5" />
                  </button>
                </form>
              </div>

              {/* Jobs Table */}
              <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-zinc-900/90 border-b border-zinc-800 text-[11px] font-mono uppercase text-zinc-400">
                      <tr>
                        <th className="px-3 py-2.5">ID</th>
                        <th className="px-3 py-2.5">Title &amp; Company</th>
                        <th className="px-3 py-2.5">Location</th>
                        <th className="px-3 py-2.5">Source</th>
                        <th className="px-3 py-2.5">Status</th>
                        <th className="px-3 py-2.5 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-800/70">
                      {jobs.length === 0 ? (
                        <tr>
                          <td
                            colSpan={6}
                            className="px-4 py-8 text-center text-zinc-500"
                          >
                            No jobs match the current filters.
                          </td>
                        </tr>
                      ) : (
                        jobs.map((job) => (
                          <tr
                            key={job.id}
                            className={`hover:bg-zinc-900/70 ${
                              selectedJob?.id === job.id ? "bg-zinc-900/90" : ""
                            }`}
                          >
                            <td className="px-3 py-2.5 font-mono text-zinc-400">
                              #{job.id}
                            </td>
                            <td className="px-3 py-2.5 max-w-[280px]">
                              <div className="font-medium text-zinc-100 truncate">
                                {job.title}
                              </div>
                              <div className="text-[11px] text-zinc-400 truncate">
                                {job.company || "—"}
                              </div>
                            </td>
                            <td className="px-3 py-2.5 text-zinc-300 max-w-[140px] truncate">
                              {job.location || "—"}
                            </td>
                            <td className="px-3 py-2.5 font-mono text-zinc-400">
                              {job.job_source || "—"}
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="px-2 py-0.5 rounded bg-zinc-800 text-zinc-200 font-mono text-[11px]">
                                {job.status}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              <div className="inline-flex items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => void handleInspectJob(job.id)}
                                  className="p-1.5 rounded hover:bg-zinc-800 text-cyan-400 cursor-pointer"
                                  title="Inspect job & applications"
                                >
                                  <Eye className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setJobModal({
                                      mode: "edit",
                                      id: job.id,
                                      form: {
                                        title: job.title,
                                        company: job.company || "",
                                        location: job.location || "",
                                        job_url: job.job_url || "",
                                        job_source: job.job_source || "",
                                        status: job.status,
                                        job_description:
                                          job.job_description || "",
                                      },
                                    })
                                  }
                                  className="p-1.5 rounded hover:bg-zinc-800 text-zinc-300 cursor-pointer"
                                  title="Edit job"
                                >
                                  <Edit3 className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void handleDeleteJob(job.id)}
                                  className="p-1.5 rounded hover:bg-zinc-800 text-rose-400 cursor-pointer"
                                  title="Delete job"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          ) : (
            <>
              {/* Applications Filters */}
              <div className="grid grid-cols-1 sm:grid-cols-4 gap-2.5 rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-3">
                <input
                  value={appStatusFilter}
                  onChange={(e) => setAppStatusFilter(e.target.value)}
                  placeholder="Filter status (e.g. Applied)"
                  className="px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs text-zinc-100 placeholder:text-zinc-600"
                />
                <input
                  type="number"
                  min={1}
                  value={appJobIdFilter}
                  onChange={(e) => setAppJobIdFilter(e.target.value)}
                  placeholder="Filter job_id"
                  className="px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-100 placeholder:text-zinc-600"
                />
                <input
                  type="number"
                  min={1}
                  max={1000}
                  value={appLimit}
                  onChange={(e) => setAppLimit(Number(e.target.value) || 100)}
                  className="px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-200"
                  title="Limit"
                />
                <input
                  type="number"
                  min={0}
                  value={appOffset}
                  onChange={(e) => setAppOffset(Number(e.target.value) || 0)}
                  className="px-2.5 py-1.5 rounded-lg bg-zinc-950 border border-zinc-800 text-xs font-mono text-zinc-200"
                  title="Offset"
                />
              </div>

              {/* Applications Table */}
              <div className="rounded-xl border border-zinc-800/90 bg-zinc-900/40 overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-zinc-900/90 border-b border-zinc-800 text-[11px] font-mono uppercase text-zinc-400">
                      <tr>
                        <th className="px-3 py-2.5">ID</th>
                        <th className="px-3 py-2.5">Job ID</th>
                        <th className="px-3 py-2.5">Status</th>
                        <th className="px-3 py-2.5">Resume Modified</th>
                        <th className="px-3 py-2.5">Summary</th>
                        <th className="px-3 py-2.5 text-right">Actions</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-zinc-800/70">
                      {applications.length === 0 ? (
                        <tr>
                          <td
                            colSpan={6}
                            className="px-4 py-8 text-center text-zinc-500"
                          >
                            No applications match the current filters.
                          </td>
                        </tr>
                      ) : (
                        applications.map((app) => (
                          <tr
                            key={app.id}
                            className={`hover:bg-zinc-900/70 ${
                              selectedApp?.id === app.id ? "bg-zinc-900/90" : ""
                            }`}
                          >
                            <td className="px-3 py-2.5 font-mono text-zinc-400">
                              #{app.id}
                            </td>
                            <td className="px-3 py-2.5 font-mono">
                              <button
                                type="button"
                                onClick={() => void handleInspectJob(app.job_id)}
                                className="text-cyan-400 hover:underline cursor-pointer"
                              >
                                Job #{app.job_id}
                              </button>
                            </td>
                            <td className="px-3 py-2.5">
                              <span className="px-2 py-0.5 rounded bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 font-mono text-[11px]">
                                {app.status}
                              </span>
                            </td>
                            <td className="px-3 py-2.5 font-mono text-zinc-300">
                              {app.resume_modified ? "Yes" : "No"}
                            </td>
                            <td className="px-3 py-2.5 text-zinc-300 max-w-[260px] truncate">
                              {app.summary_of_resume_change || "—"}
                            </td>
                            <td className="px-3 py-2.5 text-right">
                              <div className="inline-flex items-center gap-1">
                                <button
                                  type="button"
                                  onClick={() => void handleInspectApp(app.id)}
                                  className="p-1.5 rounded hover:bg-zinc-800 text-cyan-400 cursor-pointer"
                                  title="Inspect"
                                >
                                  <Eye className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    setAppModal({
                                      mode: "edit",
                                      id: app.id,
                                      form: {
                                        job_id: app.job_id,
                                        status: app.status,
                                        resume_modified: app.resume_modified,
                                        summary_of_resume_change:
                                          app.summary_of_resume_change || "",
                                      },
                                    })
                                  }
                                  className="p-1.5 rounded hover:bg-zinc-800 text-zinc-300 cursor-pointer"
                                  title="Edit"
                                >
                                  <Edit3 className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => void handleDeleteApp(app.id)}
                                  className="p-1.5 rounded hover:bg-zinc-800 text-rose-400 cursor-pointer"
                                  title="Delete"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>

        {/* Detail Drawer Column */}
        {(selectedJob || selectedApp) && (
          <div className="xl:col-span-4 rounded-xl border border-zinc-800/90 bg-zinc-900/50 p-4 space-y-4 self-start">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                {selectedJob
                  ? `Job #${selectedJob.id} Inspector`
                  : `Application #${selectedApp?.id} Inspector`}
              </h3>
              <button
                type="button"
                onClick={() => {
                  setSelectedJob(null);
                  setSelectedApp(null);
                }}
                className="text-zinc-400 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {selectedJob && (
              <div className="space-y-3 text-xs">
                <div>
                  <div className="text-sm font-medium text-white">
                    {selectedJob.title}
                  </div>
                  <div className="text-zinc-400">
                    {selectedJob.company || "Unknown"} ·{" "}
                    {selectedJob.location || "N/A"}
                  </div>
                </div>

                {selectedJob.job_url && (
                  <a
                    href={selectedJob.job_url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-cyan-400 hover:underline font-mono break-all"
                  >
                    <ExternalLink className="w-3.5 h-3.5 shrink-0" />
                    {selectedJob.job_url}
                  </a>
                )}

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() =>
                      setAppModal({
                        mode: "create",
                        form: {
                          job_id: selectedJob.id,
                          status: "Applied",
                          resume_modified: false,
                          summary_of_resume_change: "",
                        },
                      })
                    }
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-medium cursor-pointer"
                  >
                    <Plus className="w-3 h-3" /> Log Application
                  </button>
                </div>

                {selectedJob.job_description && (
                  <div className="rounded-lg border border-zinc-800 bg-zinc-950 p-3 max-h-48 overflow-auto whitespace-pre-wrap text-zinc-300">
                    {selectedJob.job_description}
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="font-medium text-zinc-300 flex items-center gap-1.5">
                    <Layers className="w-3.5 h-3.5 text-emerald-400" />
                    Linked Applications ({selectedJobApps.length})
                  </div>
                  {selectedJobApps.length === 0 ? (
                    <div className="text-zinc-500">None yet.</div>
                  ) : (
                    selectedJobApps.map((a) => (
                      <div
                        key={a.id}
                        className="rounded border border-zinc-800 bg-zinc-950 px-2.5 py-1.5 flex items-center justify-between"
                      >
                        <span className="font-mono">
                          #{a.id} · {a.status}
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleInspectApp(a.id)}
                          className="text-cyan-400 hover:underline cursor-pointer"
                        >
                          View
                        </button>
                      </div>
                    ))
                  )}
                </div>

                <JsonViewer
                  data={selectedJob}
                  title="raw_job"
                  maxHeight="max-h-56"
                />
              </div>
            )}

            {selectedApp && (
              <div className="space-y-3 text-xs">
                <JsonViewer
                  data={selectedApp}
                  title="raw_application"
                  maxHeight="max-h-72"
                />
                <button
                  type="button"
                  onClick={() => void handleInspectJob(selectedApp.job_id)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-zinc-700 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 cursor-pointer"
                >
                  Inspect Parent Job #{selectedApp.job_id}
                </button>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Create / Edit Job Modal */}
      {jobModal && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveJob}
            className="w-full max-w-lg rounded-xl border border-zinc-800 bg-zinc-950 p-5 space-y-3"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                {jobModal.mode === "create"
                  ? "Create Job (POST /db/jobs)"
                  : `Edit Job #${jobModal.id} (PATCH)`}
              </h3>
              <button
                type="button"
                onClick={() => setJobModal(null)}
                className="text-zinc-400 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-zinc-400 mb-1">Title *</label>
                <input
                  required
                  value={jobModal.form.title}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: { ...jobModal.form, title: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-zinc-400 mb-1">Company</label>
                <input
                  value={jobModal.form.company ?? ""}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: { ...jobModal.form, company: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-100"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-zinc-400 mb-1">Job URL *</label>
                <input
                  required
                  value={jobModal.form.job_url}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: { ...jobModal.form, job_url: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-zinc-400 mb-1">Location</label>
                <input
                  value={jobModal.form.location ?? ""}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: { ...jobModal.form, location: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-zinc-400 mb-1">Source</label>
                <input
                  value={jobModal.form.job_source ?? ""}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: { ...jobModal.form, job_source: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-zinc-100"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-zinc-400 mb-1">Status</label>
                <input
                  value={jobModal.form.status ?? "discovered"}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: { ...jobModal.form, status: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-zinc-100"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-zinc-400 mb-1">Description</label>
                <textarea
                  rows={4}
                  value={jobModal.form.job_description ?? ""}
                  onChange={(e) =>
                    setJobModal({
                      ...jobModal,
                      form: {
                        ...jobModal.form,
                        job_description: e.target.value,
                      },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-100"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setJobModal(null)}
                className="px-3 py-1.5 rounded-lg border border-zinc-800 text-xs text-zinc-300 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-3.5 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-xs font-medium text-white cursor-pointer"
              >
                Save Job
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Create / Edit Application Modal */}
      {appModal && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveApp}
            className="w-full max-w-md rounded-xl border border-zinc-800 bg-zinc-950 p-5 space-y-3"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-white">
                {appModal.mode === "create"
                  ? "Create Application (POST /db/applications)"
                  : `Edit Application #${appModal.id} (PATCH)`}
              </h3>
              <button
                type="button"
                onClick={() => setAppModal(null)}
                className="text-zinc-400 hover:text-white cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-zinc-400 mb-1">Job ID *</label>
                <input
                  type="number"
                  min={1}
                  required
                  value={appModal.form.job_id}
                  onChange={(e) =>
                    setAppModal({
                      ...appModal,
                      form: {
                        ...appModal.form,
                        job_id: Number(e.target.value) || 1,
                      },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-zinc-100"
                />
              </div>
              <div>
                <label className="block text-zinc-400 mb-1">Status</label>
                <input
                  value={appModal.form.status ?? "Applied"}
                  onChange={(e) =>
                    setAppModal({
                      ...appModal,
                      form: { ...appModal.form, status: e.target.value },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 font-mono text-zinc-100"
                />
              </div>
              <label className="flex items-center gap-2 text-zinc-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(appModal.form.resume_modified)}
                  onChange={(e) =>
                    setAppModal({
                      ...appModal,
                      form: {
                        ...appModal.form,
                        resume_modified: e.target.checked,
                      },
                    })
                  }
                />
                Resume Modified
              </label>
              <div>
                <label className="block text-zinc-400 mb-1">
                  Summary of Resume Change
                </label>
                <textarea
                  rows={3}
                  value={appModal.form.summary_of_resume_change ?? ""}
                  onChange={(e) =>
                    setAppModal({
                      ...appModal,
                      form: {
                        ...appModal.form,
                        summary_of_resume_change: e.target.value,
                      },
                    })
                  }
                  className="w-full px-2.5 py-1.5 rounded bg-zinc-900 border border-zinc-800 text-zinc-100"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setAppModal(null)}
                className="px-3 py-1.5 rounded-lg border border-zinc-800 text-xs text-zinc-300 cursor-pointer"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-medium text-white cursor-pointer"
              >
                Save Application
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
