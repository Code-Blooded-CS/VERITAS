"""LangGraph StateGraph for VERITAS.

Flow: Plausibility -> PRISMA -> Discovery -> Verification -> Synthesizer <-> Critic.
"""

from langgraph.graph import END, START, StateGraph

from app.agents.critic import evaluate_draft
from app.agents.plausibility import run_plausibility_check
from app.agents.prisma import build_prisma_plan
from app.agents.synthesizer import synthesize_verified_corpus
from app.connectors.academic import (
    _normalize_title,
    apply_prisma_constraints,
    search_academic_sources,
)
from app.core.config import get_settings
from app.graph.state import ResearchState
from app.schemas.research import PRISMAFunnelMetrics, SourceRecord, VerifiedClaim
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
        sort_by=str(cfg.get("sort_by", "relevance")),
        min_citations=int(cfg.get("min_citations", 0)),
        open_access_only=bool(cfg.get("open_access_only", False)),
        english_only=bool(cfg.get("english_only", False)),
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

    critic_fb = state.get("critic_feedback") or {}
    gap_queries = critic_fb.get("gap_queries") or []
    arxiv_q = gap_queries[0] if gap_queries else (state.get("arxiv_search_query") or state["query"])
    oa_q = gap_queries[0] if gap_queries else (state.get("openalex_search_query") or state["query"])

    constraint_metrics: dict[str, int] = {}
    records, counts, dup_count = await search_academic_sources(
        arxiv_query=arxiv_q,
        openalex_query=oa_q,
        year_from=int(cfg.get("year_from", 2020)),
        year_to=int(cfg.get("year_to", 2026)),
        max_papers=int(cfg.get("max_papers", 20)),
        domain_tag=state.get("domain_tag", "general"),
        mailto=settings.crossref_mailto,
        enable_network=enable_network,
        sort_by=str(cfg.get("sort_by", "relevance")),
        min_citations=int(cfg.get("min_citations", 0)),
        open_access_only=bool(cfg.get("open_access_only", False)),
        english_only=bool(cfg.get("english_only", False)),
        metrics_out=constraint_metrics,
    )

    # Deduplicate newly retrieved records against prior loops in raw_sources
    existing_raw = state.get("raw_sources", [])
    seen_dois = {str(r.get("doi")).lower() for r in existing_raw if r.get("doi")}
    seen_titles = {_normalize_title(str(r.get("title", ""))) for r in existing_raw}

    new_records: list[SourceRecord] = []
    for rec in records:
        doi_k = rec.doi.lower() if rec.doi else None
        title_k = _normalize_title(rec.title)
        if (doi_k and doi_k in seen_dois) or (title_k and title_k in seen_titles):
            dup_count += 1
            continue
        if doi_k:
            seen_dois.add(doi_k)
        if title_k:
            seen_titles.add(title_k)
        new_records.append(rec)

    prev_metrics = PRISMAFunnelMetrics(**(state.get("prisma_metrics") or {}))
    merged_by_src = dict(prev_metrics.identified_by_source)
    for k, v in counts.items():
        merged_by_src[k] = merged_by_src.get(k, 0) + v

    metrics = PRISMAFunnelMetrics(
        identified_by_source=merged_by_src,
        total_identified=prev_metrics.total_identified + sum(counts.values()),
        purged_unverified=prev_metrics.purged_unverified,
        duplicates_removed=prev_metrics.duplicates_removed + dup_count,
        records_screened=len(existing_raw) + len(new_records),
        excluded_screening=(
            prev_metrics.excluded_screening + constraint_metrics.get("screened_out", 0)
        ),
        excluded_eligibility=prev_metrics.excluded_eligibility,
        total_included=len(state.get("verified_sources", [])) + len(new_records),
    )
    return {
        "raw_sources": [r.model_dump(mode="json") for r in new_records],
        "prisma_metrics": metrics.model_dump(),
    }


