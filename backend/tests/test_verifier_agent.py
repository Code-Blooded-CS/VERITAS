"""Tests for Agent 5: Zero-Trust Link & Crossref Verifier + SSRF protection."""

from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.db.session import init_db
from app.main import app
from app.schemas.research import SourceRecord
from app.verification.verifier import (
    authors_match,
    compute_title_similarity,
    is_safe_public_url,
    verify_sources,
)


def _make_source(
    idx: int,
    *,
    title: str = "Federated Learning for Clinical MRI",
    authors: list[str] | None = None,
    doi: str | None = None,
    url: str = "https://arxiv.org/abs/2501.00001",
) -> SourceRecord:
    return SourceRecord(
        source_id=f"src_test_{idx}",
        source_type="academic",
        provider="crossref" if doi else "arxiv",
        title=title,
        authors_or_assignees=authors if authors is not None else ["Alice Researcher"],
        year=2025,
        doi=doi,
        url=url,  # type: ignore[arg-type]
    )


def test_ssrf_blocks_private_loopback_and_non_http_schemes():
    assert is_safe_public_url("http://127.0.0.1:8000/secret", resolve_dns=False)[0] is False
    assert is_safe_public_url("http://169.254.169.254/latest", resolve_dns=False)[0] is False
    assert is_safe_public_url("http://10.0.0.5/admin", resolve_dns=False)[0] is False
    assert is_safe_public_url("http://localhost/internal", resolve_dns=False)[0] is False
    assert is_safe_public_url("http://db.internal/data", resolve_dns=False)[0] is False
    assert is_safe_public_url("file:///etc/passwd", resolve_dns=False)[0] is False
    assert is_safe_public_url("https://arxiv.org/abs/2501.00001", resolve_dns=False) == (True, None)
    # NAT64 public IPv4 (151.101.195.42) allowed; NAT64 loopback (127.0.0.1) blocked
    assert is_safe_public_url("http://[64:ff9b::9765:c32a]/", resolve_dns=False) == (True, None)
    assert is_safe_public_url("http://[64:ff9b::7f00:1]/", resolve_dns=False)[0] is False


def test_title_similarity_and_author_matching():
    assert compute_title_similarity(
        "Federated Learning for Clinical MRI",
        "Federated Learning for Clinical MRI",
    ) == 1.0
    assert compute_title_similarity(
        "Federated Learning for Clinical MRI",
        "Completely Unrelated Quantum Gravity Essay",
    ) < 0.85
    assert authors_match(["Alice Researcher"], [{"family": "Researcher"}]) is True
    assert authors_match(["Researcher A"], [{"family": "Researcher"}]) is True
    assert authors_match(["Alice Researcher"], [{"family": "Einstein"}]) is False


@pytest.mark.asyncio
async def test_zero_trust_benchmark_purges_all_corrupted_sources():
    batch = [
        # 1-2: Valid sources (DOI + preprint)
        _make_source(1, doi="10.1000/valid.1", url="https://publisher.example/p1"),
        _make_source(2, doi=None, url="https://arxiv.org/abs/2501.00002"),
        # 3: Fabricated DOI (404 in Crossref)
        _make_source(3, doi="10.9999/fake.doi", url="https://publisher.example/fake"),
        # 4: Real DOI but wrong paper title
        _make_source(
            4,
            title="Fabricated Title About Dragons",
            doi="10.1000/valid.1",
            url="https://publisher.example/p1",
        ),
        # 5: Real DOI + title, but wrong author
        _make_source(
            5,
            authors=["Bob Impostor"],
            doi="10.1000/valid.1",
            url="https://publisher.example/p1",
        ),
        # 6: Dead HTTP 404 URL
        _make_source(6, doi=None, url="https://arxiv.org/abs/dead404"),
        # 7: Timeout URL
        _make_source(7, doi=None, url="https://slow.example/timeout"),
    ]

    def crossref_handler(request: httpx.Request) -> httpx.Response:
        if "10.1000/valid.1" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "message": {
                        "title": ["Federated Learning for Clinical MRI"],
                        "author": [{"family": "Researcher"}],
                    }
                },
            )
        return httpx.Response(404)

    async def fake_http_checker(url: str) -> tuple[int | None, str | None]:
        if "dead404" in url:
            return 404, "http_404"
        if "timeout" in url:
            return None, "timeout"
        return 200, None

    async with httpx.AsyncClient(transport=httpx.MockTransport(crossref_handler)) as cr_client:
        verified, purged = await verify_sources(
            batch,
            http_checker=fake_http_checker,
            crossref_client=cr_client,
        )

    assert [s.source_id for s in verified] == ["src_test_1", "src_test_2"]
    assert verified[0].crossref_matched is True
    assert verified[0].http_status == 200

    purged_reasons = {s.source_id: s.purge_reason for s in purged}
    assert purged_reasons == {
        "src_test_3": "doi_not_found",
        "src_test_4": "doi_title_mismatch",
        "src_test_5": "doi_author_mismatch",
        "src_test_6": "http_404",
        "src_test_7": "timeout",
    }


@pytest.mark.asyncio
async def test_api_persists_verified_and_purged_and_excludes_purged_from_graph(monkeypatch):
    await init_db()

    good = _make_source(10, doi=None, url="https://arxiv.org/abs/2501.00010").model_copy(
        update={"source_id": f"src_good_{uuid4().hex[:8]}"}
    )
    bad = _make_source(
        11, title="Dead Link Paper", doi=None, url="https://arxiv.org/abs/dead404"
    ).model_copy(update={"source_id": f"src_bad_{uuid4().hex[:8]}"})

    async def fake_search(*_args, **_kwargs):
        return [good, bad], {"arxiv": 2, "crossref": 0, "openalex": 0}, 0

    async def fake_verify(records, **_kwargs):
        verified, purged = [], []
        for rec in records:
            if "dead404" in str(rec.url):
                purged.append(
                    rec.model_copy(
                        update={
                            "http_status": 404,
                            "verification_status": "purged",
                            "purge_reason": "http_404",
                            "prisma_stage": "excluded",
                        }
                    )
                )
            else:
                verified.append(
                    rec.model_copy(
                        update={
                            "http_status": 200,
                            "verification_status": "verified",
                            "prisma_stage": "included",
                        }
                    )
                )
        return verified, purged

    monkeypatch.setattr("app.graph.workflow.search_academic_sources", fake_search)
    monkeypatch.setattr("app.graph.workflow.verify_sources", fake_verify)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create_resp = await client.post(
            "/api/v1/research",
            json={"query": "federated learning", "human_checkpoint": False},
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["job_id"]

        job = (await client.get(f"/api/v1/research/{job_id}")).json()
        assert job["status"] == "completed"
        assert job["prisma_metrics"]["purged_unverified"] == 1
        assert job["prisma_metrics"]["total_included"] == 1

        statuses = {s["title"]: s["verification_status"] for s in job["sources"]}
        assert statuses["Federated Learning for Clinical MRI"] == "verified"
        assert statuses["Dead Link Paper"] == "purged"

        graph = (await client.get(f"/api/v1/research/{job_id}/graph")).json()
        graph_labels = {n["label"] for n in graph["nodes"]}
        assert "Federated Learning for Clinical MRI" in graph_labels
        assert "Dead Link Paper" not in graph_labels
