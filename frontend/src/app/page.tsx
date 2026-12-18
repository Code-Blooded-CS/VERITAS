"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertTriangle, Search, ShieldCheck, Sparkles } from "lucide-react";
import { createResearchJob, getHealthStatus } from "@/lib/api";
import type { SortByMode, SourceProvider } from "@/types/veritas";

const EXAMPLE_PROMPTS = [
  "Federated learning for privacy-preserving medical image segmentation",
  "Neuromorphic photonic computing architectures for low-power inference",
  "Systematic review of how elephants hatch eggs",
];

const ALL_SOURCES: { id: SourceProvider; label: string }[] = [
  { id: "arxiv", label: "arXiv" },
  { id: "crossref", label: "Crossref" },
  { id: "europepmc", label: "Europe PMC" },
  { id: "openalex", label: "OpenAlex" },
  { id: "pubmed", label: "PubMed" },
  { id: "uspto", label: "USPTO Patents" },
];

export default function QueryStudioPage() {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [yearFrom, setYearFrom] = useState(2021);
  const [yearTo, setYearTo] = useState(2026);
  const [selectedSources, setSelectedSources] = useState<SourceProvider[]>([
    "arxiv",
    "crossref",
    "europepmc",
    "openalex",
  ]);
  const [humanCheckpoint, setHumanCheckpoint] = useState(false);
  const [sortBy, setSortBy] = useState<SortByMode>("relevance");
  const [minCitations, setMinCitations] = useState(0);
  const [openAccessOnly, setOpenAccessOnly] = useState(false);
  const [englishOnly, setEnglishOnly] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    getHealthStatus()
      .then((res) => setApiOnline(res.status === "ok"))
      .catch(() => setApiOnline(false));
  }, []);

  const toggleSource = (id: SourceProvider) => {
    setSelectedSources((prev) =>
      prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) return;
    setSubmitting(true);
    setError(null);
    try {
      const res = await createResearchJob({
        query: query.trim(),
        year_from: yearFrom,
        year_to: yearTo,
        include_patents: selectedSources.includes("uspto"),
        sources: selectedSources.length ? selectedSources : ["arxiv", "crossref"],
        human_checkpoint: humanCheckpoint,
        max_papers: 20,
        max_patents: 15,
        max_critic_loops: 2,
        sort_by: sortBy,
        min_citations: Math.max(0, Number.isFinite(minCitations) ? minCitations : 0),
        open_access_only: openAccessOnly,
        english_only: englishOnly,
      });
      router.push(`/research/${res.job_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start job");
      setSubmitting(false);
    }
  };

  return (
    <main className="mx-auto max-w-4xl px-6 py-12">
      <header className="mb-10 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-sm font-semibold text-blue-700">
            <ShieldCheck className="h-4 w-4" />
            <span>VERITAS · Zero-Trust Research Platform</span>
          </div>
          <h1 className="mt-2 text-3xl font-bold tracking-tight text-slate-900">
            Research Query Studio
          </h1>
          <p className="mt-1 text-slate-600">
            Ontological plausibility check, PRISMA 2020 screening, zero-trust
            HTTP 200 verification, and evidence-grounded synthesis.
          </p>
        </div>

        <span
          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium ${
            apiOnline === true
              ? "border-emerald-200 bg-emerald-50 text-emerald-700"
              : apiOnline === false
              ? "border-red-200 bg-red-50 text-red-700"
              : "border-slate-200 bg-white text-slate-500"
          }`}
        >
          <span
            className={`h-2 w-2 rounded-full ${
              apiOnline === true
                ? "bg-emerald-500"
                : apiOnline === false
                ? "bg-red-500"
                : "bg-slate-400"
            }`}
          />
          {apiOnline === true
            ? "Backend API Online"
            : apiOnline === false
            ? "Backend Offline (start port 8000)"
            : "Checking API..."}
        </span>
      </header>

      <form
        onSubmit={handleSubmit}
        className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
      >
        <label
          htmlFor="research-query"
          className="block text-sm font-medium text-slate-800"
        >
          Research Topic or Hypothesis
        </label>
        <textarea
          id="research-query"
          rows={3}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="e.g., Federated learning for medical image segmentation..."
          className="mt-2 w-full rounded-xl border border-slate-300 px-4 py-3 text-slate-900 focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-100"
          required
        />

        <div className="mt-3 flex flex-wrap gap-2">
          {EXAMPLE_PROMPTS.map((sample) => (
            <button
              key={sample}
              type="button"
              onClick={() => setQuery(sample)}
              className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs text-slate-700 hover:bg-slate-100"
            >
              {sample.includes("elephants") ? (
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              ) : (
                <Sparkles className="h-3.5 w-3.5 text-blue-600" />
              )}
              <span>{sample}</span>
            </button>
          ))}
        </div>

        <div className="mt-6 grid gap-4 border-t border-slate-100 pt-5 sm:grid-cols-2">
          <div>
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
              Publication Window
            </span>
            <div className="mt-2 flex items-center gap-2">
              <input
                type="number"
                value={yearFrom}
                onChange={(e) => setYearFrom(Number(e.target.value))}
                className="w-24 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              />
              <span className="text-slate-400">to</span>
              <input
                type="number"
                value={yearTo}
                onChange={(e) => setYearTo(Number(e.target.value))}
                className="w-24 rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
              />
            </div>
          </div>

          <div>
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
              Retrieval Connectors
            </span>
            <div className="mt-2 flex flex-wrap gap-2">
              {ALL_SOURCES.map((src) => {
                const active = selectedSources.includes(src.id);
                return (
                  <button
                    key={src.id}
                    type="button"
                    onClick={() => toggleSource(src.id)}
                    className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                      active
                        ? "border-blue-600 bg-blue-50 text-blue-700"
                        : "border-slate-200 bg-white text-slate-600"
                    }`}
                  >
                    {src.label}
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        <div className="mt-5 grid gap-4 border-t border-slate-100 pt-5 sm:grid-cols-2">
          <div>
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
              Ranking &amp; Citation Filter
            </span>
            <div className="mt-2 flex flex-wrap items-center gap-3">
              <select
                aria-label="Sort papers by"
                value={sortBy}
                onChange={(e) => setSortBy(e.target.value as SortByMode)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800"
              >
                <option value="relevance">Sort: Relevance (Balanced)</option>
                <option value="most_cited">Sort: Most Cited</option>
                <option value="newest">Sort: Newest First</option>
              </select>
              <label className="flex items-center gap-2 text-xs font-medium text-slate-600">
                <span>Min Citations</span>
                <input
                  type="number"
                  min={0}
                  max={100000}
                  value={minCitations}
                  onChange={(e) => setMinCitations(Math.max(0, Number(e.target.value) || 0))}
                  className="w-20 rounded-lg border border-slate-300 px-2.5 py-1.5 text-sm text-slate-900"
                />
              </label>
            </div>
          </div>

          <div>
            <span className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
              PRISMA Constraints
            </span>
            <div className="mt-2.5 flex flex-wrap items-center gap-4">
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={openAccessOnly}
                  onChange={(e) => setOpenAccessOnly(e.target.checked)}
                  className="rounded border-slate-300"
                />
                Open-Access PDF / OA only
              </label>
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  checked={englishOnly}
                  onChange={(e) => setEnglishOnly(e.target.checked)}
                  className="rounded border-slate-300"
                />
                English only
              </label>
            </div>
          </div>
        </div>

        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-5">
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={humanCheckpoint}
              onChange={(e) => setHumanCheckpoint(e.target.checked)}
              className="rounded border-slate-300"
            />
            Pause after PRISMA criteria generation for manual review
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="inline-flex items-center gap-2 rounded-xl bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
          >
            <Search className="h-4 w-4" />
            {submitting ? "Launching..." : "Run Verified Review"}
          </button>
        </div>

        {error && (
          <p className="mt-3 text-sm font-medium text-red-600">{error}</p>
        )}
      </form>
    </main>
  );
}
