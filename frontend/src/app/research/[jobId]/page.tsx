"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  Ban,
  BookOpen,
  CheckCircle2,
  Clock,
  Download,
  ExternalLink,
  FileText,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  getExportUrl,
  getResearchJob,
  getStreamUrl,
  resumeResearchJob,
} from "@/lib/api";
import type { ResearchJobResponse } from "@/types/veritas";

interface TelemetryEntry {
  id: string;
  label: string;
  detail: string;
}

type SourceFilter = "all" | "verified" | "purged";
type ContentTab = "claims" | "report";

const PIPELINE_STEPS = [
  "Plausibility",
  "PRISMA",
  "Discovery",
  "Zero-Trust Audit",
  "Synthesis & Critic",
];

export default function ResearchCockpitPage() {
  const params = useParams<{ jobId: string }>();
  const jobId = params.jobId;
  const [job, setJob] = useState<ResearchJobResponse | null>(null);
  const [events, setEvents] = useState<TelemetryEntry[]>([]);
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>("all");
  const [activeTab, setActiveTab] = useState<ContentTab>("claims");
  const [highlightedSourceId, setHighlightedSourceId] = useState<string | null>(
    null
  );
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
    source.addEventListener("source_verified", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "verified",
        `HTTP ${parsed.payload?.http_status ?? 200} · ${parsed.payload?.title ?? ""}`
      );
    });
    source.addEventListener("source_purged", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "purged",
        `${parsed.payload?.reason ?? "failed"} · ${parsed.payload?.title ?? ""}`
      );
    });
    source.addEventListener("prisma_updated", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "prisma",
        `Included ${parsed.payload?.total_included ?? 0} | Purged ${parsed.payload?.purged_unverified ?? 0}`
      );
      refresh();
    });
    source.addEventListener("claim_drafted", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "synthesizer",
        `Drafted ${parsed.payload?.claim_count ?? 0} grounded claims`
      );
    });
    source.addEventListener("critic_feedback", (e) => {
      const parsed = JSON.parse((e as MessageEvent).data);
      pushEvent(
        "critic",
        `${parsed.payload?.action ?? "reviewed"} · min NLI ${parsed.payload?.min_entailment ?? "-"}`
      );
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
      setError(
        err instanceof Error ? err.message : "Failed to resume checkpoint"
      );
    } finally {
      setResuming(false);
    }
  };

  const focusSource = (sourceId: string) => {
    setSourceFilter("all");
    setHighlightedSourceId(sourceId);
    const el = document.getElementById(`source-${sourceId}`);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  };

  const filteredSources = (job?.sources ?? []).filter((src) => {
    if (sourceFilter === "verified") return src.verification_status === "verified";
    if (sourceFilter === "purged") return src.verification_status === "purged";
    return true;
  });

  const completedSteps =
    job?.status === "completed"
      ? 5
      : job?.status === "refuted"
      ? 1
      : job?.status === "awaiting_approval"
      ? 2
      : 1;

  return (
    <main className="mx-auto max-w-6xl px-6 py-10">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Query Studio
        </Link>

        {job?.status === "completed" && (
          <div className="flex flex-wrap items-center gap-2">
            <a
              href={getExportUrl(jobId, "bibtex")}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-800 shadow-sm hover:bg-slate-50"
            >
              <Download className="h-3.5 w-3.5 text-blue-700" />
              Export BibTeX (.bib)
            </a>
            <a
              href={getExportUrl(jobId, "markdown")}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-slate-800"
            >
              <FileText className="h-3.5 w-3.5" />
              Export Report (.md)
            </a>
          </div>
        )}
      </div>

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
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <span className="font-mono">{job.job_id}</span>
                  {job.domain_tag && (
                    <span className="rounded-md bg-blue-50 px-2 py-0.5 font-medium text-blue-700">
                      domain: {job.domain_tag}
                    </span>
                  )}
                  <span className="rounded-md bg-slate-100 px-2 py-0.5 font-medium text-slate-700">
                    critic loops: {job.critic_loops_used}
                  </span>
                </div>
                <h1 className="mt-1.5 text-xl font-bold text-slate-900">
                  {job.query}
                </h1>
              </div>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-semibold uppercase ${
                  job.status === "completed"
                    ? "bg-emerald-100 text-emerald-800"
                    : job.status === "refuted"
                    ? "bg-red-100 text-red-800"
                    : "bg-slate-100 text-slate-700"
                }`}
              >
                {job.status === "completed" ? (
                  <CheckCircle2 className="h-3.5 w-3.5" />
                ) : job.status === "refuted" ? (
                  <ShieldAlert className="h-3.5 w-3.5" />
                ) : (
                  <Clock className="h-3.5 w-3.5 text-blue-600" />
                )}
                {job.status}
              </span>
            </div>

            <div className="mt-5 grid grid-cols-2 gap-2 border-t border-slate-100 pt-4 sm:grid-cols-5">
              {PIPELINE_STEPS.map((step, idx) => {
                const done = idx < completedSteps;
                return (
                  <div
                    key={step}
                    className={`flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                      done
                        ? "bg-emerald-50 text-emerald-800"
                        : "bg-slate-50 text-slate-500"
                    }`}
                  >
                    <CheckCircle2
                      className={`h-3.5 w-3.5 ${
                        done ? "text-emerald-600" : "text-slate-300"
                      }`}
                    />
                    <span>{step}</span>
                  </div>
                );
              })}
            </div>

            {job.status === "awaiting_approval" && (
              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50 p-4">
                <p className="text-sm text-amber-900">
                  PRISMA protocol generated and paused for your confirmation
                  before retrieving external papers.
                </p>
                <button
                  type="button"
                  onClick={handleResume}
                  disabled={resuming}
                  className="rounded-lg bg-amber-700 px-4 py-2 text-xs font-semibold text-white hover:bg-amber-800 disabled:opacity-50"
                >
                  {resuming
                    ? "Running Discovery..."
                    : "Approve & Run Discovery"}
                </button>
              </div>
            )}

            {job.prisma_metrics && (
              <div className="mt-4 grid grid-cols-2 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-5">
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
                <div className="rounded-xl bg-amber-50 p-3">
                  <p className="text-xs text-amber-700">Screened Out</p>
                  <p className="text-lg font-bold text-amber-900">
                    {job.prisma_metrics.excluded_screening}
                  </p>
                </div>
                <div className="rounded-xl bg-red-50 p-3">
                  <p className="text-xs text-red-700">Purged Unverified</p>
                  <p className="text-lg font-bold text-red-900">
                    {job.prisma_metrics.purged_unverified}
                  </p>
                </div>
                <div className="rounded-xl bg-emerald-50 p-3">
                  <p className="text-xs text-emerald-700">Verified Included</p>
                  <p className="text-lg font-bold text-emerald-900">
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
              <ul className="mt-3 max-h-96 space-y-2 overflow-y-auto text-xs text-slate-600">
                {events.length === 0 && (
                  <li>Waiting for telemetry stream...</li>
                )}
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
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold text-slate-900">
                  Evidence-Grounded Synthesis
                </h2>
                {!job.refutation_summary && (
                  <div className="flex gap-1.5">
                    <button
                      type="button"
                      onClick={() => setActiveTab("claims")}
                      className={`rounded-lg px-3 py-1 text-xs font-medium ${
                        activeTab === "claims"
                          ? "bg-slate-900 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      Verified Claims ({job.claims.length})
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveTab("report")}
                      className={`rounded-lg px-3 py-1 text-xs font-medium ${
                        activeTab === "report"
                          ? "bg-slate-900 text-white"
                          : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                      }`}
                    >
                      Full Markdown Report
                    </button>
                  </div>
                )}
              </div>

              {job.refutation_summary ? (
                <div className="mt-4 rounded-xl border border-red-200 bg-red-50 p-5">
                  <div className="flex items-center gap-2 text-sm font-bold text-red-900">
                    <ShieldAlert className="h-5 w-5 text-red-700" />
                    <span>
                      Ontological Plausibility Refuted — Retrieval Halted
                    </span>
                  </div>
                  <p className="mt-2 text-sm leading-relaxed text-red-900">
                    {job.refutation_summary}
                  </p>
                </div>
              ) : activeTab === "claims" && job.claims.length > 0 ? (
                <div className="mt-4 space-y-3">
                  {job.claims.map((claim) => {
                    const passNli = claim.min_entailment >= 0.9;
                    return (
                      <div
                        key={claim.claim_id}
                        className="rounded-xl border border-slate-100 bg-slate-50 p-4"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <span className="inline-flex items-center gap-1 rounded-md bg-white px-2 py-0.5 text-[11px] font-semibold uppercase text-slate-600 ring-1 ring-slate-200">
                            <Sparkles className="h-3 w-3 text-blue-600" />
                            {claim.section_id}
                          </span>
                          <span
                            className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                              passNli
                                ? "bg-emerald-100 text-emerald-800"
                                : "bg-amber-100 text-amber-800"
                            }`}
                          >
                            NLI Entailment: {claim.min_entailment.toFixed(2)}
                          </span>
                        </div>
                        <p className="mt-2 text-sm leading-relaxed text-slate-800">
                          {claim.text}
                        </p>
                        {claim.citations.length > 0 && (
                          <div className="mt-2.5 flex flex-wrap gap-1.5">
                            {claim.citations.map((cit, idx) => (
                              <button
                                key={`${claim.claim_id}-${cit.source_id}-${idx}`}
                                type="button"
                                onClick={() => focusSource(cit.source_id)}
                                className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-[11px] font-medium text-blue-800 hover:bg-blue-100"
                              >
                                Inspect Source #{idx + 1} (p. {cit.page_number})
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              ) : job.report_markdown ? (
                <pre className="mt-3 max-h-[32rem] overflow-y-auto whitespace-pre-wrap rounded-xl bg-slate-50 p-4 text-xs leading-relaxed text-slate-800">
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
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <BookOpen className="h-4 w-4 text-blue-700" />
                  <h2 className="text-sm font-semibold text-slate-900">
                    Source Verification Ledger ({filteredSources.length})
                  </h2>
                </div>
                <div className="flex gap-1.5">
                  {(["all", "verified", "purged"] as SourceFilter[]).map(
                    (tab) => (
                      <button
                        key={tab}
                        type="button"
                        onClick={() => setSourceFilter(tab)}
                        className={`rounded-lg px-3 py-1 text-xs font-medium capitalize ${
                          sourceFilter === tab
                            ? "bg-slate-900 text-white"
                            : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                        }`}
                      >
                        {tab}
                      </button>
                    )
                  )}
                </div>
              </div>

              <div className="mt-4 space-y-3">
                {filteredSources.map((src) => {
                  const isVerified = src.verification_status === "verified";
                  const isPurged = src.verification_status === "purged";
                  const isFocused = highlightedSourceId === src.source_id;
                  return (
                    <article
                      id={`source-${src.source_id}`}
                      key={src.source_id}
                      className={`rounded-xl border p-4 transition ${
                        isFocused
                          ? "border-blue-500 bg-blue-50/40 ring-2 ring-blue-200"
                          : isPurged
                          ? "border-red-200 bg-red-50/40"
                          : "border-slate-100 bg-slate-50"
                      }`}
                    >
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <a
                          href={src.url}
                          target="_blank"
                          rel="noreferrer"
                          className={`inline-flex items-center gap-1 font-semibold hover:underline ${
                            isPurged
                              ? "text-slate-500 line-through"
                              : "text-blue-800"
                          }`}
                        >
                          <span>{src.title}</span>
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>

                        <div className="flex flex-wrap items-center gap-1.5">
                          {src.citation_count !== null && (
                            <span className="inline-flex items-center rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-800">
                              Citations: {src.citation_count}
                            </span>
                          )}
                          {isVerified && (
                            <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-0.5 text-xs font-medium text-emerald-800">
                              <ShieldCheck className="h-3.5 w-3.5" />
                              HTTP {src.http_status ?? 200}
                              {src.crossref_matched
                                ? " · Crossref Matched"
                                : ""}
                            </span>
                          )}
                          {isPurged && (
                            <span className="inline-flex items-center gap-1 rounded-full bg-red-100 px-2.5 py-0.5 text-xs font-medium text-red-800">
                              <Ban className="h-3.5 w-3.5" />
                              Purged: {src.purge_reason ?? "unverified"}
                            </span>
                          )}
                          <span className="rounded-full bg-white px-2.5 py-0.5 text-xs font-medium text-slate-700 ring-1 ring-slate-200">
                            {src.provider} {src.year ? `· ${src.year}` : ""}
                          </span>
                        </div>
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
                  );
                })}
              </div>
            </section>
          )}
        </div>
      )}
    </main>
  );
}
