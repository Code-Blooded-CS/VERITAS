"""Tests for Agent 2 (PRISMA), Agent 3 (arXiv + OpenAlex), and end-to-end persistence."""

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.prisma import build_prisma_plan
from app.connectors.academic import (
    apply_prisma_constraints,
    deduplicate_sources,
    parse_arxiv_atom,
    parse_crossref_works,
    parse_europepmc_results,
    parse_openalex_works,
    reconstruct_openalex_abstract,
    search_academic_sources,
)
from app.db.session import init_db
from app.main import app

SAMPLE_ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2501.01234v1</id>
    <published>2025-01-10T00:00:00Z</published>
    <title>Federated Segmentation in Clinical MRI</title>
    <summary>A privacy-preserving federated learning benchmark for medical imaging.</summary>
    <author><name>Alice Researcher</name></author>
    <link title="pdf" href="http://arxiv.org/pdf/2501.01234v1" type="application/pdf"/>
  </entry>
</feed>
"""

SAMPLE_OPENALEX_JSON = {
    "results": [
        {
            "id": "https://openalex.org/W12345",
            "doi": "https://doi.org/10.1000/test.2025.1",
            "title": "Federated Segmentation in Clinical MRI",  # intentional duplicate title
            "publication_year": 2025,
            "primary_location": {
                "landing_page_url": "https://example.org/paper1",
                "source": {"display_name": "Medical Image Analysis"},
            },
            "open_access": {"is_oa": True, "oa_status": "gold", "oa_url": "https://example.org/p1.pdf"},
            "authorships": [{"author": {"display_name": "Alice Researcher"}}],
            "abstract_inverted_index": {
                "Federated": [0],
                "learning": [1],
                "improves": [2],
                "MRI.": [3],
            },
        },
        {
            "id": "https://openalex.org/W67890",
            "doi": "https://doi.org/10.1000/test.2024.2",
            "title": "Feline Genomics and Domestic Cat Evolution",
            "publication_year": 2024,
            "cited_by_count": 42,
            "language": "en",
            "primary_location": {
                "landing_page_url": "https://example.org/cat-genomics",
                "source": {"display_name": "Genome Biology"},
            },
            "open_access": {"is_oa": True, "oa_status": "green", "oa_url": None},
            "authorships": [{"author": {"display_name": "Bob Geneticist"}}],
            "abstract_inverted_index": {
                "Domestic": [0],
                "cats": [1],
                "show": [2],
                "conserved": [3],
                "loci.": [4],
            },
        },
    ]
}


def test_prisma_plan_handles_single_and_multi_word_queries():
    cat_plan = build_prisma_plan("cat", domain_tag="biomedical", year_from=2020, year_to=2026)
    assert cat_plan.arxiv_search_query == "all:cat"
    assert len(cat_plan.sub_questions) == 3
    assert "pubmed" in cat_plan.active_connectors

    fl_plan = build_prisma_plan(
        "Federated learning in healthcare", domain_tag="cs_ai", year_from=2021, year_to=2026
    )
    assert "all:federated" in fl_plan.arxiv_search_query
    assert len(fl_plan.boolean_queries) == 2


def test_parsers_and_deduplication():
    arxiv_recs = parse_arxiv_atom(SAMPLE_ARXIV_XML, 2020, 2026)
    oa_recs = parse_openalex_works(SAMPLE_OPENALEX_JSON, 2020, 2026)
    assert len(arxiv_recs) == 1
    assert len(oa_recs) == 2
    assert oa_recs[1].abstract == "Domestic cats show conserved loci."
    assert reconstruct_openalex_abstract(None) == ""

    unique, dups = deduplicate_sources(arxiv_recs + oa_recs)
    assert dups == 1
    assert len(unique) == 2


@pytest.mark.asyncio
async def test_concurrent_academic_search_with_mock_transport():
    def handler(request: httpx.Request) -> httpx.Response:
        if "arxiv.org" in str(request.url):
            return httpx.Response(200, text=SAMPLE_ARXIV_XML)
        if "openalex.org" in str(request.url):
            return httpx.Response(200, json=SAMPLE_OPENALEX_JSON)
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        records, counts, dups = await search_academic_sources(
            "all:cat",
            "cat",
            year_from=2020,
            year_to=2026,
            max_papers=10,
            client=client,
        )

    assert counts == {"arxiv": 1, "crossref": 0, "openalex": 2}
    assert dups == 1
    assert len(records) == 2


@pytest.mark.asyncio
async def test_api_runs_automated_pipeline_and_builds_graph(monkeypatch):
    await init_db()

    async def fake_search(*_args, **_kwargs):
        records = parse_openalex_works(SAMPLE_OPENALEX_JSON, 2020, 2026)
        return records, {"arxiv": 0, "openalex": 2}, 0

    async def fake_verify(records, **_kwargs):
        verified = [
            r.model_copy(
                update={
                    "http_status": 200,
                    "crossref_matched": True,
                    "verification_status": "verified",
                    "prisma_stage": "included",
                }
            )
            for r in records
        ]
        return verified, []

    monkeypatch.setattr("app.graph.workflow.search_academic_sources", fake_search)
    monkeypatch.setattr("app.graph.workflow.verify_sources", fake_verify)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        create_resp = await client.post(
            "/api/v1/research",
            json={"query": "cat", "human_checkpoint": False},
        )
        assert create_resp.status_code == 202
        job_id = create_resp.json()["job_id"]

        get_resp = await client.get(f"/api/v1/research/{job_id}")
        assert get_resp.status_code == 200
        body = get_resp.json()
        assert body["status"] == "completed"
        assert body["prisma_metrics"]["total_identified"] == 2
        assert len(body["sources"]) == 2
        citations = {s["title"]: s["citation_count"] for s in body["sources"]}
        assert citations["Feline Genomics and Domestic Cat Evolution"] == 42
        assert "Feline Genomics" in (body["report_markdown"] or "")

        graph_resp = await client.get(f"/api/v1/research/{job_id}/graph")
        assert graph_resp.status_code == 200
        graph = graph_resp.json()
        assert len(graph["nodes"]) >= 2


def test_malformed_pdf_url_does_not_crash_parser():
    bad_payload = {
        "results": [
            {
                "id": "https://openalex.org/W999",
                "title": "Resilient Paper Parsing",
                "publication_year": 2025,
                "primary_location": {"landing_page_url": "https://example.org/ok"},
                "open_access": {
                    "is_oa": True,
                    "oa_status": "gold",
                    "oa_url": "http://bad url with spaces",
                },
                "authorships": [],
            }
        ]
    }
    recs = parse_openalex_works(bad_payload, 2020, 2026)
    assert len(recs) == 1
    assert recs[0].pdf_url is None


def test_crossref_europepmc_and_biomedical_prisma_enrichment():
    plan = build_prisma_plan(
        "cat",
        domain_tag="biomedical",
        ontological_evidence=[
            {"source": "NCBI Taxonomy", "identifier": "txid:9685", "label": "Felis catus"}
        ],
    )
    assert plan.openalex_search_query == "Felis catus"
    assert "Felis catus" in plan.arxiv_search_query

    cr_payload = {
        "message": {
            "items": [
                {
                    "DOI": "10.1000/felis.1",
                    "title": ["Genomic Diversity in Felis catus"],
                    "issued": {"date-parts": [[2025]]},
                    "is-referenced-by-count": 19,
                    "language": "en",
                    "author": [{"given": "Jane", "family": "Doe"}],
                    "container-title": ["Nature Genetics"],
                    "abstract": "<jats:p>Feline study.</jats:p>",
                    "license": [{"URL": "https://creativecommons.org/licenses/by/4.0/"}],
                }
            ]
        }
    }
    cr_recs = parse_crossref_works(cr_payload, 2020, 2026)
    assert len(cr_recs) == 1
    assert cr_recs[0].provider == "crossref"
    assert cr_recs[0].citation_count == 19
    assert cr_recs[0].license_tag == "CC-BY"
    assert cr_recs[0].abstract == "Feline study."

    epmc_payload = {
        "resultList": {
            "result": [
                {
                    "title": "Feline Vision Pathways.",
                    "pubYear": "2024",
                    "doi": "10.1000/felis.2",
                    "pmcid": "PMC123456",
                    "citedByCount": 7,
                    "language": "eng",
                    "authorString": "A Smith, B Jones",
                    "journalTitle": "BMC Biology",
                    "abstractText": "Retinal pathways in domestic cats.",
                    "isOpenAccess": "Y",
                }
            ]
        }
    }
    epmc_recs = parse_europepmc_results(epmc_payload, 2020, 2026)
    assert len(epmc_recs) == 1
    assert epmc_recs[0].provider == "europepmc"
    assert epmc_recs[0].citation_count == 7
    assert str(epmc_recs[0].pdf_url).endswith("PMC123456&blobtype=pdf")


def test_prisma_constraints_filter_and_citation_ranking():
    oa_recs = parse_openalex_works(
        {
            "results": [
                {
                    "id": "https://openalex.org/W1",
                    "title": "Low Citation Recent Study",
                    "publication_year": 2026,
                    "cited_by_count": 2,
                    "language": "en",
                    "primary_location": {"landing_page_url": "https://example.org/1"},
                    "open_access": {"oa_status": "closed", "oa_url": None},
                    "authorships": [],
                },
                {
                    "id": "https://openalex.org/W2",
                    "title": "High Citation Landmark Study",
                    "publication_year": 2022,
                    "cited_by_count": 150,
                    "language": "en",
                    "primary_location": {"landing_page_url": "https://example.org/2"},
                    "open_access": {"oa_status": "gold", "oa_url": "https://example.org/2.pdf"},
                    "authorships": [],
                },
                {
                    "id": "https://openalex.org/W3",
                    "title": "Исследование машинного обучения",
                    "publication_year": 2025,
                    "cited_by_count": 80,
                    "primary_location": {"landing_page_url": "https://example.org/3"},
                    "open_access": {"oa_status": "gold", "oa_url": "https://example.org/3.pdf"},
                    "authorships": [],
                },
            ]
        },
        2020,
        2026,
    )

    filtered, screened_out = apply_prisma_constraints(
        oa_recs,
        min_citations=10,
        open_access_only=True,
        english_only=True,
        sort_by="most_cited",
    )
    assert screened_out == 2
    assert len(filtered) == 1
    assert filtered[0].title == "High Citation Landmark Study"

    newest_sorted, _ = apply_prisma_constraints(oa_recs, sort_by="newest")
    assert newest_sorted[0].year == 2026

    plan = build_prisma_plan(
        "cat",
        domain_tag="biomedical",
        sort_by="most_cited",
        min_citations=10,
        open_access_only=True,
        english_only=True,
    )
    joined_inc = " | ".join(plan.inclusion_criteria)
    assert "Minimum citation count >= 10" in joined_inc
    assert "Open-Access license" in joined_inc
    assert "English-language" in joined_inc
    assert "highest reported citation count" in joined_inc
