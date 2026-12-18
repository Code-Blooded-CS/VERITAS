"""Integration tests for research job creation, retrieval, and graph endpoints."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.db.session import init_db
from app.main import app


@pytest.mark.asyncio
async def test_create_and_fetch_research_job(monkeypatch):
    await init_db()

    async def fake_search(*_args, **_kwargs):
        return [], {"arxiv": 0, "openalex": 0}, 0

    monkeypatch.setattr("app.graph.workflow.search_academic_sources", fake_search)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create_resp = await client.post(
            "/api/v1/research",
            json={"query": "Federated learning in healthcare", "human_checkpoint": False},
        )
        assert create_resp.status_code == 202
        created = create_resp.json()
        assert created["job_id"].startswith("job_")
        assert created["stream_url"].endswith("/stream")

        get_resp = await client.get(f"/api/v1/research/{created['job_id']}")
        assert get_resp.status_code == 200
        job = get_resp.json()
        assert job["query"] == "Federated learning in healthcare"
        assert job["status"] in {"queued", "running", "completed"}

        graph_resp = await client.get(f"/api/v1/research/{created['job_id']}/graph")
        assert graph_resp.status_code == 200
        assert graph_resp.json() == {"nodes": [], "edges": []}


@pytest.mark.asyncio
async def test_get_missing_job_returns_404():
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.get("/api/v1/research/job_does_not_exist")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_invalid_year_range_returns_422():
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        resp = await client.post(
            "/api/v1/research",
            json={"query": "federated learning", "year_from": 2026, "year_to": 2020},
        )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_human_checkpoint_pause_resume_and_stream(monkeypatch):
    await init_db()
    calls = {"search": 0}

    async def fake_search(*_args, **_kwargs):
        calls["search"] += 1
        return [], {"arxiv": 0, "openalex": 0}, 0

    monkeypatch.setattr("app.graph.workflow.search_academic_sources", fake_search)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create_resp = await client.post(
            "/api/v1/research",
            json={
                "query": "neuromorphic computing",
                "human_checkpoint": True,
                "max_critic_loops": 0,
            },
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["job_id"]

        paused = await client.get(f"/api/v1/research/{job_id}")
        assert paused.status_code == 200
        assert paused.json()["status"] == "awaiting_approval"
        assert calls["search"] == 0

        resumed = await client.post(
            f"/api/v1/research/{job_id}/resume",
            json={"approved": True, "boolean_queries": ['"neuromorphic" AND "computing"']},
        )
        assert resumed.status_code == 200
        assert resumed.json()["status"] == "completed"
        assert calls["search"] == 1

        stream_resp = await client.get(f"/api/v1/research/{job_id}/stream")
        assert stream_resp.status_code == 200
        assert "event: snapshot" in stream_resp.text
