"""Pydantic schemas aligned with docs/04-API-AND-DATA-CONTRACTS.md."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, model_validator

SourceProvider = Literal[
    "arxiv",
    "openalex",
    "crossref",
    "europepmc",
    "semantic_scholar",
    "pubmed",
    "uspto",
    "google_patents",
]


def _default_sources() -> list[SourceProvider]:
    return ["arxiv", "openalex", "crossref", "europepmc", "pubmed", "uspto"]


class ResearchCreateRequest(BaseModel):
    """Payload to enqueue a new VERITAS systematic research run."""

    query: str = Field(..., min_length=3, max_length=1000)
    year_from: int = Field(default=2020, ge=1900, le=2030)
    year_to: int = Field(default=2026, ge=1900, le=2030)
    include_patents: bool = True
    sources: list[SourceProvider] = Field(default_factory=_default_sources)
    human_checkpoint: bool = False
    max_papers: int = Field(default=30, ge=1, le=100)
    max_patents: int = Field(default=15, ge=0, le=50)
    max_critic_loops: int = Field(default=2, ge=0, le=5)
    sort_by: Literal["relevance", "most_cited", "newest"] = "relevance"
    min_citations: int = Field(default=0, ge=0, le=100000)
    open_access_only: bool = False
    english_only: bool = False

    @model_validator(mode="after")
    def validate_year_range(self) -> "ResearchCreateRequest":
        """Ensure start year does not exceed end year."""
        if self.year_from > self.year_to:
            raise ValueError("year_from must be less than or equal to year_to")
        return self


class ResearchCreateResponse(BaseModel):
    """Immediate 202 response returned after job creation."""

    job_id: str
    status: str
    stream_url: str


class ResumeCheckpointRequest(BaseModel):
    """User-approved PRISMA criteria submitted at a paused checkpoint."""

    approved: bool = True
    boolean_queries: list[str] = Field(default_factory=list)
    inclusion_criteria: list[str] = Field(default_factory=list)
    exclusion_criteria: list[str] = Field(default_factory=list)


class SourceRecord(BaseModel):
    """Unified academic paper or patent record with zero-trust audit fields."""

    source_id: str
    source_type: Literal["academic", "patent"]
    provider: SourceProvider
    title: str
    authors_or_assignees: list[str] = Field(default_factory=list)
    year: int | None = None
    citation_count: int | None = None
    venue_or_office: str | None = None
    doi: str | None = None
    patent_number: str | None = None
    url: HttpUrl
    pdf_url: HttpUrl | None = None
    abstract: str = ""
    http_status: int | None = None
    crossref_matched: bool = False
    title_similarity: float | None = None
    verification_status: Literal["pending", "verified", "purged"] = "pending"
    purge_reason: str | None = None
    license_tag: Literal[
        "CC-BY",
        "CC0",
        "MIT",
        "OA-Restricted",
        "Proprietary-Abstract-Only",
        "Unknown",
    ] = "Unknown"
    prisma_stage: Literal[
        "identified",
        "deduplicated",
        "screened",
        "eligible",
        "included",
        "excluded",
    ] = "identified"
    exclusion_reason: str | None = None


class PDFChunk(BaseModel):
    """Extracted text segment with PDF page and bounding-box provenance."""

    chunk_id: str
    source_id: str
    page_number: int = Field(..., ge=1)
    bbox: tuple[float, float, float, float]
    text: str
    section_heading: str | None = None


class CitationProvenance(BaseModel):
    """Link between a synthesized claim and an exact PDF chunk."""

    source_id: str
    chunk_id: str
    page_number: int = Field(..., ge=1)
    bbox: tuple[float, float, float, float]
    quote_snippet: str
    entailment_score: float = Field(..., ge=0.0, le=1.0)


class VerifiedClaim(BaseModel):
    """Synthesized claim carrying verified provenance and Critic NLI scores."""

    claim_id: str
    section_id: str
    text: str
    citations: list[CitationProvenance] = Field(default_factory=list)
    min_entailment: float = Field(..., ge=0.0, le=1.0)
    ngram_overlap_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class PRISMAFunnelMetrics(BaseModel):
    """Counts recorded across all four PRISMA 2020 stages."""

    identified_by_source: dict[str, int] = Field(default_factory=dict)
    total_identified: int = 0
    purged_unverified: int = 0
    duplicates_removed: int = 0
    records_screened: int = 0
    excluded_screening: int = 0
    full_text_assessed: int = 0
    excluded_eligibility: dict[str, int] = Field(default_factory=dict)
    total_included: int = 0


class ResearchJobResponse(BaseModel):
    """Full job state and synthesized report returned by GET /research/{job_id}."""

    job_id: str
    query: str
    status: Literal[
        "queued",
        "running",
        "awaiting_approval",
        "refuted",
        "completed",
        "failed",
    ]
    domain_tag: str | None = None
    plausibility_verdict: Literal["plausible", "refuted"] | None = None
    refutation_summary: str | None = None
    prisma_metrics: PRISMAFunnelMetrics | None = None
    sources: list[SourceRecord] = Field(default_factory=list)
    claims: list[VerifiedClaim] = Field(default_factory=list)
    report_markdown: str | None = None
    critic_loops_used: int = 0


class GraphNode(BaseModel):
    """Node in the D3.js citation and patent landscape network."""

    id: str
    label: str
    node_type: Literal["academic", "patent", "author"]
    year: int | None = None
    verified: bool = True


class GraphEdge(BaseModel):
    """Directed edge in the D3.js citation and patent network."""

    source: str
    target: str
    relation: Literal["cites", "authored_by", "prior_art_overlap"]


class GraphResponse(BaseModel):
    """Citation and patent network payload for D3.js."""

    nodes: list[GraphNode] = Field(default_factory=list)
    edges: list[GraphEdge] = Field(default_factory=list)


class SSEEvent(BaseModel):
    """Standard telemetry event frame emitted over SSE."""

    event_id: str
    job_id: str
    timestamp: datetime
    type: str
    stage: str
    payload: dict[str, Any] = Field(default_factory=dict)
