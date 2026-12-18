"""LangGraph StateGraph for VERITAS.

Flow: Plausibility -> PRISMA -> Discovery -> Zero-Trust Verification.
"""

from langgraph.graph import END, START, StateGraph

from app.agents.plausibility import run_plausibility_check
from app.agents.prisma import build_prisma_plan
from app.connectors.academic import search_academic_sources
from app.core.config import get_settings
from app.graph.state import ResearchState
from app.schemas.research import PRISMAFunnelMetrics, SourceRecord
from app.verification.verifier import verify_sources


async def plausibility_node(state: ResearchState) -> dict:
    """Agent 1: Validate premise against Wikidata, NCBI Taxonomy, and axioms."""
    enable_network = bool(state.get("config", {}).get("enable_network", True))
    res = await run_plausibility_check(state["query"], enable_network=enable_network)
    return {
        "domain_tag": res.domain_tag,
        "plausibility_verdict": res.verdict,
        "ontological_evidence": [e.to_dict() for e in res.evidence],
        "refutation_summary": res.refutation_summary,
    }


def prisma_node(state: ResearchState) -> dict:
    """Agent 2: Generate PRISMA 2020 Boolean queries, sub-questions, and screening rules."""
    cfg = state.get("config", {})
    plan = build_prisma_plan(
        query=state["query"],
        domain_tag=state.get("domain_tag", "general"),
        year_from=int(cfg.get("year_from", 2020)),
        year_to=int(cfg.get("year_to", 2026)),
        requested_sources=cfg.get("sources"),
        ontological_evidence=state.get("ontological_evidence"),
    )
    return {
        "active_connectors": plan.active_connectors,
        "sub_questions": plan.sub_questions,
        "boolean_queries": plan.boolean_queries,
        "arxiv_search_query": plan.arxiv_search_query,
        "openalex_search_query": plan.openalex_search_query,
        "inclusion_criteria": plan.inclusion_criteria,
        "exclusion_criteria": plan.exclusion_criteria,
    }


async def discovery_node(state: ResearchState) -> dict:
    """Agent 3: Concurrently retrieve and deduplicate academic works."""
    cfg = state.get("config", {})
    enable_network = bool(cfg.get("enable_network", True))
    settings = get_settings()

    records, counts, dup_count = await search_academic_sources(
        arxiv_query=state.get("arxiv_search_query") or state["query"],
        openalex_query=state.get("openalex_search_query") or state["query"],
        year_from=int(cfg.get("year_from", 2020)),
        year_to=int(cfg.get("year_to", 2026)),
        max_papers=int(cfg.get("max_papers", 20)),
        domain_tag=state.get("domain_tag", "general"),
        mailto=settings.crossref_mailto,
        enable_network=enable_network,
    )

    total_raw = sum(counts.values())
    metrics = PRISMAFunnelMetrics(
        identified_by_source=counts,
        total_identified=total_raw,
        duplicates_removed=dup_count,
        records_screened=len(records),
        total_included=len(records),
    )
    return {
        "raw_sources": [r.model_dump(mode="json") for r in records],
        "prisma_metrics": metrics.model_dump(),
    }


async def verification_node(state: ResearchState) -> dict:
    """Agent 5: Zero-Trust HTTP 200 and Crossref DOI verification gate."""
    cfg = state.get("config", {})
    enable_network = bool(cfg.get("enable_network", True))
    settings = get_settings()

    candidates = [SourceRecord(**item) for item in state.get("raw_sources", [])]
    verified, purged = await verify_sources(
        candidates,
        mailto=settings.crossref_mailto,
        enable_network=enable_network,
    )

    metrics = PRISMAFunnelMetrics(**(state.get("prisma_metrics") or {}))
    metrics.purged_unverified = len(purged)
    metrics.total_included = len(verified)
    if purged:
        reasons: dict[str, int] = {}
        for item in purged:
            key = item.purge_reason or "verification_failed"
            reasons[key] = reasons.get(key, 0) + 1
        metrics.excluded_eligibility = reasons

    return {
        "verified_sources": [r.model_dump(mode="json") for r in verified],
        "purged_sources": [r.model_dump(mode="json") for r in purged],
        "prisma_metrics": metrics.model_dump(),
    }


def route_after_plausibility(state: ResearchState) -> str:
    """Halt pipeline immediately if premise plausibility is refuted."""
    if state.get("plausibility_verdict") == "refuted":
        return END
    return "prisma"


def route_after_prisma(state: ResearchState) -> str:
    """Pause before discovery when human checkpoint is enabled and unapproved."""
    cfg = state.get("config", {})
    if cfg.get("human_checkpoint") and not cfg.get("checkpoint_approved"):
        return END
    return "discovery"


def build_veritas_graph():
    """Compile the automated VERITAS LangGraph workflow."""
    builder = StateGraph(ResearchState)
    builder.add_node("plausibility", plausibility_node)
    builder.add_node("prisma", prisma_node)
    builder.add_node("discovery", discovery_node)
    builder.add_node("verification", verification_node)

    builder.add_edge(START, "plausibility")
    builder.add_conditional_edges(
        "plausibility",
        route_after_plausibility,
        {"prisma": "prisma", END: END},
    )
    builder.add_conditional_edges(
        "prisma",
        route_after_prisma,
        {"discovery": "discovery", END: END},
    )
    builder.add_edge("discovery", "verification")
    builder.add_edge("verification", END)
    return builder.compile()
