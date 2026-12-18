"""Agent 3: Free, keyless academic retrieval connectors.

Supports arXiv, Crossref REST, Europe PMC, and OpenAlex concurrently.
"""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from uuid import uuid4

import httpx
from pydantic import ValidationError

from app.schemas.research import SourceProvider, SourceRecord

ARXIV_API_URL = "https://export.arxiv.org/api/query"
OPENALEX_API_URL = "https://api.openalex.org/works"
CROSSREF_API_URL = "https://api.crossref.org/works"
EUROPEPMC_API_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
USER_AGENT = "VERITAS-Research-Bot/0.1 (https://github.com/Code-Blooded-CS/VERITAS)"

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def _strip_jats_tags(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", text).strip()


def reconstruct_openalex_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Rebuild plain abstract text from OpenAlex abstract_inverted_index."""
    if not inverted_index:
        return ""
    positions: dict[int, str] = {}
    for word, idxs in inverted_index.items():
        for idx in idxs:
            positions[idx] = word
    return " ".join(positions[i] for i in sorted(positions))


def _looks_english(title: str, abstract: str) -> bool:
    """Heuristic check ensuring title/abstract text is predominantly Latin/English script."""
    text = f"{title} {abstract}".strip()
    alpha_chars = [ch for ch in text if ch.isalpha()]
    if not alpha_chars:
        return True
    ascii_alpha = sum(1 for ch in alpha_chars if ch.isascii())
    return (ascii_alpha / len(alpha_chars)) >= 0.75


def _build_safe_source(
    *,
    provider: SourceProvider,
    title: str,
    authors: list[str],
    year: int | None,
    venue: str | None,
    doi: str | None,
    url: str,
    pdf_url: str | None,
    abstract: str,
    license_tag: str,
    citation_count: int | None = None,
) -> SourceRecord | None:
    """Safely construct a SourceRecord, dropping malformed pdf_url or invalid records."""
    for candidate_pdf in (pdf_url, None):
        try:
            return SourceRecord(
                source_id=f"src_{uuid4().hex[:10]}",
                source_type="academic",
                provider=provider,
                title=title,
                authors_or_assignees=authors,
                year=year,
                venue_or_office=venue,
                doi=doi,
                url=url,  # type: ignore[arg-type]
                pdf_url=candidate_pdf,  # type: ignore[arg-type]
                abstract=abstract,
                license_tag=license_tag,  # type: ignore[arg-type]
                citation_count=citation_count,
                prisma_stage="identified",
            )
        except ValidationError:
            if candidate_pdf is None:
                return None
    return None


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

        rec = _build_safe_source(
            provider="arxiv",
            title=title,
            authors=authors,
            year=year,
            venue="arXiv",
            doi=None,
            url=raw_id,
            pdf_url=pdf_url,
            abstract=summary,
            license_tag="OA-Restricted",
        )
        if rec:
            records.append(rec)
    return records


def parse_openalex_works(
    payload: dict, year_from: int, year_to: int, *, english_only: bool = False
) -> list[SourceRecord]:
    """Parse OpenAlex /works JSON response into normalized SourceRecord items."""
    records: list[SourceRecord] = []
    for item in payload.get("results", []):
        if english_only:
            lang = str(item.get("language") or "").strip().lower()
            if lang and lang not in {"en", "eng", "english"}:
                continue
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
        raw_citations = item.get("cited_by_count")
        citation_count = int(raw_citations) if isinstance(raw_citations, int) else None

        rec = _build_safe_source(
            provider="openalex",
            title=title,
            authors=authors[:8],
            year=year,
            venue=venue,
            doi=doi,
            url=str(landing_url),
            pdf_url=str(pdf_url) if pdf_url else None,
            abstract=abstract,
            license_tag=license_tag,
            citation_count=citation_count,
        )
        if rec:
            records.append(rec)
    return records


def parse_crossref_works(
    payload: dict, year_from: int, year_to: int, *, english_only: bool = False
) -> list[SourceRecord]:
    """Parse Crossref /works JSON response into normalized SourceRecord items."""
    records: list[SourceRecord] = []
    for item in (payload.get("message") or {}).get("items", []):
        if english_only:
            lang = str(item.get("language") or "").strip().lower()
            if lang and lang not in {"en", "eng", "english"}:
                continue
        titles = item.get("title") or []
        title = re.sub(r"\s+", " ", titles[0] if titles else "").strip()
        if not title:
            continue

        year = None
        for date_key in ("published-print", "published-online", "issued", "created"):
            parts = (item.get(date_key) or {}).get("date-parts") or []
            if parts and parts[0] and isinstance(parts[0][0], int):
                year = parts[0][0]
                break
        if year is not None and not (year_from <= year <= year_to):
            continue

        doi = (item.get("DOI") or "").strip() or None
        url = item.get("URL") or (f"https://doi.org/{doi}" if doi else "")
        if not url:
            continue

        authors = []
        for a in item.get("author") or []:
            full = f"{a.get('given', '')} {a.get('family', '')}".strip()
            if full:
                authors.append(full)

        venue_list = item.get("container-title") or []
        venue = venue_list[0] if venue_list else None
        abstract = re.sub(r"\s+", " ", _strip_jats_tags(item.get("abstract") or "")).strip()

        pdf_url = None
        for link in item.get("link") or []:
            if "pdf" in (link.get("content-type") or "").lower():
                pdf_url = link.get("URL")
                break

        license_tag = "Unknown"
        for lic in item.get("license") or []:
            lic_url = (lic.get("URL") or "").lower()
            if "creativecommons.org/licenses/by" in lic_url:
                license_tag = "CC-BY"
                break
            if "creativecommons.org/publicdomain/zero" in lic_url:
                license_tag = "CC0"
                break

        raw_citations = item.get("is-referenced-by-count")
        citation_count = int(raw_citations) if isinstance(raw_citations, int) else None

        rec = _build_safe_source(
            provider="crossref",
            title=title,
            authors=authors[:8],
            year=year,
            venue=venue,
            doi=doi,
            url=url,
            pdf_url=pdf_url,
            abstract=abstract,
            license_tag=license_tag,
            citation_count=citation_count,
        )
        if rec:
            records.append(rec)
    return records


def parse_europepmc_results(
    payload: dict, year_from: int, year_to: int, *, english_only: bool = False
) -> list[SourceRecord]:
    """Parse Europe PMC REST search JSON into normalized SourceRecord items."""
    records: list[SourceRecord] = []
    for item in (payload.get("resultList") or {}).get("result", []):
        if english_only:
            lang = str(item.get("language") or "").strip().lower()
            if lang and lang not in {"en", "eng", "english"}:
                continue
        title = re.sub(r"\s+", " ", item.get("title") or "").strip().rstrip(".")
        if not title:
            continue

        pub_year_raw = item.get("pubYear")
        year = int(pub_year_raw) if str(pub_year_raw).isdigit() else None
        if year is not None and not (year_from <= year <= year_to):
            continue

        doi = (item.get("doi") or "").strip() or None
        pmid = (item.get("pmid") or "").strip()
        pmcid = (item.get("pmcid") or "").strip()

        if pmcid:
            url = f"https://europepmc.org/article/PMC/{pmcid}"
            pdf_url = f"https://europepmc.org/backend/ptpmcrender.fcgi?accid={pmcid}&blobtype=pdf"
        elif doi:
            url = f"https://doi.org/{doi}"
            pdf_url = None
        elif pmid:
            url = f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
            pdf_url = None
        else:
            continue

        author_str = item.get("authorString") or ""
        authors = [a.strip() for a in author_str.split(",") if a.strip()][:8]
        venue = item.get("journalTitle")
        abstract = re.sub(r"\s+", " ", _strip_jats_tags(item.get("abstractText") or "")).strip()
        is_oa = str(item.get("isOpenAccess") or "").upper() == "Y"
        raw_citations = item.get("citedByCount")
        citation_count = int(raw_citations) if isinstance(raw_citations, int) else None

        rec = _build_safe_source(
            provider="europepmc",
            title=title,
            authors=authors,
            year=year,
            venue=venue,
            doi=doi,
            url=url,
            pdf_url=pdf_url,
            abstract=abstract,
            license_tag="CC-BY" if is_oa else "Unknown",
            citation_count=citation_count,
        )
        if rec:
            records.append(rec)
    return records


async def fetch_arxiv(
    search_query: str,
    max_results: int,
    year_from: int,
    year_to: int,
    client: httpx.AsyncClient,
    *,
    sort_by: str = "relevance",
) -> list[SourceRecord]:
    """Fetch academic preprints from the free arXiv Atom API."""
    try:
        fetch_pool = min(50, max(15, max_results * 3))
        arxiv_sort = "submittedDate" if sort_by == "newest" else "relevance"
        resp = await client.get(
            ARXIV_API_URL,
            params={
                "search_query": search_query,
                "start": 0,
                "max_results": fetch_pool,
                "sortBy": arxiv_sort,
                "sortOrder": "descending",
            },
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        return parse_arxiv_atom(resp.text, year_from=year_from, year_to=year_to)[:max_results]
    except Exception:
        return []


async def fetch_openalex(
    search_query: str,
    max_results: int,
    year_from: int,
    year_to: int,
    client: httpx.AsyncClient,
    mailto: str = "team@code-blooded.dev",
    *,
    sort_by: str = "relevance",
    open_access_only: bool = False,
    english_only: bool = False,
) -> list[SourceRecord]:
    """Fetch scholarly metadata from OpenAlex (gracefully skips if rate-limited)."""
    try:
        filters = [f"publication_year:{year_from}-{year_to}"]
        if open_access_only:
            filters.append("is_oa:true")
        if english_only:
            filters.append("language:en")
        params: dict[str, str | int] = {
            "search": search_query,
            "filter": ",".join(filters),
            "per-page": max_results,
            "mailto": mailto,
        }
        if sort_by == "most_cited":
            params["sort"] = "cited_by_count:desc"
        elif sort_by == "newest":
            params["sort"] = "publication_date:desc"
        resp = await client.get(
            OPENALEX_API_URL,
            params=params,
            headers={"User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        return parse_openalex_works(
            resp.json(), year_from=year_from, year_to=year_to, english_only=english_only
        )
    except Exception:
        return []


async def fetch_crossref(
    search_query: str,
    max_results: int,
    year_from: int,
    year_to: int,
    client: httpx.AsyncClient,
    mailto: str = "team@code-blooded.dev",
    *,
    sort_by: str = "relevance",
    english_only: bool = False,
) -> list[SourceRecord]:
    """Fetch peer-reviewed metadata from the free Crossref REST API."""
    try:
        params: dict[str, str | int] = {
            "query": search_query,
            "rows": max_results,
            "filter": f"from-pub-date:{year_from}-01-01,until-pub-date:{year_to}-12-31",
            "mailto": mailto,
        }
        if sort_by == "most_cited":
            params["sort"] = "is-referenced-by-count"
            params["order"] = "desc"
        elif sort_by == "newest":
            params["sort"] = "published"
            params["order"] = "desc"
        resp = await client.get(
            CROSSREF_API_URL,
            params=params,
            headers={"User-Agent": f"{USER_AGENT} (mailto:{mailto})"},
        )
        resp.raise_for_status()
        return parse_crossref_works(
            resp.json(), year_from=year_from, year_to=year_to, english_only=english_only
        )
    except Exception:
        return []


async def fetch_europepmc(
    search_query: str,
    max_results: int,
    year_from: int,
    year_to: int,
    client: httpx.AsyncClient,
    *,
    sort_by: str = "relevance",
    open_access_only: bool = False,
    english_only: bool = False,
) -> list[SourceRecord]:
    """Fetch biomedical & life-science articles from the free Europe PMC REST API."""
    try:
        clauses = [f"({search_query})", f"(PUB_YEAR:[{year_from} TO {year_to}])"]
        if open_access_only:
            clauses.append("OPEN_ACCESS:y")
        if english_only:
            clauses.append("LANG:eng")
        scoped_query = " AND ".join(clauses)
        params: dict[str, str | int] = {
            "query": scoped_query,
            "format": "json",
            "pageSize": max_results,
            "resultType": "core",
        }
        if sort_by == "most_cited":
            params["sort"] = "CITED desc"
        elif sort_by == "newest":
            params["sort"] = "P_PDATE_D desc"
        resp = await client.get(
            EUROPEPMC_API_URL,
            params=params,
            headers={"Accept": "application/json", "User-Agent": USER_AGENT},
        )
        resp.raise_for_status()
        return parse_europepmc_results(
            resp.json(), year_from=year_from, year_to=year_to, english_only=english_only
        )
    except Exception:
        return []


def apply_prisma_constraints(
    records: list[SourceRecord],
    *,
    min_citations: int = 0,
    open_access_only: bool = False,
    english_only: bool = False,
    sort_by: str = "relevance",
) -> tuple[list[SourceRecord], int]:
    """Apply PRISMA screening constraints and ranking across deduplicated records."""
    kept: list[SourceRecord] = []
    screened_out = 0

    for rec in records:
        if min_citations > 0 and (rec.citation_count is None or rec.citation_count < min_citations):
            screened_out += 1
            continue
        if open_access_only and rec.license_tag == "Unknown" and rec.pdf_url is None:
            screened_out += 1
            continue
        if english_only and not _looks_english(rec.title, rec.abstract):
            screened_out += 1
            continue
        kept.append(rec)

    if sort_by == "most_cited":
        kept.sort(
            key=lambda r: (
                r.citation_count if r.citation_count is not None else -1,
                r.year or 0,
            ),
            reverse=True,
        )
    elif sort_by == "newest":
        kept.sort(
            key=lambda r: (
                r.year or 0,
                r.citation_count if r.citation_count is not None else -1,
            ),
            reverse=True,
        )

    return kept, screened_out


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
    domain_tag: str = "general",
    mailto: str = "team@code-blooded.dev",
    enable_network: bool = True,
    sort_by: str = "relevance",
    min_citations: int = 0,
    open_access_only: bool = False,
    english_only: bool = False,
    metrics_out: dict[str, int] | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[list[SourceRecord], dict[str, int], int]:
    """Query free academic connectors concurrently and return deduplicated, screened records."""
    if not enable_network:
        if metrics_out is not None:
            metrics_out["screened_out"] = 0
        return [], {"arxiv": 0, "crossref": 0, "europepmc": 0, "openalex": 0}, 0

    per_source = max(5, min(20, max_papers // 2 if min_citations > 0 else max_papers // 3 or 5))
    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=15.0, follow_redirects=True)
    try:
        tasks = [
            fetch_arxiv(
                arxiv_query, per_source, year_from, year_to, http_client, sort_by=sort_by
            ),
            fetch_crossref(
                openalex_query,
                per_source,
                year_from,
                year_to,
                http_client,
                mailto,
                sort_by=sort_by,
                english_only=english_only,
            ),
            fetch_openalex(
                openalex_query,
                per_source,
                year_from,
                year_to,
                http_client,
                mailto,
                sort_by=sort_by,
                open_access_only=open_access_only,
                english_only=english_only,
            ),
        ]
        run_epmc = domain_tag == "biomedical"
        if run_epmc:
            tasks.append(
                fetch_europepmc(
                    openalex_query,
                    per_source,
                    year_from,
                    year_to,
                    http_client,
                    sort_by=sort_by,
                    open_access_only=open_access_only,
                    english_only=english_only,
                )
            )
        results = await asyncio.gather(*tasks)
    finally:
        if owns_client:
            await http_client.aclose()

    arxiv_recs = results[0]
    crossref_recs = results[1]
    openalex_recs = results[2]
    epmc_recs = results[3] if len(results) > 3 else []

    counts = {
        "arxiv": len(arxiv_recs),
        "crossref": len(crossref_recs),
        "openalex": len(openalex_recs),
    }
    if epmc_recs or domain_tag == "biomedical":
        counts["europepmc"] = len(epmc_recs)

    # Interleave across providers so no single index crowds out others
    buckets = (
        [epmc_recs, crossref_recs, arxiv_recs, openalex_recs]
        if domain_tag == "biomedical"
        else [arxiv_recs, crossref_recs, openalex_recs, epmc_recs]
    )
    combined: list[SourceRecord] = []
    max_len = max((len(b) for b in buckets), default=0)
    for idx in range(max_len):
        for bucket in buckets:
            if idx < len(bucket):
                combined.append(bucket[idx])
    deduped, dup_count = deduplicate_sources(combined)
    screened, screened_out = apply_prisma_constraints(
        deduped,
        min_citations=min_citations,
        open_access_only=open_access_only,
        english_only=english_only,
        sort_by=sort_by,
    )
    if metrics_out is not None:
        metrics_out["screened_out"] = screened_out
    return screened[:max_papers], counts, dup_count
