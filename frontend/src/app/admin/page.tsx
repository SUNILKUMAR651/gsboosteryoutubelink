"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowLeft, RefreshCw, ShieldAlert } from "lucide-react";
import { BoardVerseLogo } from "@/components/BoardVerseLogo";
import { apiFetch } from "@/lib/api";

export default function AdminDashboardPage() {
  const [overview, setOverview] = useState<any>(null);
  const [jobs, setJobs] = useState<any[]>([]);
  const [users, setUsers] = useState<any[]>([]);
  const [flags, setFlags] = useState<any[]>([]);
  const [logs, setLogs] = useState<any[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadData = async () => {
    setErrorMsg(null);
    try {
      const [ov, jb, us, fl, lg] = await Promise.all([
        apiFetch("/admin/overview"),
        apiFetch("/admin/jobs"),
        apiFetch("/admin/users"),
        apiFetch("/admin/flags"),
        apiFetch("/admin/audit-logs"),
      ]);
      setOverview(ov);
      setJobs(jb.items || []);
      setUsers(us.items || []);
      setFlags(fl.items || []);
      setLogs(lg.items || []);
    } catch (err: any) {
      setErrorMsg(err.message || "Admin privileges are required to view this dashboard.");
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const retryJob = async (jobId: string) => {
    try {
      await apiFetch(`/admin/jobs/${jobId}/retry`, { method: "POST" });
      await loadData();
    } catch (err: any) {
      setErrorMsg(err.message);
    }
  };

  const toggleFlag = async (key: string, enabled: boolean) => {
    try {
      await apiFetch(`/admin/flags/${key}?enabled=${!enabled}`, { method: "PATCH" });
      await loadData();
    } catch (err: any) {
      setErrorMsg(err.message);
    }
  };

  return (
    <div className="min-h-screen bg-[var(--bv-bg)] text-[var(--bv-text)]">
      <header className="border-b border-[var(--bv-border)] bg-[var(--bv-surface)] px-6 py-3.5">
        <div className="mx-auto flex max-w-7xl items-center justify-between">
          <div className="flex items-center gap-4">
            <BoardVerseLogo />
            <span className="rounded-md bg-emerald-100 px-2 py-0.5 text-xs font-semibold text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">
              Admin Console
            </span>
          </div>
          <Link href="/workspace" className="inline-flex items-center gap-1.5 text-sm font-medium text-emerald-700 dark:text-emerald-400">
            <ArrowLeft className="h-4 w-4" />
            Workspace
          </Link>
        </div>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-6 py-8">
        {errorMsg && (
          <div className="flex items-center gap-2 rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-200">
            <ShieldAlert className="h-5 w-5 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        {overview && (
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
            {[
              { label: "Total / Active Users", val: `${overview.total_users} / ${overview.active_users}` },
              { label: "Paid Users", val: overview.paid_users },
              { label: "Jobs (OK / Failed)", val: `${overview.successful_jobs} / ${overview.failed_jobs}` },
              { label: "Revenue (INR)", val: `₹${overview.revenue_inr}` },
              { label: "AI Cost / Lecture", val: `₹${overview.cost_per_lecture_inr}` },
              { label: "API Expenses", val: `₹${overview.api_expenses_inr}` },
              { label: "GPU Expenses", val: `₹${overview.gpu_expenses_inr}` },
              { label: "PDF Exports", val: overview.pdf_exports },
              { label: "Storage Used", val: `${overview.storage_mb} MB` },
              { label: "Credits Consumed", val: overview.credits_consumed },
            ].map((m) => (
              <div key={m.label} className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-4">
                <div className="text-xs text-[var(--bv-muted)]">{m.label}</div>
                <div className="mt-1 text-xl font-bold">{m.val}</div>
              </div>
            ))}
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-2">
          {/* Job Monitoring */}
          <section className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
            <h2 className="font-semibold">Recent Processing Jobs</h2>
            <div className="mt-3 max-h-80 space-y-2 overflow-y-auto text-xs">
              {jobs.map((j) => (
                <div key={j.id} className="flex items-center justify-between rounded-lg border border-[var(--bv-border)] p-3">
                  <div>
                    <div className="font-mono font-semibold">{j.id.slice(0, 8)} · {j.status}</div>
                    <div className="text-[var(--bv-muted)]">{j.stage_label} ({j.progress_pct}%)</div>
                    {j.error_summary && <div className="mt-1 text-red-600">{j.error_summary}</div>}
                  </div>
                  {j.status === "failed" && (
                    <button
                      onClick={() => retryJob(j.id)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-700 px-2.5 py-1 text-white"
                    >
                      <RefreshCw className="h-3 w-3" />
                      Retry
                    </button>
                  )}
                </div>
              ))}
              {jobs.length === 0 && <div className="text-[var(--bv-muted)]">No jobs recorded yet.</div>}
            </div>
          </section>

          {/* Feature Flags */}
          <section className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
            <h2 className="font-semibold">Feature Flags</h2>
            <div className="mt-3 space-y-2 text-xs">
              {flags.map((f) => (
                <div key={f.key} className="flex items-center justify-between rounded-lg border border-[var(--bv-border)] p-3">
                  <div>
                    <div className="font-mono font-semibold">{f.key}</div>
                    <div className="text-[var(--bv-muted)]">{f.description}</div>
                  </div>
                  <button
                    onClick={() => toggleFlag(f.key, f.enabled)}
                    className={`rounded-full px-3 py-1 font-semibold ${
                      f.enabled ? "bg-emerald-700 text-white" : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                  >
                    {f.enabled ? "Enabled" : "Disabled"}
                  </button>
                </div>
              ))}
            </div>
          </section>
        </div>

        {/* Users & Audit Logs */}
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
            <h2 className="font-semibold">Users ({users.length})</h2>
            <div className="mt-3 max-h-72 space-y-2 overflow-y-auto text-xs">
              {users.map((u) => (
                <div key={u.id} className="flex items-center justify-between rounded-lg border border-[var(--bv-border)] p-2.5">
                  <div>
                    <div className="font-semibold">{u.email || u.phone || u.id.slice(0, 8)}</div>
                    <div className="text-[var(--bv-muted)]">Role: {u.role} · Credits: {u.credit_balance}</div>
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-[var(--bv-border)] bg-[var(--bv-surface)] p-5">
            <h2 className="font-semibold">Audit Trail</h2>
            <div className="mt-3 max-h-72 space-y-2 overflow-y-auto text-xs">
              {logs.map((l) => (
                <div key={l.id} className="rounded-lg border border-[var(--bv-border)] p-2.5">
                  <div className="font-mono font-semibold">{l.action}</div>
                  <div className="text-[var(--bv-muted)]">{l.resource_type} · {l.created_at}</div>
                </div>
              ))}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
