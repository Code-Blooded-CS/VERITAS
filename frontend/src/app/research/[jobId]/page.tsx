"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  BookOpen,
  CheckCircle2,
  Clock,
  ExternalLink,
  ShieldAlert,
} from "lucide-react";
import { getResearchJob, getStreamUrl, resumeResearchJob } from "@/lib/api";
import type { ResearchJobResponse } from "@/types/veritas";

interface TelemetryEntry {
  id: string;
  label: string;
  detail: string;
}

export default function ResearchCockpitPage() {
  const params = useParams<{ jobId: string }>();
  const jobId = params.jobId;
  const [job, setJob] = useState<ResearchJobResponse | null>(null);
  const [events, setEvents] = useState<TelemetryEntry[]>([]);
  const [resuming, setResuming] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadJob = async () => {
    const data = await getResearchJob(jobId);
    setJob(data);
    return data;
  };

  useEffect(() => {
    let active = true;

    const refresh = async () => {
      try {
        const data = await getResearchJob(jobId);
        if (active) setJob(data);
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load job");
        }
      }
    };

    refresh();

    const source = new EventSource(getStreamUrl(jobId));
    const pushEvent = (label: string, detail: string) => {
      setEvents((prev) => [
        ...prev,
        { id: `${Date.now()}-${prev.length}`, label, detail },
      ]);
    };

    source.addEventListener("snapshot", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent("snapshot", `Status: ${parsed.status}`);
      if (["completed", "refuted", "failed"].includes(parsed.status)) {
        source.close();
        refresh();
      }
    });
    source.addEventListener("stage_started", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(parsed.stage || "stage", parsed.payload?.message || "Started");
    });
    source.addEventListener("plausibility_result", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "plausibility",
        `Verdict: ${parsed.payload?.verdict ?? "unknown"}`
      );
      refresh();
    });
    source.addEventListener("prisma_ready", () => {
      pushEvent("prisma", "Checkpoint paused — awaiting user approval");
      refresh();
    });
    source.addEventListener("prisma_updated", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "prisma",
        `Identified ${parsed.payload?.total_identified ?? 0} works`
      );
      refresh();
    });
    source.addEventListener("completed", () => {
      pushEvent("completed", "Pipeline completed");
      refresh();
      source.close();
    });
    source.addEventListener("error", () => {
      source.close();
    });

    return () => {
      active = false;
      source.close();
    };
  }, [jobId]);

  const handleResume = async () => {
    setResuming(true);
    setError(null);
    try {
      await resumeResearchJob(jobId, true);
      await loadJob();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resume checkpoint");
    } finally {
      setResuming(false);
    }
  };

  return (
    <main className="mx-auto max-w-6xl px-6 py-10">
      <Link
        href="/"
        className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to Query Studio
      </Link>

      {error && (
        <div className="mt-6 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          {error}
        </div>
      )}

      {job && (
        <div className="mt-6 space-y-6">
          <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <p className="text-xs font-mono text-slate-500">{job.job_id}</p>
                <h1 className="mt-1 text-xl font-bold text-slate-900">
                  {job.query}
                </h1>
              </div>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold uppercase text-slate-700">
                {job.status === "completed" ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                ) : job.status === "refuted" ? (
                  <ShieldAlert className="h-3.5 w-3.5 text-red-600" />
                ) : (
                  <Clock className="h-3.5 w-3.5 text-blue-600" />
                )}
                {job.status}
              </span>
            </div>

            {job.status === "awaiting_approval" && (
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4">
                <p className="text-sm text-amber-900">
                  PRISMA protocol generated and paused for your confirmation before
                  retrieving external papers.
                </p>
                <button
                  type="button"
                  onClick={handleResume}
                  disabled={resuming}
                  className="rounded-lg bg-amber-700 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-800 disabled:opacity-50"
                >
                  {resuming ? "Running Discovery..." : "Approve & Run Discovery"}
                </button>
              </div>
            )}

            {job.prisma_metrics && (
              <div className="mt-5 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-4">
                <div className="rounded-xl bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Identified</p>
                  <p className="text-lg font-bold text-slate-900">
                    {job.prisma_metrics.total_identified}
                  </p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Duplicates Removed</p>
                  <p className="text-lg font-bold text-slate-900">
                    {job.prisma_metrics.duplicates_removed}
                  </p>
                </div>
                <div className="rounded-xl bg-slate-50 p-3">
                  <p className="text-xs text-slate-500">Screened</p>
                  <p className="text-lg font-bold text-slate-900">
                    {job.prisma_metrics.records_screened}
                  </p>
                </div>
                <div className="rounded-xl bg-blue-50 p-3">
                  <p className="text-xs text-blue-700">Included</p>
                  <p className="text-lg font-bold text-blue-900">
                    {job.prisma_metrics.total_included}
                  </p>
                </div>
              </div>
            )}
          </section>

          <div className="grid gap-6 md:grid-cols-3">
            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <h2 className="text-sm font-semibold text-slate-900">
                Live Agent Telemetry
              </h2>
              <ul className="mt-3 space-y-2 text-xs text-slate-600">
                {events.length === 0 && <li>Waiting for telemetry stream...</li>}
                {events.map((evt) => (
                  <li
                    key={evt.id}
                    className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2"
                  >
                    <span className="font-semibold text-slate-800">
                      {evt.label}:
                    </span>{" "}
                    {evt.detail}
                  </li>
                ))}
              </ul>
            </section>

            <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm md:col-span-2">
              <h2 className="text-sm font-semibold text-slate-900">
                Synthesis & Provenance Output
              </h2>
              {job.refutation_summary ? (
                <div className="mt-3 rounded-xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
                  {job.refutation_summary}
                </div>
              ) : job.report_markdown ? (
                <pre className="mt-3 whitespace-pre-wrap rounded-xl bg-slate-50 p-4 text-sm text-slate-800">
                  {job.report_markdown}
                </pre>
              ) : (
                <p className="mt-3 text-sm text-slate-500">
                  Pipeline is executing...
                </p>
              )}
            </section>
          </div>

          {job.sources.length > 0 && (
            <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
              <div className="flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-blue-700" />
                <h2 className="text-sm font-semibold text-slate-900">
                  Retrieved Literature ({job.sources.length})
                </h2>
              </div>
              <div className="mt-4 space-y-3">
                {job.sources.map((src) => (
                  <article
                    key={src.source_id}
                    className="rounded-xl border border-slate-100 bg-slate-50 p-4"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <a
                        href={src.url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 font-semibold text-blue-800 hover:underline"
                      >
                        <span>{src.title}</span>
                        <ExternalLink className="h-3.5 w-3.5" />
                      </a>
                      <span className="rounded-full bg-white px-2.5 py-0.5 text-xs font-medium text-slate-700 ring-1 ring-slate-200">
                        {src.provider} {src.year ? `· ${src.year}` : ""}
                      </span>
                    </div>
                    {src.authors_or_assignees.length > 0 && (
                      <p className="mt-1 text-xs text-slate-500">
                        {src.authors_or_assignees.slice(0, 4).join(", ")}
                        {src.venue_or_office ? ` — ${src.venue_or_office}` : ""}
                      </p>
                    )}
                    {src.abstract && (
                      <p className="mt-2 line-clamp-3 text-xs text-slate-700">
                        {src.abstract}
                      </p>
                    )}
                  </article>
                ))}
              </div>
            </section>
          )}
        </div>
      )}
    </main>
  );
}
