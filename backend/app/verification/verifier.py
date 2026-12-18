"""Agent 5: Zero-Trust Source & Link Verifier (SSRF-safe HTTP 200 + Crossref)."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from difflib import SequenceMatcher
from urllib.parse import quote, urlparse

import aiohttp
import httpx

from app.schemas.research import SourceRecord

CROSSREF_WORK_URL = "https://api.crossref.org/works/{doi}"
USER_AGENT = "VERITAS-Link-Verifier/0.1 (https://github.com/Code-Blooded-CS/VERITAS)"

BLOCKED_HOSTNAMES = {"localhost", "localhost.localdomain", "metadata.google.internal"}

HttpCheckFn = Callable[[str], Awaitable[tuple[int | None, str | None]]]


NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj in NAT64_PREFIX:
        embedded_v4 = ipaddress.IPv4Address(int(ip_obj) & 0xFFFFFFFF)
        return _is_disallowed_ip(embedded_v4)

    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def is_safe_public_url(url: str, *, resolve_dns: bool = True) -> tuple[bool, str | None]:
    """Validate URL scheme and reject private/loopback/link-local SSRF targets."""
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"}:
        return False, "invalid_scheme"

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        return False, "missing_hostname"
    if hostname in BLOCKED_HOSTNAMES or hostname.endswith((".local", ".internal")):
        return False, "ssrf_blocked_host"

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            return False, "ssrf_blocked_ip"
        return True, None

    if resolve_dns:
        try:
            infos = socket.getaddrinfo(hostname, None)
        except OSError:
            return False, "dns_resolution_failed"
        for info in infos:
            addr = str(info[4][0])
            try:
                resolved_ip = ipaddress.ip_address(addr.split("%")[0])
            except ValueError:
                continue
            if _is_disallowed_ip(resolved_ip):
                return False, "ssrf_blocked_ip"

    return True, None


async def check_safe_public_url_async(
    url: str, *, resolve_dns: bool = True
) -> tuple[bool, str | None]:
    """Async SSRF check running DNS resolution off the event loop."""
    safe, reason = is_safe_public_url(url, resolve_dns=False)
    if not safe or not resolve_dns:
        return safe, reason

    hostname = (urlparse(url).hostname or "").strip().lower()
    try:
        ipaddress.ip_address(hostname)
        return True, None
    except ValueError:
        pass

    try:
        infos = await asyncio.to_thread(socket.getaddrinfo, hostname, None)
    except OSError:
        return False, "dns_resolution_failed"

    for info in infos:
        addr = str(info[4][0])
        try:
            resolved_ip = ipaddress.ip_address(addr.split("%")[0])
        except ValueError:
            continue
        if _is_disallowed_ip(resolved_ip):
            return False, "ssrf_blocked_ip"
    return True, None


def _norm_tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def compute_title_similarity(title_a: str, title_b: str) -> float:
    """Compute normalized similarity in [0, 1] between cited and Crossref titles."""
    tokens_a = _norm_tokens(title_a)
    tokens_b = _norm_tokens(title_b)
    if not tokens_a or not tokens_b:
        return 0.0

    norm_a = " ".join(tokens_a)
    norm_b = " ".join(tokens_b)
    seq_ratio = SequenceMatcher(None, norm_a, norm_b).ratio()

    set_a = set(tokens_a)
    set_b = set(tokens_b)
    jaccard = len(set_a & set_b) / len(set_a | set_b)
    return max(seq_ratio, jaccard)


def authors_match(cited_authors: list[str], crossref_authors: list[dict]) -> bool:
    """Verify surname overlap across both 'First Last' and 'Last Initials' formats."""
    if not cited_authors or not crossref_authors:
        return True

    # Collect multi-char name tokens so 'Smith A' (EuropePMC) & 'Alice Smith' both match
    cited_tokens = {
        tok
        for name in cited_authors
        for tok in _norm_tokens(name)
        if len(tok) >= 2
    }
    cr_surnames = {
        tok
        for auth in crossref_authors
        for tok in _norm_tokens(auth.get("family") or "")
        if len(tok) >= 2
    }
    if not cited_tokens or not cr_surnames:
        return True
    return bool(cited_tokens & cr_surnames)


async def check_url_liveness(
    url: str,
    session: aiohttp.ClientSession,
    *,
    resolve_dns: bool = True,
) -> tuple[int | None, str | None]:
    """Perform SSRF-safe async HTTP HEAD/GET check expecting final HTTP 200."""
    safe, block_reason = await check_safe_public_url_async(url, resolve_dns=resolve_dns)
    if not safe:
        return None, block_reason

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
    }
    timeout = aiohttp.ClientTimeout(total=6, connect=4)

    try:
        async with session.head(
            url, headers=headers, timeout=timeout, allow_redirects=True, max_redirects=5
        ) as resp:
            final_url = str(resp.url)
            if final_url != url:
                redir_safe, redir_reason = await check_safe_public_url_async(
                    final_url, resolve_dns=resolve_dns
                )
                if not redir_safe:
                    return None, redir_reason
            if resp.status == 200:
                return 200, None
            if resp.status not in {403, 405, 501}:
                return resp.status, f"http_{resp.status}"
    except asyncio.TimeoutError:
        return None, "timeout"
    except aiohttp.ClientError:
        return None, "unreachable"

    # Fallback to GET if server disallows HEAD
    try:
        async with session.get(
            url, headers=headers, timeout=timeout, allow_redirects=True, max_redirects=5
        ) as resp:
            final_url = str(resp.url)
            if final_url != url:
                redir_safe, redir_reason = await check_safe_public_url_async(
                    final_url, resolve_dns=resolve_dns
                )
                if not redir_safe:
                    return None, redir_reason
            if resp.status == 200:
                return 200, None
            return resp.status, f"http_{resp.status}"
    except asyncio.TimeoutError:
        return None, "timeout"
    except aiohttp.ClientError:
        return None, "unreachable"


async def verify_doi_crossref(
    record: SourceRecord,
    client: httpx.AsyncClient,
    mailto: str = "team@code-blooded.dev",
) -> tuple[bool, float | None, str | None]:
    """Cross-match DOI title and authors against the official Crossref REST API."""
    if not record.doi:
        return True, None, None

    url = CROSSREF_WORK_URL.format(doi=quote(record.doi.strip(), safe="/"))
    message: dict = {}
    for attempt in range(2):
        try:
            resp = await client.get(
                url,
                headers={"User-Agent": f"{USER_AGENT} (mailto:{mailto})"},
            )
            if resp.status_code == 404:
                return False, 0.0, "doi_not_found"
            if resp.status_code in {429, 500, 502, 503, 504} and attempt == 0:
                await asyncio.sleep(0.6)
                continue
            resp.raise_for_status()
            message = resp.json().get("message") or {}
            break
        except Exception:
            if attempt == 0:
                await asyncio.sleep(0.6)
                continue
            return False, None, "crossref_unavailable"

    titles = message.get("title") or []
    cr_title = titles[0] if titles else ""
    similarity = compute_title_similarity(record.title, cr_title)
    if similarity < 0.85:
        return False, round(similarity, 3), "doi_title_mismatch"

    if not authors_match(record.authors_or_assignees, message.get("author") or []):
        return False, round(similarity, 3), "doi_author_mismatch"

    return True, round(similarity, 3), None


async def verify_single_source(
    record: SourceRecord,
    *,
    http_checker: HttpCheckFn,
    crossref_client: httpx.AsyncClient,
    mailto: str,
) -> SourceRecord:
    """Verify one SourceRecord against Crossref (if DOI exists) and live HTTP 200."""
    target_url = f"https://doi.org/{record.doi}" if record.doi else str(record.url)

    doi_ok, sim, doi_reason = await verify_doi_crossref(record, crossref_client, mailto)
    if not doi_ok:
        return record.model_copy(
            update={
                "crossref_matched": False,
                "title_similarity": sim,
                "verification_status": "purged",
                "purge_reason": doi_reason,
                "prisma_stage": "excluded",
                "exclusion_reason": f"Zero-trust check failed: {doi_reason}",
            }
        )

    status_code, http_err = await http_checker(target_url)
    # Fallback to landing url if doi.org check failed due to redirect bot block
    if status_code != 200 and target_url != str(record.url):
        alt_code, alt_err = await http_checker(str(record.url))
        if alt_code == 200:
            status_code, http_err = alt_code, None
        elif status_code is None:
            status_code, http_err = alt_code, alt_err

    if status_code != 200:
        reason = http_err or f"http_{status_code}"
        return record.model_copy(
            update={
                "http_status": status_code,
                "crossref_matched": bool(record.doi and doi_ok),
                "title_similarity": sim,
                "verification_status": "purged",
                "purge_reason": reason,
                "prisma_stage": "excluded",
                "exclusion_reason": f"Zero-trust link check failed: {reason}",
            }
        )

    return record.model_copy(
        update={
            "http_status": 200,
            "crossref_matched": bool(record.doi and doi_ok),
            "title_similarity": sim,
            "verification_status": "verified",
            "purge_reason": None,
            "prisma_stage": "included",
            "exclusion_reason": None,
        }
    )


async def verify_sources(
    records: list[SourceRecord],
    *,
    mailto: str = "team@code-blooded.dev",
    enable_network: bool = True,
    http_checker: HttpCheckFn | None = None,
    crossref_client: httpx.AsyncClient | None = None,
    max_concurrency: int = 3,
) -> tuple[list[SourceRecord], list[SourceRecord]]:
    """Verify all candidate sources concurrently and partition into verified vs. purged."""
    if not records:
        return [], []

    if not enable_network and http_checker is None:
        return records, []

    sem = asyncio.Semaphore(max_concurrency)
    owns_cr = crossref_client is None
    cr_client = crossref_client or httpx.AsyncClient(timeout=15.0, follow_redirects=True)
    owns_aio = http_checker is None
    aio_session = aiohttp.ClientSession(trust_env=True) if owns_aio else None

    async def _default_checker(url: str) -> tuple[int | None, str | None]:
        assert aio_session is not None
        return await check_url_liveness(url, aio_session)

    checker = http_checker or _default_checker

    async def _run_one(rec: SourceRecord) -> SourceRecord:
        async with sem:
            return await verify_single_source(
                rec,
                http_checker=checker,
                crossref_client=cr_client,
                mailto=mailto,
            )

    try:
        checked = await asyncio.gather(*(_run_one(r) for r in records))
    finally:
        if owns_cr:
            await cr_client.aclose()
        if aio_session is not None:
            await aio_session.close()

    verified = [r for r in checked if r.verification_status == "verified"]
    purged = [r for r in checked if r.verification_status == "purged"]
    return verified, purged
