"""LangGraph ResearchState definition aligned with docs/04-API-AND-DATA-CONTRACTS.md."""

from operator import add
from typing import Annotated, TypedDict


class ResearchState(TypedDict):
    """Shared typed state passed across all VERITAS LangGraph nodes."""

    job_id: str
    query: str
    config: dict
    domain_tag: str
    plausibility_verdict: str
    ontological_evidence: list[dict]
    refutation_summary: str | None
    sub_questions: list[str]
    boolean_queries: list[str]
    arxiv_search_query: str
    openalex_search_query: str
    active_connectors: list[str]
    inclusion_criteria: list[str]
    exclusion_criteria: list[str]
    raw_sources: Annotated[list[dict], add]
    verified_sources: list[dict]
    purged_sources: Annotated[list[dict], add]
    prisma_metrics: dict
    draft_claims: list[dict]
    report_markdown: str
    critic_feedback: dict
    loop_count: int
