"""Agent 1: Ontological Plausibility & Sanity Gatekeeper (100% free & keyless).

Validates queries against Wikidata and NCBI Taxonomy before any literature
retrieval begins, intercepting biological or physical impossibilities.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import httpx

WIKIDATA_SEARCH_URL = "https://www.wikidata.org/w/api.php"
WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"
NCBI_ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
NCBI_ESUMMARY_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"

USER_AGENT = "VERITAS-Research-Bot/0.1 (https://github.com/Code-Blooded-CS/VERITAS)"

# Known viviparous mammals (canonical fallback if offline or rate-limited)
KNOWN_MAMMALS = {
    "cat": ("Felis catus", "9685", "Q146"),
    "cats": ("Felis catus", "9685", "Q146"),
    "feline": ("Felidae", "9681", "Q25265"),
    "dog": ("Canis lupus familiaris", "9615", "Q144"),
    "elephant": ("Elephantidae", "9780", "Q7378"),
    "elephants": ("Elephantidae", "9780", "Q7378"),
    "whale": ("Cetacea", "9721", "Q160"),
    "human": ("Homo sapiens", "9606", "Q5"),
    "cow": ("Bos taurus", "9913", "Q830"),
    "lion": ("Panthera leo", "9689", "Q140"),
    "tiger": ("Panthera tigris", "9694", "Q19939"),
    "bat": ("Chiroptera", "9397", "Q28425"),
    "mouse": ("Mus musculus", "10090", "Q83310"),
}

# Monotremes ARE egg-laying mammals — must NOT be falsely refuted!
EGG_LAYING_MAMMALS = {"platypus", "echidna", "ornithorhynchus", "tachyglossus", "monotreme"}

EGG_HATCH_PATTERN = re.compile(
    r"\b(hatch(?:es|ed|ing)?|lay(?:s|ing)?|laid)\b.*\b(egg|eggs)\b"
    r"|\b(egg|eggs)\b.*\b(hatch(?:es|ed|ing)?|lay(?:s|ing)?)\b",
    re.IGNORECASE,
)

PHYSICS_IMPOSSIBLE_PATTERNS: list[tuple[re.Pattern[str], str, str]] = [
    (
        re.compile(r"\bperpetual\s+motion\b|\bover[- ]?unity\b", re.IGNORECASE),
        "Contradicts the First and Second Laws of Thermodynamics (conservation of energy "
        "and entropy increase prohibit self-sustaining perpetual motion or net energy creation).",
        "Wikidata: Laws of Thermodynamics (Q177045)",
    ),
    (
        re.compile(
            r"\bphotosynthesis\b.*\b(iron|steel|copper|gold|metal|ingot|rock)\b"
            r"|\b(iron|steel|copper|gold|metal|ingot)\b.*\bphotosynthesis\b",
            re.IGNORECASE,
        ),
        "Inorganic metals lack chlorophyll pigments, photosystems, and cellular structures "
        "required for biological photosynthesis.",
        "Wikidata: Photosynthesis (Q11982) / Chlorophyll (Q43177)",
    ),
    (
        re.compile(
            r"\bdna\s+replication\b.*\bwithout\s+(enzymes?|polymerase|catalysts?)\b",
            re.IGNORECASE,
        ),
        "Non-enzymatic template-directed DNA replication in inert substrates lacks "
        "polymerase catalysis and biochemical nucleotide triphosphate machinery.",
        "Wikidata: DNA replication (Q130996)",
    ),
]


@dataclass
class OntologicalEvidence:
    """Grounded fact retrieved from Wikidata or NCBI Taxonomy."""

    source: str
    identifier: str
    label: str
    detail: str

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "identifier": self.identifier,
            "label": self.label,
            "detail": self.detail,
        }


@dataclass
class PlausibilityResult:
    """Output of Agent 1 Ontological Plausibility Gatekeeper."""

    verdict: str  # "plausible" | "refuted"
    domain_tag: str  # "biomedical" | "cs_ai" | "hardware_ip" | "general"
    confidence: float
    evidence: list[OntologicalEvidence] = field(default_factory=list)
    refutation_summary: str | None = None


def classify_domain(query: str) -> str:
    """Classify research query into a capability-router domain tag."""
    q = query.lower()
    if any(
        kw in q
        for kw in (
            "bio",
            "gene",
            "dna",
            "rna",
            "protein",
            "medical",
            "clinical",
            "cell",
            "cancer",
            "virus",
            "animal",
            "mammal",
            "feline",
            "cat",
            "elephant",
            "egg",
            "species",
            "health",
        )
    ):
        return "biomedical"
    if any(
        kw in q
        for kw in (
            "patent",
            "circuit",
            "chip",
            "photonic",
            "hardware",
            "fpga",
            "asic",
            "battery",
            "antenna",
            "sensor",
            "semiconductor",
        )
    ):
        return "hardware_ip"
    if any(
        kw in q
        for kw in (
            "llm",
            "transformer",
            "neural",
            "federated",
            "machine learning",
            "deep learning",
            "algorithm",
            "nlp",
            "rag",
            "agent",
        )
    ):
        return "cs_ai"
    return "general"


def _extract_candidate_terms(query: str) -> list[str]:
    """Extract meaningful noun-like keywords from a query for taxonomy lookup."""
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
        "without",
        "how",
        "why",
        "what",
        "systematic",
        "review",
        "study",
        "studies",
        "research",
        "analysis",
        "about",
        "hatching",
        "hatch",
        "laying",
        "lay",
        "egg",
        "eggs",
    }
    tokens = re.findall(r"[a-zA-Z]{3,}", query.lower())
    seen: list[str] = []
    for tok in tokens:
        if tok not in stop and tok not in seen:
            seen.append(tok)
    return seen[:4]


async def lookup_wikidata(term: str, client: httpx.AsyncClient) -> OntologicalEvidence | None:
    """Query free Wikidata entity search API for a concept or organism."""
    try:
        resp = await client.get(
            WIKIDATA_SEARCH_URL,
            params={
                "action": "wbsearchentities",
                "search": term,
                "language": "en",
                "format": "json",
                "limit": 1,
            },
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        results = resp.json().get("search", [])
        if not results:
            return None
        top = results[0]
        return OntologicalEvidence(
            source="Wikidata",
            identifier=top.get("id", ""),
            label=top.get("label", term),
            detail=top.get("description", "Matched Wikidata entity"),
        )
    except Exception:
        return None


async def lookup_ncbi_taxonomy(
    term: str, client: httpx.AsyncClient
) -> OntologicalEvidence | None:
    """Query free NCBI Taxonomy E-utilities for biological classification."""
    try:
        search_resp = await client.get(
            NCBI_ESEARCH_URL,
            params={"db": "taxonomy", "term": term, "retmode": "json", "retmax": 1},
            headers={"User-Agent": USER_AGENT},
        )
        search_resp.raise_for_status()
        id_list = search_resp.json().get("esearchresult", {}).get("idlist", [])
        if not id_list:
            return None
        tax_id = id_list[0]
        sum_resp = await client.get(
            NCBI_ESUMMARY_URL,
            params={"db": "taxonomy", "id": tax_id, "retmode": "json"},
            headers={"User-Agent": USER_AGENT},
        )
        sum_resp.raise_for_status()
        doc = sum_resp.json().get("result", {}).get(tax_id, {})
        sci_name = doc.get("scientificname", term)
        rank = doc.get("rank", "taxon")
        division = doc.get("division", "")
        return OntologicalEvidence(
            source="NCBI Taxonomy",
            identifier=f"txid:{tax_id}",
            label=sci_name,
            detail=f"Rank: {rank}" + (f" | Division: {division}" if division else ""),
        )
    except Exception:
        return None


async def run_plausibility_check(
    query: str,
    *,
    enable_network: bool = True,
    client: httpx.AsyncClient | None = None,
) -> PlausibilityResult:
    """Evaluate query plausibility using Wikidata, NCBI Taxonomy, and scientific rules."""
    domain_tag = classify_domain(query)
    evidence: list[OntologicalEvidence] = []
    terms = _extract_candidate_terms(query)
    tokens_lower = set(re.findall(r"[a-zA-Z]+", query.lower()))

    # 1. Check physical / biochemical impossibility axioms
    for pattern, reason, citation in PHYSICS_IMPOSSIBLE_PATTERNS:
        if pattern.search(query):
            evidence.append(
                OntologicalEvidence(
                    source="Scientific Axiom",
                    identifier=citation,
                    label="Physical / Biochemical Constraint",
                    detail=reason,
                )
            )
            return PlausibilityResult(
                verdict="refuted",
                domain_tag=domain_tag,
                confidence=0.98,
                evidence=evidence,
                refutation_summary=(
                    f"Premise Refuted: {reason} (Reference: {citation}). "
                    "Downstream literature retrieval was halted to prevent hallucinated synthesis."
                ),
            )

    # 2. Live Wikidata + NCBI Taxonomy lookup for extracted concepts (keyless, free)
    if enable_network and terms:
        owns_client = client is None
        http_client = client or httpx.AsyncClient(timeout=6.0)
        try:
            primary_term = terms[0]
            wd = await lookup_wikidata(primary_term, http_client)
            if wd:
                evidence.append(wd)
            if domain_tag == "biomedical":
                ncbi = await lookup_ncbi_taxonomy(primary_term, http_client)
                if ncbi:
                    evidence.append(ncbi)
        finally:
            if owns_client:
                await http_client.aclose()

    # 3. Enrich with canonical mammalian knowledge if live lookup returned nothing
    matched_mammal: tuple[str, str, str] | None = None
    for tok in tokens_lower:
        if tok in KNOWN_MAMMALS:
            matched_mammal = KNOWN_MAMMALS[tok]
            if not any(e.source == "NCBI Taxonomy" for e in evidence):
                evidence.append(
                    OntologicalEvidence(
                        source="NCBI Taxonomy",
                        identifier=f"txid:{matched_mammal[1]}",
                        label=matched_mammal[0],
                        detail="Class: Mammalia (placental viviparous mammal)",
                    )
                )
            if not any(e.source == "Wikidata" for e in evidence):
                evidence.append(
                    OntologicalEvidence(
                        source="Wikidata",
                        identifier=matched_mammal[2],
                        label=matched_mammal[0],
                        detail="Instance/taxon of Mammalia (Q7377)",
                    )
                )
            break

    # 4. Biological reproduction contradiction check (Viviparous mammal vs. egg hatching)
    is_monotreme = bool(tokens_lower & EGG_LAYING_MAMMALS)
    mentions_mammal_from_evidence = any(
        "mammal" in (e.detail + " " + e.label).lower() for e in evidence
    )
    if EGG_HATCH_PATTERN.search(query) and not is_monotreme and (
        matched_mammal is not None or mentions_mammal_from_evidence
    ):
        taxon_label = matched_mammal[0] if matched_mammal else "Mammalia"
        summary = (
            f"Premise Refuted: '{taxon_label}' belongs to Class Mammalia (viviparous placental "
            "mammals that give birth to live young rather than laying or hatching eggs; "
            "only monotremes such as platypus and echidna are oviparous). "
            "Downstream literature retrieval was halted to prevent pseudoscientific hallucinations."
        )
        return PlausibilityResult(
            verdict="refuted",
            domain_tag="biomedical",
            confidence=0.97,
            evidence=evidence,
            refutation_summary=summary,
        )

    return PlausibilityResult(
        verdict="plausible",
        domain_tag=domain_tag,
        confidence=0.92 if evidence else 0.80,
        evidence=evidence,
        refutation_summary=None,
    )
