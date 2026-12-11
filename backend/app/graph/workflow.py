"""LangGraph StateGraph skeleton for VERITAS (Phase 0 scaffold)."""

from langgraph.graph import END, START, StateGraph

from app.graph.state import ResearchState


def plausibility_node(state: ResearchState) -> dict:
    """Phase 0 stub: marks valid scaffold queries plausible (replaced in Phase 1)."""
    return {
        "domain_tag": "general",
        "plausibility_verdict": "plausible",
        "refutation_summary": None,
    }


def prisma_node(state: ResearchState) -> dict:
    """Phase 0 stub: prepares initial PRISMA query structure."""
    query = state["query"]
    return {
        "sub_questions": [f"What are the primary methods and empirical gaps in {query}?"],
        "boolean_queries": [f'"{query}"'],
        "inclusion_criteria": [
            f"Published between {state['config'].get('year_from', 2020)} "
            f"and {state['config'].get('year_to', 2026)}"
        ],
        "exclusion_criteria": ["Unverified links or mismatched Crossref DOIs"],
    }


def route_after_plausibility(state: ResearchState) -> str:
    """Halt pipeline immediately if premise plausibility is refuted."""
    if state.get("plausibility_verdict") == "refuted":
        return END
    return "prisma"


def build_veritas_graph():
    """Compile the Phase 0 LangGraph skeleton ready for Phase 1 agent nodes."""
    builder = StateGraph(ResearchState)
    builder.add_node("plausibility", plausibility_node)
    builder.add_node("prisma", prisma_node)

    builder.add_edge(START, "plausibility")
    builder.add_conditional_edges(
        "plausibility",
        route_after_plausibility,
        {"prisma": "prisma", END: END},
    )
    builder.add_edge("prisma", END)
    return builder.compile()
