"""Relational database models aligned with docs/04-API-AND-DATA-CONTRACTS.md."""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Declarative base for VERITAS ORM models."""


class ResearchJobORM(Base):
    """Persisted research job lifecycle, PRISMA counts, and final synthesis."""

    __tablename__ = "research_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    query: Mapped[str] = mapped_column(Text, nullable=False)
    config_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    domain_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    plausibility_verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    refutation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    prisma_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    report_md: Mapped[str | None] = mapped_column(Text, nullable=True)
    critic_loops_used: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class SourceORM(Base):
    """Audit ledger of verified and purged academic/patent sources."""

    __tablename__ = "sources"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.id"), index=True)
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    doi_or_patent_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    authors_json: Mapped[list] = mapped_column(JSON, default=list)
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    citation_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    venue_or_office: Mapped[str | None] = mapped_column(String(256), nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    pdf_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    abstract: Mapped[str] = mapped_column(Text, default="")
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    crossref_matched: Mapped[bool] = mapped_column(Boolean, default=False)
    title_similarity: Mapped[float | None] = mapped_column(Float, nullable=True)
    verification_status: Mapped[str] = mapped_column(String(32), default="pending")
    purge_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    license_tag: Mapped[str] = mapped_column(String(64), default="Unknown")
    prisma_stage: Mapped[str] = mapped_column(String(32), default="identified")
    exclusion_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    pdf_local_path: Mapped[str | None] = mapped_column(Text, nullable=True)


class ClaimORM(Base):
    """Provenance-linked synthesized claim stored per job."""

    __tablename__ = "claims"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.id"), index=True)
    section_id: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    citations_json: Mapped[list] = mapped_column(JSON, default=list)
    min_entailment: Mapped[float] = mapped_column(Float, default=0.0)
    ngram_overlap: Mapped[float] = mapped_column(Float, default=0.0)


class AuditEventORM(Base):
    """Immutable telemetry and verification timeline per research job."""

    __tablename__ = "audit_events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("research_jobs.id"), index=True)
    stage: Mapped[str] = mapped_column(String(64), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
