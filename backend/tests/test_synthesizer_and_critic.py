"""Tests for Agent 7 (Synthesizer), Agent 8 (Peer-Review Critic), and BibTeX export."""

from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.critic import evaluate_draft, score_claim_against_sources
from app.agents.synthesizer import (
    compute_ngram_overlap,
    generate_bibtex,
    synthesize_verified_corpus,
)
from app.db.session import init_db
from app.main import app
from app.schemas.research import CitationProvenance, SourceRecord, VerifiedClaim


def _verified_source(idx: int, title: str, abstract: str, doi: str | None = None) -> SourceRecord:
    return SourceRecord(
        source_id=f"src_sc_{idx}_{uuid4().hex[:6]}",
        source_type="academic",
        provider="crossref" if doi else "arxiv",
        title=title,
        authors_or_assignees=[f"Alice Author{idx}"],
        year=2025,
        venue_or_office="Nature Machine Intelligence",
        doi=doi,
        url=f"https://arxiv.org/abs/2501.0000{idx}",  # type: ignore[arg-type]
        abstract=abstract,
        http_status=200,
        crossref_matched=bool(doi),
        verification_status="verified",
        license_tag="CC-BY",
        prisma_stage="included",
    )


def test_bibtex_generation_and_ngram_overlap():
    s1 = _verified_source(
        1,
        "Federated Learning & Privacy",
        "Differential privacy protects client gradients during decentralized training.",
        doi="10.1000/fl.2025",
    )
    bib = generate_bibtex([s1])
    assert "@article{" in bib
    assert "Federated Learning \\& Privacy" in bib
    assert "Verified HTTP 200, Crossref matched" in bib

    overlap = compute_ngram_overlap(
        "Differential privacy protects client gradients during decentralized training.",
        "Differential privacy protects client gradients during decentralized training.",
    )
    assert overlap == 1.0


@pytest.mark.asyncio
async def test_synthesizer_and_critic_approve_grounded_claims():
    s1 = _verified_source(
        1,
        "Federated MRI Segmentation",
        "Federated averaging preserves patient privacy while achieving 0.91 Dice score.",
    )
    s2 = _verified_source(
        2,
        "Secure Aggregation for Clinical Imaging",
        "Homomorphic encryption mitigates gradient inversion attacks in hospital networks.",
        doi="10.1000/sec.2025",
    )

    claims, report = await synthesize_verified_corpus(
        query="federated learning medical imaging",
        domain_tag="cs_ai",
        sub_questions=["How does FL protect clinical data?"],
        boolean_queries=['"federated" AND "medical"'],
        ontological_evidence=[],
        verified_sources=[s1, s2],
        purged_sources=[],
        prisma_metrics={"total_identified": 2, "total_included": 2},
    )
    assert "## 3. Conceptual Taxonomy" in report
    assert "## 5. Evidence-Grounded Claims" in report

    scored, review = evaluate_draft(
        query="federated learning medical imaging",
        claims=claims,
        verified_sources=[s1, s2],
        loop_count=0,
        max_loops=2,
        entailment_threshold=0.90,
    )
    assert review.action == "approve"
    assert review.min_entailment >= 0.90
    assert all(c.min_entailment >= 0.90 for c in scored)


def test_critic_flags_unsupported_claim_and_triggers_retry():
    s1 = _verified_source(
        1,
        "Cat Genomics Survey",
        "Whole-genome sequencing reveals conserved feline chromosomal markers.",
    )
    weak_claim = VerifiedClaim(
        claim_id="clm_weak",
        section_id="synthesis",
        text="Cats can breathe underwater using quantum photosynthetic gills.",
        citations=[
            CitationProvenance(
                source_id=s1.source_id,
                chunk_id="abs_1",
                page_number=1,
                bbox=(0.0, 0.0, 0.0, 0.0),
                quote_snippet="Whole-genome sequencing reveals conserved markers.",
                entailment_score=1.0,
            )
        ],
        min_entailment=1.0,
    )
    scored_claim, score = score_claim_against_sources(weak_claim, {s1.source_id: s1})
    assert score < 0.90
    assert scored_claim.min_entailment < 0.90

    _, review = evaluate_draft(
        query="cat genomics",
        claims=[weak_claim],
        verified_sources=[s1],
        loop_count=0,
        max_loops=2,
    )
    assert review.action == "retry"
    assert len(review.gap_queries) == 1


@pytest.mark.asyncio
async def test_closed_loop_retry_and_bibtex_export_end_to_end(monkeypatch):
    await init_db()
    calls = {"search": 0}

    s1 = _verified_source(
        1,
        "Feline Genomics Part I",
        "Domestic cat genomes reveal selective sweeps in sensory pathways.",
    )
    s2 = _verified_source(
        2,
        "Feline Genomics Part II",
        "Comparative genomics across Felidae identifies evolutionary adaptations.",
        doi="10.1000/felis.2",
    )

    async def fake_search(*_args, **_kwargs):
        calls["search"] += 1
        if calls["search"] == 1:
            return [s1], {"arxiv": 1}, 0
        return [s1, s2], {"crossref": 2}, 0

    async def fake_verify(records, **_kwargs):
        return [
            r.model_copy(
                update={
                    "http_status": 200,
                    "crossref_matched": bool(r.doi),
                    "verification_status": "verified",
                    "prisma_stage": "included",
                }
            )
            for r in records
        ], []

    monkeypatch.setattr("app.graph.workflow.search_academic_sources", fake_search)
    monkeypatch.setattr("app.graph.workflow.verify_sources", fake_verify)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create_resp = await client.post(
            "/api/v1/research",
            json={"query": "cat", "max_critic_loops": 2},
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["job_id"]

        job = (await client.get(f"/api/v1/research/{job_id}")).json()
        assert job["status"] == "completed"
        assert job["critic_loops_used"] == 1
        assert calls["search"] == 2
        assert len(job["claims"]) >= 2

        bib_resp = await client.get(f"/api/v1/research/{job_id}/export/bibtex")
        assert bib_resp.status_code == 200
        assert "Feline Genomics Part I" in bib_resp.text
        assert "Feline Genomics Part II" in bib_resp.text

        md_resp = await client.get(f"/api/v1/research/{job_id}/export/markdown")
        assert md_resp.status_code == 200
        assert "VERITAS Verified Literature Synthesis" in md_resp.text
