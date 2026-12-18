"""Tests for canonical Pydantic schemas and health endpoint."""

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import ValidationError

from app.db.session import init_db
from app.main import app
from app.schemas.research import (
    PRISMAFunnelMetrics,
    ResearchCreateRequest,
    SourceRecord,
    VerifiedClaim,
)


def test_canonical_schemas_validate():
    source = SourceRecord(
        source_id="src_001",
        source_type="academic",
        provider="arxiv",
        title="Federated Learning for Medical Segmentation",
        authors_or_assignees=["A. Researcher"],
        year=2025,
        url="https://arxiv.org/abs/2501.00001",
        http_status=200,
        crossref_matched=True,
        verification_status="verified",
        license_tag="CC-BY",
        prisma_stage="included",
    )
    claim = VerifiedClaim(
        claim_id="clm_001",
        section_id="sec_methods",
        text="FedAvg preserves patient data locality.",
        citations=[],
        min_entailment=0.94,
    )
    metrics = PRISMAFunnelMetrics(total_identified=10, total_included=4)
    assert source.verification_status == "verified"
    assert claim.min_entailment >= 0.90
    assert metrics.total_included == 4

    req = ResearchCreateRequest(
        query="federated learning",
        sort_by="most_cited",
        min_citations=25,
        open_access_only=True,
        english_only=True,
    )
    assert req.sort_by == "most_cited"
    assert req.min_citations == 25

    with pytest.raises(ValidationError):
        ResearchCreateRequest(query="federated learning", min_citations=-5)


@pytest.mark.asyncio
async def test_health_endpoint():
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/health")
        head_resp = await client.head("/api/v1/health")
    assert resp.status_code == 200
    assert head_resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"
