"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, CheckCircle2, Clock, ShieldAlert } from "lucide-react";
import { getResearchJob, getStreamUrl } from "@/lib/api";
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
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let active = true;

    const loadJob = async () => {
      try {
        const data = await getResearchJob(jobId);
        if (active) setJob(data);
      } catch (err) {
        if (active) {
          setError(err instanceof Error ? err.message : "Failed to load job");
        }
      }
    };

    loadJob();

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
      loadJob();
    });
    source.addEventListener("completed", () => {
      pushEvent("completed", "Pipeline completed");
      loadJob();
      source.close();
    });

    return () => {
      active = false;
      source.close();
    };
  }, [jobId]);

  return (
    <main className="mx-auto max-w-5xl px-6 py-10">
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
        </div>
      )}
    </main>
  );
}
