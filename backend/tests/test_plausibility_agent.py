"""Tests for Agent 1: Ontological Plausibility Gatekeeper (offline + mocked + API)."""

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.plausibility import run_plausibility_check
from app.db.session import init_db
from app.main import app


@pytest.mark.asyncio
async def test_valid_single_word_cat_resolves_felis_catus():
    res = await run_plausibility_check("cat", enable_network=False)
    assert res.verdict == "plausible"
    assert res.domain_tag == "biomedical"
    assert res.refutation_summary is None
    assert any("Felis catus" in e.label for e in res.evidence)


@pytest.mark.asyncio
async def test_impossible_mammal_egg_is_refuted():
    res = await run_plausibility_check(
        "Systematic review of elephants hatching eggs",
        enable_network=False,
    )
    assert res.verdict == "refuted"
    assert res.refutation_summary is not None
    assert "Mammalia" in res.refutation_summary


@pytest.mark.asyncio
async def test_monotreme_platypus_egg_is_not_falsely_refuted():
    res = await run_plausibility_check("platypus laying eggs", enable_network=False)
    assert res.verdict == "plausible"


@pytest.mark.asyncio
async def test_impossible_physics_perpetual_motion_is_refuted():
    res = await run_plausibility_check(
        "Room-temperature perpetual motion energy generator",
        enable_network=False,
    )
    assert res.verdict == "refuted"
    assert "Thermodynamics" in (res.refutation_summary or "")


@pytest.mark.asyncio
async def test_live_wikidata_and_ncbi_parser_with_mock_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "wikidata.org" in url:
            return httpx.Response(
                200,
                json={
                    "search": [
                        {
                            "id": "Q146",
                            "label": "cat",
                            "description": "domesticated feline mammal",
                        }
                    ]
                },
            )
        if "esearch.fcgi" in url:
            return httpx.Response(200, json={"esearchresult": {"idlist": ["9685"]}})
        if "esummary.fcgi" in url:
            return httpx.Response(
                200,
                json={
                    "result": {
                        "9685": {
                            "scientificname": "Felis catus",
                            "rank": "species",
                            "division": "mammals",
                        }
                    }
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        res = await run_plausibility_check("cat", enable_network=True, client=client)

    assert res.verdict == "plausible"
    sources = {e.source for e in res.evidence}
    assert {"Wikidata", "NCBI Taxonomy"} <= sources


@pytest.mark.asyncio
async def test_api_refutes_impossible_premise_end_to_end():
    await init_db()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create_resp = await client.post(
            "/api/v1/research",
            json={"query": "Systematic review of elephants hatching eggs"},
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["job_id"]

        get_resp = await client.get(f"/api/v1/research/{job_id}")
        assert get_resp.status_code == 200
        body = get_resp.json()
        assert body["status"] == "refuted"
        assert body["plausibility_verdict"] == "refuted"
        assert "Mammalia" in (body["refutation_summary"] or "")
