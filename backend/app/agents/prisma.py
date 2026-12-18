"""Agent 2: Methodology & PRISMA 2020 Protocol Agent + Domain Capability Router."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

CAPABILITY_MAP: dict[str, list[str]] = {
    "biomedical": ["europepmc", "crossref", "arxiv", "openalex", "pubmed"],
    "cs_ai": ["arxiv", "crossref", "openalex", "semantic_scholar", "uspto"],
    "hardware_ip": ["crossref", "uspto", "google_patents", "openalex", "arxiv"],
    "general": ["arxiv", "crossref", "openalex"],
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


def _extract_ncbi_scientific_name(ontological_evidence: list[dict] | None) -> str | None:
    """Return scientific taxon name from Agent 1 NCBI evidence when available."""
    for item in ontological_evidence or []:
        if item.get("source") == "NCBI Taxonomy":
            label = str(item.get("label") or "").strip()
            if label:
                return label
    return None


def build_prisma_plan(
    query: str,
    domain_tag: str,
    year_from: int = 2020,
    year_to: int = 2026,
    requested_sources: list[str] | None = None,
    ontological_evidence: list[dict] | None = None,
    *,
    sort_by: str = "relevance",
    min_citations: int = 0,
    open_access_only: bool = False,
    english_only: bool = False,
) -> PRISMAPlan:
    """Generate PRISMA 2020 sub-questions, Boolean queries, and screening rules."""
    clean_topic = query.strip()
    keywords = _clean_keywords(clean_topic)
    primary = keywords[0]
    secondary = " ".join(keywords[1:4]) if len(keywords) > 1 else ""
    scientific_name = _extract_ncbi_scientific_name(ontological_evidence)

    domain_connectors = CAPABILITY_MAP.get(domain_tag, CAPABILITY_MAP["general"])
    if requested_sources:
        # Always include keyless crossref/openalex/europepmc backbone as needed
        backbone = {"crossref", "openalex"}
        if domain_tag == "biomedical":
            backbone.add("europepmc")
        allowed = set(requested_sources) | backbone
        active = [c for c in domain_connectors if c in allowed] or ["arxiv", "crossref"]
    else:
        active = domain_connectors

    if len(keywords) == 1:
        use_sci = domain_tag == "biomedical" and bool(scientific_name)
        focus_term = scientific_name if (use_sci and scientific_name) else primary
        sub_questions = [
            f"What are the foundational scientific studies and taxonomies involving {focus_term}?",
            f"What methodologies, datasets, or clinical benchmarks focus on {focus_term}?",
            f"What research gaps and commercial applications exist around {focus_term}?",
        ]
        boolean_queries = [
            f'("{focus_term}") AND ("survey" OR "benchmark" OR "framework")',
            f'("{focus_term}") AND ("genetics" OR "behavior" OR "imaging" OR "application")',
        ]
        if domain_tag == "biomedical" and scientific_name:
            arxiv_q = f'(all:"{scientific_name}" OR (cat:q-bio* AND all:{primary}))'
            general_q = scientific_name
        else:
            arxiv_q = f"all:{primary}"
            general_q = primary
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
        general_q = " ".join(keywords[:5])

    inclusion_criteria = [
        f"Published between {year_from} and {year_to}",
        "Peer-reviewed article, preprint, or registered technical specification",
        "Substantive title and abstract alignment with the research topic",
    ]
    if min_citations > 0:
        inclusion_criteria.append(f"Minimum citation count >= {min_citations}")
    if open_access_only:
        inclusion_criteria.append("Open-Access license or verified OA PDF link required")
    if english_only:
        inclusion_criteria.append("English-language publications only")
    if sort_by == "most_cited":
        inclusion_criteria.append("Ranked by highest reported citation count")
    elif sort_by == "newest":
        inclusion_criteria.append("Ranked by newest publication year")

    exclusion_criteria = [
        "Duplicate record across academic or patent indices",
        "Unverified URL, HTTP != 200, or mismatched Crossref metadata",
        "Insufficient methodological or empirical detail",
    ]
    if min_citations > 0:
        exclusion_criteria.append(f"Citation count below {min_citations} or unreported")
    if open_access_only:
        exclusion_criteria.append("Closed-access records without verifiable OA license or PDF")
    if english_only:
        exclusion_criteria.append("Non-English language metadata or non-Latin script records")

    return PRISMAPlan(
        domain_tag=domain_tag,
        active_connectors=active,
        sub_questions=sub_questions,
        boolean_queries=boolean_queries,
        arxiv_search_query=arxiv_q,
        openalex_search_query=general_q,
        inclusion_criteria=inclusion_criteria,
        exclusion_criteria=exclusion_criteria,
    )
