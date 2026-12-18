export type SourceProvider =
  | "arxiv"
  | "openalex"
  | "crossref"
  | "europepmc"
  | "semantic_scholar"
  | "pubmed"
  | "uspto"
  | "google_patents";

export type SortByMode = "relevance" | "most_cited" | "newest";

export interface ResearchCreatePayload {
  query: string;
  year_from: number;
  year_to: number;
  include_patents: boolean;
  sources: SourceProvider[];
  human_checkpoint: boolean;
  max_papers: number;
  max_patents: number;
  max_critic_loops: number;
  sort_by?: SortByMode;
  min_citations?: number;
  open_access_only?: boolean;
  english_only?: boolean;
}

export interface ResearchCreateResponse {
  job_id: string;
  status: string;
  stream_url: string;
}

export interface SourceRecord {
  source_id: string;
  source_type: "academic" | "patent";
  provider: SourceProvider;
  title: string;
  authors_or_assignees: string[];
  year: number | null;
  citation_count: number | null;
  venue_or_office: string | null;
  doi: string | null;
  patent_number: string | null;
  url: string;
  pdf_url: string | null;
  abstract: string;
  http_status: number | null;
  crossref_matched: boolean;
  title_similarity: number | null;
  verification_status: "pending" | "verified" | "purged";
  purge_reason: string | null;
  license_tag: string;
  prisma_stage: string;
  exclusion_reason: string | null;
}

export interface PRISMAFunnelMetrics {
  identified_by_source: Record<string, number>;
  total_identified: number;
  purged_unverified: number;
  duplicates_removed: number;
  records_screened: number;
  excluded_screening: number;
  full_text_assessed: number;
  excluded_eligibility: Record<string, number>;
  total_included: number;
}

export interface CitationProvenance {
  source_id: string;
  chunk_id: string;
  page_number: number;
  bbox: [number, number, number, number];
  quote_snippet: string;
  entailment_score: number;
}

export interface VerifiedClaim {
  claim_id: string;
  section_id: string;
  text: string;
  citations: CitationProvenance[];
  min_entailment: number;
  ngram_overlap_ratio: number;
}

export interface ResearchJobResponse {
  job_id: string;
  query: string;
  status: "queued" | "running" | "awaiting_approval" | "refuted" | "completed" | "failed";
  domain_tag: string | null;
  plausibility_verdict: "plausible" | "refuted" | null;
  refutation_summary: string | null;
  prisma_metrics: PRISMAFunnelMetrics | null;
  sources: SourceRecord[];
  claims: VerifiedClaim[];
  report_markdown: string | null;
  critic_loops_used: number;
}

export interface SSEEventPayload {
  event_id?: string;
  job_id: string;
  timestamp?: string;
  type?: string;
  stage?: string;
  payload?: Record<string, unknown>;
  status?: string;
}
