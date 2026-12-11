"""Agent 3: Free, keyless academic retrieval connectors (arXiv + OpenAlex)."""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from uuid import uuid4

import httpx

from app.schemas.research import SourceRecord

ARXIV_API_URL = "https://export.arxiv.org/api/query"
OPENALEX_API_URL = "https://api.openalex.org/works"
USER_AGENT = "VERITAS-Research-Bot/0.1 (https://github.com/Code-Blooded-CS/VERITAS)"

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Rebuild plain abstract text from OpenAlex abstract_inverted_index."""
    if not inverted_index:
        return ""
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        for idx in idxs:
            positions[idx] = word
    return " ".join(positions[i] for i in sorted(positions))


def parse_arxiv_atom(xml_text: str, year_from: int, year_to: int) -> list[SourceRecord]:
    """Parse arXiv Atom XML response into normalized SourceRecord items."""
    root = ET.fromstring(xml_text)
    records: list[SourceRecord] = []

    for entry in root.findall("atom:entry", ATOM_NS):
        raw_id = (entry.findtext("atom:id", default="", namespaces=ATOM_NS) or "").strip()
        title = re.sub(
            r"\s+", " ", entry.findtext("atom:title", default="", namespaces=ATOM_NS) or ""
        ).strip()
        summary = re.sub(
            r"\s+", " ", entry.findtext("atom:summary", default="", namespaces=ATOM_NS) or ""
        ).strip()
        published = (entry.findtext("atom:published", default="", namespaces=ATOM_NS) or "").strip()
        year = int(published[:4]) if len(published) >= 4 and published[:4].isdigit() else None

        if year is not None and not (year_from <= year <= year_to):
            continue
        if not title or not raw_id:
            continue

        authors = [
            (a.findtext("atom:name", default="", namespaces=ATOM_NS) or "").strip()
            for a in entry.findall("atom:author", ATOM_NS)
        ]
        authors = [a for a in authors if a]

        pdf_url = None
        for link in entry.findall("atom:link", ATOM_NS):
            if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
                pdf_url = link.attrib.get("href")
                break
        if not pdf_url and "/abs/" in raw_id:
            pdf_url = raw_id.replace("/abs/", "/pdf/")

        records.append(
            SourceRecord(
                source_id=f"src_{uuid4().hex[:10]}",
                source_type="academic",
                provider="arxiv",
                title=title,
                authors_or_assignees=authors,
                year=year,
                venue_or_office="arXiv",
                doi=None,
                url=raw_id,  # type: ignore[arg-type]
                pdf_url=pdf_url,  # type: ignore[arg-type]
                abstract=summary,
                license_tag="OA-Restricted",
                prisma_stage="identified",
            )
        )
    return records


def parse_openalex_works(payload: dict, year_from: int, year_to: int) -> list[SourceRecord]:
    """Parse OpenAlex /works JSON response into normalized SourceRecord items."""
    records: list[SourceRecord] = []
    for item in payload.get("results", []):
        title = re.sub(r"\s+", " ", item.get("title") or "").strip()
        year = item.get("publication_year")
        if not title:
            continue
        if isinstance(year, int) and not (year_from <= year <= year_to):
            continue

        raw_doi = item.get("doi") or ""
        doi = raw_doi.replace("https://doi.org/", "").replace("http://doi.org/", "").strip() or None
        landing_url = (
            (item.get("primary_location") or {}).get("landing_page_url")
            or item.get("doi")
            or item.get("id")
        )
        if not landing_url or not str(landing_url).startswith(("http://", "https://")):
            continue

        oa_info = item.get("open_access") or {}
        pdf_url = oa_info.get("oa_url")
        if pdf_url and not str(pdf_url).startswith(("http://", "https://")):
            pdf_url = None

        authors = [
            (auth.get("author") or {}).get("display_name", "").strip()
            for auth in item.get("authorships", [])
        ]
        authors = [a for a in authors if a]

        venue = ((item.get("primary_location") or {}).get("source") or {}).get("display_name")
        abstract = reconstruct_openalex_abstract(item.get("abstract_inverted_index"))
        oa_status = oa_info.get("oa_status", "")
        license_tag = "CC-BY" if oa_status in {"gold", "green", "hybrid"} else "Unknown"

        records.append(
            SourceRecord(
                source_id=f"src_{uuid4().hex[:10]}",
                source_type="academic",
                provider="crossref" if doi and not oa_info.get("is_oa") else "arxiv",
                title=title,
                authors_or_assignees=authors[:8],
                year=year,
                venue_or_office=venue,
                doi=doi,
                url=landing_url,  # type: ignore[arg-type]
                pdf_url=pdf_url,  # type: ignore[arg-type]
                abstract=abstract,
                license_tag=license_tag,  # type: ignore[arg-type]
                prisma_stage="identified",
            )
        )
    return records


async def fetch_arxiv(
    search_query: str,
    max_results: int,
    year_from: int,
    year_to: int,
    client: httpx.AsyncClient,
) -> list[SourceRecord]:
    """Fetch academic preprints from the free arXiv Atom API."""
    try:
        resp = await client.get(
            ARXIV_API_URL,
            params={
                "search_query": search_query,
                "start": 0,
                "max_results": max_results,
                "sortBy": "relevance",
                "sortOrder": "descending",
            },
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        return parse_arxiv_atom(resp.text, year_from=year_from, year_to=year_to)
    except Exception:
        return []


async def fetch_openalex(
    search_query: str,
    max_results: int,
    year_from: int,
    year_to: int,
    client: httpx.AsyncClient,
    mailto: str = "team@code-blooded.dev",
) -> list[SourceRecord]:
    """Fetch scholarly metadata from the free OpenAlex /works API."""
    try:
        resp = await client.get(
            OPENALEX_API_URL,
            params={
                "search": search_query,
                "filter": f"publication_year:{year_from}-{year_to}",
                "per-page": max_results,
                "mailto": mailto,
            },
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        return parse_openalex_works(resp.json(), year_from=year_from, year_to=year_to)
    except Exception:
        return []


def deduplicate_sources(records: list[SourceRecord]) -> tuple[list[SourceRecord], int]:
    """Remove duplicates across connectors by DOI or normalized title."""
    seen_dois: set[str] = set()
    seen_titles: set[str] = set()
    unique: list[SourceRecord] = []
    duplicates = 0

    for rec in records:
        norm_title = _normalize_title(rec.title)
        doi_key = rec.doi.lower() if rec.doi else None
        if (doi_key and doi_key in seen_dois) or (norm_title and norm_title in seen_titles):
            duplicates += 1
            continue
        if doi_key:
            seen_dois.add(doi_key)
        if norm_title:
            seen_titles.add(norm_title)
        unique.append(rec.model_copy(update={"prisma_stage": "deduplicated"}))

    return unique, duplicates


async def search_academic_sources(
    arxiv_query: str,
    openalex_query: str,
    *,
    year_from: int,
    year_to: int,
    max_papers: int = 20,
    mailto: str = "team@code-blooded.dev",
    enable_network: bool = True,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[SourceRecord], dict[str, int], int]:
    """Query arXiv and OpenAlex concurrently, returning deduplicated records and counts."""
    if not enable_network:
        return [], {"arxiv": 0, "openalex": 0}, 0

    per_source = max(5, min(25, max_papers // 2 or 5))
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=12.0, follow_redirects=True)
    try:
        arxiv_recs, openalex_recs = await asyncio.gather(
            fetch_arxiv(arxiv_query, per_source, year_from, year_to, http_client),
            fetch_openalex(openalex_query, per_source, year_from, year_to, http_client, mailto),
        )
    finally:
        if owns_client:
            await http_client.aclose()

    counts = {"arxiv": len(arxiv_recs), "openalex": len(openalex_recs)}
    deduped, dup_count = deduplicate_sources(arxiv_recs + openalex_recs)
    return deduped[:max_papers], counts, dup_count
