"""Agent 2: Methodology & PRISMA 2020 Protocol Agent + Domain Capability Router."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CAPABILITY_MAP: dict[str, list[str]] = {
    "biomedical": ["arxiv", "openalex", "pubmed", "crossref"],
    "cs_ai": ["arxiv", "openalex", "semantic_scholar", "uspto"],
    "hardware_ip": ["uspto", "google_patents", "openalex", "crossref"],
    "general": ["arxiv", "openalex", "crossref"],
}


@dataclass
class PRISMAPlan:
    """Structured PRISMA 2020 search and screening protocol."""

    domain_tag: str
    active_connectors: list[str]
    sub_questions: list[str]
    boolean_queries: list[str]
    arxiv_search_query: str
    openalex_search_query: str
    inclusion_criteria: list[str] = field(default_factory=list)
    exclusion_criteria: list[str] = field(default_factory=list)


def _clean_keywords(query: str) -> list[str]:
    stop = {
        "a",
        "an",
        "the",
        "of",
        "in",
        "on",
        "for",
        "and",
        "or",
        "to",
        "with",
        "using",
        "systematic",
        "review",
        "study",
        "survey",
        "analysis",
        "research",
    }
    words = re.findall(r"[a-zA-Z0-9-]+", query.lower())
    keywords: list[str] = []
    for w in words:
        if w not in stop and len(w) >= 2 and w not in keywords:
            keywords.append(w)
    return keywords or [query.strip().lower()]


def build_prisma_plan(
    query: str,
    domain_tag: str,
    year_from: int = 2020,
    year_to: int = 2026,
    requested_sources: list[str] | None = None,
) -> PRISMAPlan:
    """Generate PRISMA 2020 sub-questions, Boolean queries, and screening rules."""
    clean_topic = query.strip()
    keywords = _clean_keywords(clean_topic)
    primary = keywords[0]
    secondary = " ".join(keywords[1:4]) if len(keywords) > 1 else ""

    # Capability routing: intersect domain connectors with user-enabled sources if provided
    domain_connectors = CAPABILITY_MAP.get(domain_tag, CAPABILITY_MAP["general"])
    if requested_sources:
        # Always include openalex as keyless academic backbone alongside requested sources
        allowed = set(requested_sources) | {"openalex"}
        active = [c for c in domain_connectors if c in allowed] or ["arxiv", "openalex"]
    else:
        active = domain_connectors

    if len(keywords) == 1:
        sub_questions = [
            f"What are the foundational scientific studies and taxonomies involving {primary}?",
            f"What methodologies, datasets, or clinical benchmarks focus on {primary}?",
            f"What research gaps and commercial applications exist around {primary}?",
        ]
        boolean_queries = [
            f'("{primary}") AND ("survey" OR "benchmark" OR "framework")',
            f'("{primary}") AND ("genetics" OR "behavior" OR "imaging" OR "application")',
        ]
        arxiv_q = f"all:{primary}"
        openalex_q = primary
    else:
        joined_and = " AND ".join(f'"{kw}"' for kw in keywords[:4])
        sub_questions = [
            f"What core architectures and methodologies address {clean_topic}?",
            f"How do empirical benchmarks compare performance and limitations in {clean_topic}?",
            f"What open challenges and patentable prior-art gaps remain in {clean_topic}?",
        ]
        boolean_queries = [
            joined_and,
            f'("{primary}") AND ("{secondary}") AND ("evaluation" OR "benchmark")',
        ]
        arxiv_q = " AND ".join(f"all:{kw}" for kw in keywords[:4])
        openalex_q = " ".join(keywords[:5])

    inclusion_criteria = [
        f"Published between {year_from} and {year_to}",
        "Peer-reviewed article, preprint, or registered technical specification",
        "Substantive title and abstract alignment with the research topic",
    ]
    exclusion_criteria = [
        "Duplicate record across academic or patent indices",
        "Unverified URL, HTTP != 200, or mismatched Crossref metadata",
        "Insufficient methodological or empirical detail",
    ]

    return PRISMAPlan(
        domain_tag=domain_tag,
        active_connectors=active,
        sub_questions=sub_questions,
        boolean_queries=boolean_queries,
        arxiv_search_query=arxiv_q,
        openalex_search_query=openalex_q,
        inclusion_criteria=inclusion_criteria,
        exclusion_criteria=exclusion_criteria,
    )