async def verification_node(state: ResearchState) -> dict:
    """Agent 5: Zero-Trust HTTP 200 and Crossref DOI verification gate."""
    cfg = state.get("config", {})
    enable_network = bool(cfg.get("enable_network", True))
    settings = get_settings()

    prev_verified = [SourceRecord(**item) for item in state.get("verified_sources", [])]
    prev_purged = [SourceRecord(**item) for item in state.get("purged_sources", [])]
    checked_ids = {s.source_id for s in prev_verified} | {s.source_id for s in prev_purged}

    unchecked = [
        SourceRecord(**item)
        for item in state.get("raw_sources", [])
        if item.get("source_id") not in checked_ids
    ]

    if unchecked:
        newly_verified, newly_purged = await verify_sources(
            unchecked,
            mailto=settings.crossref_mailto,
            enable_network=enable_network,
        )
    else:
        newly_verified, newly_purged = [], []

    all_verified = prev_verified + newly_verified
    all_purged = prev_purged + newly_purged

    metrics = PRISMAFunnelMetrics(**(state.get("prisma_metrics") or {}))
    metrics.purged_unverified = len(all_purged)
    metrics.total_included = len(all_verified)
    if all_purged:
        reasons: dict[str, int] = {}
        for item in all_purged:
            key = item.purge_reason or "verification_failed"
            reasons[key] = reasons.get(key, 0) + 1
        metrics.excluded_eligibility = reasons

    return {
        "verified_sources": [r.model_dump(mode="json") for r in all_verified],
        "purged_sources": [r.model_dump(mode="json") for r in newly_purged],
        "prisma_metrics": metrics.model_dump(),
    }


async def synthesizer_node(state: ResearchState) -> dict:
    """Agent 7: Draft grounded claims and structured review from verified sources."""
    cfg = state.get("config", {})
    settings = get_settings()

    verified = [SourceRecord(**item) for item in state.get("verified_sources", [])]
    purged = [SourceRecord(**item) for item in state.get("purged_sources", [])]
    sort_by = str(cfg.get("sort_by", "relevance"))
    if sort_by in {"most_cited", "newest"}:
        verified, _ = apply_prisma_constraints(verified, sort_by=sort_by)
        purged, _ = apply_prisma_constraints(purged, sort_by=sort_by)
    enable_ollama = bool(cfg.get("enable_ollama", False))

    claims, report_md = await synthesize_verified_corpus(
        query=state["query"],
        domain_tag=state.get("domain_tag", "general"),
        sub_questions=state.get("sub_questions", []),
        boolean_queries=state.get("boolean_queries", []),
        ontological_evidence=state.get("ontological_evidence", []),
        verified_sources=verified,
        purged_sources=purged,
        prisma_metrics=state.get("prisma_metrics", {}),
        ollama_base_url=settings.ollama_base_url,
        ollama_model=settings.ollama_model,
        enable_ollama=enable_ollama,
    )
    return {
        "draft_claims": [c.model_dump(mode="json") for c in claims],
        "report_markdown": report_md,
    }


def critic_node(state: ResearchState) -> dict:
    """Agent 8: Audit claim entailment >= 0.90 and trigger targeted retry if needed."""
    cfg = state.get("config", {})
    settings = get_settings()
    max_loops = int(cfg.get("max_critic_loops", settings.max_critic_loops))
    loop_count = int(state.get("loop_count", 0))

    verified = [SourceRecord(**item) for item in state.get("verified_sources", [])]
    claims = [VerifiedClaim(**item) for item in state.get("draft_claims", [])]

    scored_claims, review = evaluate_draft(
        query=state["query"],
        claims=claims,
        verified_sources=verified,
        loop_count=loop_count,
        max_loops=max_loops,
        entailment_threshold=settings.nli_entailment_threshold,
    )

    next_loop_count = loop_count + 1 if review.action == "retry" else loop_count
    return {
        "draft_claims": [c.model_dump(mode="json") for c in scored_claims],
        "critic_feedback": review.to_dict(),
        "loop_count": next_loop_count,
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


def route_after_critic(state: ResearchState) -> str:
    """Loop back to discovery on Critic gaps, otherwise finalize."""
    action = (state.get("critic_feedback") or {}).get("action", "approve")
    if action == "retry":
        return "discovery"
    return END


def build_veritas_graph():
    """Compile the closed-loop VERITAS LangGraph workflow."""
    builder = StateGraph(ResearchState)
    builder.add_node("plausibility", plausibility_node)
    builder.add_node("prisma", prisma_node)
    builder.add_node("discovery", discovery_node)
    builder.add_node("verification", verification_node)
    builder.add_node("synthesizer", synthesizer_node)
    builder.add_node("critic", critic_node)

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
    builder.add_edge("verification", "synthesizer")
    builder.add_edge("synthesizer", "critic")
    builder.add_conditional_edges(
        "critic",
        route_after_critic,
        {"discovery": "discovery", END: END},
    )
    return builder.compile()
