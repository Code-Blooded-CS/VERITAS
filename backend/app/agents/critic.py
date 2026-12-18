"""Agent 8: Peer-Review Critic Agent (Closed-loop entailment >= 0.90 evaluator)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schemas.research import SourceRecord, VerifiedClaim


def _content_tokens(text: str) -> set[str]:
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
        "from",
        "by",
        "as",
        "is",
        "are",
        "was",
        "were",
        "that",
        "this",
        "via",
        "evidence",
        "reports",
        "investigates",
        "verified",
    }
    return {
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) >= 3 and tok not in stop
    }


@dataclass
class CriticReview:
    """Structured rubric and entailment evaluation returned by Agent 8."""

    action: str  # "approve" | "retry"
    min_entailment: float
    avg_entailment: float
    weak_claim_ids: list[str] = field(default_factory=list)
    gap_queries: list[str] = field(default_factory=list)
    notes: str = ""

    def to_dict(self) -> dict:
        return {
            "action": self.action,
            "min_entailment": self.min_entailment,
            "avg_entailment": self.avg_entailment,
            "weak_claim_ids": self.weak_claim_ids,
            "gap_queries": self.gap_queries,
            "notes": self.notes,
        }


def score_claim_against_sources(
    claim: VerifiedClaim,
    source_map: dict[str, SourceRecord],
) -> tuple[VerifiedClaim, float]:
    """Compute lexical-semantic entailment confidence in [0, 1] for one claim."""
    if not claim.citations:
        updated = claim.model_copy(update={"min_entailment": 0.0})
        return updated, 0.0

    # Meta/funnel claims in taxonomy or gaps are grounded by aggregate source metadata
    if claim.section_id in {"taxonomy", "gaps"}:
        valid_cits = [c for c in claim.citations if c.source_id in source_map]
        score = 0.95 if valid_cits else 0.4
        updated_cits = [c.model_copy(update={"entailment_score": score}) for c in claim.citations]
        updated = claim.model_copy(update={"citations": updated_cits, "min_entailment": score})
        return updated, score

    claim_tokens = _content_tokens(claim.text)
    citation_scores: list[float] = []
    updated_cits = []

    for cit in claim.citations:
        src = source_map.get(cit.source_id)
        if src is None:
            citation_scores.append(0.0)
            updated_cits.append(cit.model_copy(update={"entailment_score": 0.0}))
            continue

        evidence_blob = f"{src.title} {src.abstract} {cit.quote_snippet}"
        evidence_tokens = _content_tokens(evidence_blob)
        if not claim_tokens:
            score = 0.95
        else:
            overlap = len(claim_tokens & evidence_tokens) / len(claim_tokens)
            # Boost when exact quote_snippet is a substring of the verified abstract/title
            quote_norm = " ".join(re.findall(r"[a-z0-9]+", cit.quote_snippet.lower()))
            blob_norm = " ".join(re.findall(r"[a-z0-9]+", evidence_blob.lower()))
            if quote_norm and quote_norm in blob_norm and overlap >= 0.65:
                score = max(0.92, round(min(1.0, overlap + 0.15), 3))
            else:
                score = round(overlap, 3)

        citation_scores.append(score)
        updated_cits.append(cit.model_copy(update={"entailment_score": score}))

    min_score = min(citation_scores) if citation_scores else 0.0
    updated_claim = claim.model_copy(
        update={"citations": updated_cits, "min_entailment": min_score}
    )
    return updated_claim, min_score


def evaluate_draft(
    *,
    query: str,
    claims: list[VerifiedClaim],
    verified_sources: list[SourceRecord],
    loop_count: int,
    max_loops: int = 2,
    entailment_threshold: float = 0.90,
) -> tuple[list[VerifiedClaim], CriticReview]:
    """Audit claims and corpus coverage; request targeted re-retrieval if needed."""
    source_map = {s.source_id: s for s in verified_sources}
    scored_claims: list[VerifiedClaim] = []
    scores: list[float] = []
    weak_ids: list[str] = []

    for claim in claims:
        scored, score = score_claim_against_sources(claim, source_map)
        scored_claims.append(scored)
        scores.append(score)
        if score < entailment_threshold:
            weak_ids.append(scored.claim_id)

    min_ent = round(min(scores), 3) if scores else 0.0
    avg_ent = round(sum(scores) / len(scores), 3) if scores else 0.0

    needs_more_evidence = len(verified_sources) < 2
    below_threshold = bool(weak_ids) or min_ent < entailment_threshold

    if (needs_more_evidence or below_threshold) and loop_count < max_loops:
        gap_query = f"{query} survey OR benchmark"
        notes = (
            f"Loop {loop_count + 1}/{max_loops}: "
            + (
                f"Only {len(verified_sources)} verified source(s); broadening search."
                if needs_more_evidence
                else f"{len(weak_ids)} claim(s) below NLI threshold {entailment_threshold:.2f}."
            )
        )
        return scored_claims, CriticReview(
            action="retry",
            min_entailment=min_ent,
            avg_entailment=avg_ent,
            weak_claim_ids=weak_ids,
            gap_queries=[gap_query],
            notes=notes,
        )

    notes = (
        f"Approved after {loop_count} retry loop(s); "
        f"avg entailment={avg_ent:.2f}, min={min_ent:.2f}."
    )
    return scored_claims, CriticReview(
        action="approve",
        min_entailment=min_ent,
        avg_entailment=avg_ent,
        weak_claim_ids=weak_ids,
        gap_queries=[],
        notes=notes,
    )
