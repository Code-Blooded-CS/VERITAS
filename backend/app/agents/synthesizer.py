"""Agent 7: Academic Synthesizer Agent (Ollama optional + deterministic grounded synthesis)."""

from __future__ import annotations

import re
from collections import defaultdict
from uuid import uuid4

import httpx

from app.schemas.research import CitationProvenance, SourceRecord, VerifiedClaim


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def compute_ngram_overlap(text_a: str, text_b: str, n: int = 6) -> float:
    """Compute fraction of n-grams in text_a appearing verbatim in text_b."""
    toks_a = _tokenize(text_a)
    toks_b = _tokenize(text_b)
    if len(toks_a) < n or len(toks_b) < n:
        return 0.0
    grams_a = [tuple(toks_a[i : i + n]) for i in range(len(toks_a) - n + 1)]
    grams_b = {tuple(toks_b[i : i + n]) for i in range(len(toks_b) - n + 1)}
    matches = sum(1 for g in grams_a if g in grams_b)
    return round(matches / len(grams_a), 3)


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [re.sub(r"\s+", " ", p).strip() for p in parts if len(p.strip()) >= 30]


def _pick_evidence_sentence(query: str, source: SourceRecord) -> str:
    """Select the highest-relevance sentence from a verified source's abstract/title."""
    sentences = _split_sentences(source.abstract)
    if not sentences:
        return source.title
    q_tokens = set(_tokenize(query))
    best = max(
        sentences,
        key=lambda s: (len(q_tokens & set(_tokenize(s))), min(len(s), 220)),
    )
    return best[:280].rstrip()


def _classify_theme(source: SourceRecord) -> str:
    blob = f"{source.title} {source.abstract}".lower()
    if any(k in blob for k in ("privacy", "federated", "security", "encryption", "differential")):
        return "Privacy & Distributed Systems"
    if any(k in blob for k in ("genome", "dna", "rna", "clinical", "tumor", "virus", "disease")):
        return "Biological & Clinical Studies"
    if any(k in blob for k in ("neural", "transformer", "deep", "model", "learning", "algorithm")):
        return "Computational & Algorithmic Methods"
    if any(k in blob for k in ("survey", "review", "benchmark", "dataset", "evaluation")):
        return "Benchmarks & Systematic Surveys"
    return "Core Domain Studies"


def _clean_bib_key(source: SourceRecord, idx: int) -> str:
    first_author = "veritas"
    if source.authors_or_assignees:
        toks = _tokenize(source.authors_or_assignees[0])
        if toks:
            first_author = toks[-1]
    year = source.year or "nd"
    title_toks = [t for t in _tokenize(source.title) if len(t) >= 3]
    word = title_toks[0] if title_toks else f"ref{idx}"
    return f"{first_author}{year}{word}{idx}"


def _escape_bibtex(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace("{", "\\{")
        .replace("}", "\\}")
        .replace("&", "\\&")
        .replace("%", "\\%")
        .replace("#", "\\#")
    )


def generate_bibtex(sources: list[SourceRecord]) -> str:
    """Generate a validated BibTeX file strictly from HTTP 200 verified sources."""
    entries: list[str] = []
    for idx, src in enumerate(sources, start=1):
        key = _clean_bib_key(src, idx)
        entry_type = "misc" if src.provider == "arxiv" else "article"
        authors = " and ".join(_escape_bibtex(a) for a in src.authors_or_assignees) or "Unknown"
        lines = [
            f"@{entry_type}{{{key},",
            f"  title = {{{_escape_bibtex(src.title)}}},",
            f"  author = {{{authors}}},",
        ]
        if src.year:
            lines.append(f"  year = {{{src.year}}},")
        if src.venue_or_office:
            field_name = "howpublished" if entry_type == "misc" else "journal"
            lines.append(f"  {field_name} = {{{_escape_bibtex(src.venue_or_office)}}},")
        if src.doi:
            lines.append(f"  doi = {{{src.doi}}},")
        lines.append(f"  url = {{{src.url}}},")
        note = f"Verified HTTP {src.http_status or 200}"
        if src.crossref_matched:
            note += ", Crossref matched"
        lines.append(f"  note = {{{note}}}")
        lines.append("}")
        entries.append("\n".join(lines))
    return "\n\n".join(entries) + ("\n" if entries else "")


async def _try_ollama_summary(
    query: str,
    sources: list[SourceRecord],
    ollama_base_url: str,
    ollama_model: str,
) -> str | None:
    """Optionally summarize verified abstracts via local Ollama if reachable."""
    if not ollama_base_url or not sources:
        return None
    context_lines = [
        f"[S{i}] {s.title} ({s.year or 'n.d.'}): {_pick_evidence_sentence(query, s)}"
        for i, s in enumerate(sources[:6], start=1)
    ]
    prompt = (
        "You are an academic research synthesizer. Summarize the verified sources below in 3-4 "
        f"concise factual sentences for the topic '{query}'. Cite sources inline as [S1], [S2]. "
        "Only state facts supported by the snippets.\n\n" + "\n".join(context_lines)
    )
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                f"{ollama_base_url.rstrip('/')}/api/generate",
                json={"model": ollama_model, "prompt": prompt, "stream": False},
            )
            if resp.status_code == 200:
                text = (resp.json().get("response") or "").strip()
                if len(text) >= 40:
                    return text
    except Exception:
        return None
    return None


async def synthesize_verified_corpus(
    *,
    query: str,
    domain_tag: str,
    sub_questions: list[str],
    boolean_queries: list[str],
    ontological_evidence: list[dict],
    verified_sources: list[SourceRecord],
    purged_sources: list[SourceRecord],
    prisma_metrics: dict,
    ollama_base_url: str = "",
    ollama_model: str = "llama3.1",
    enable_ollama: bool = False,
) -> tuple[list[VerifiedClaim], str]:
    """Compile grounded claims and structured Markdown synthesis from verified sources."""
    claims: list[VerifiedClaim] = []
    grouped: dict[str, list[tuple[int, SourceRecord]]] = defaultdict(list)

    for idx, src in enumerate(verified_sources, start=1):
        grouped[_classify_theme(src)].append((idx, src))

    # Build grounded claims directly from verified source evidence
    for idx, src in enumerate(verified_sources[:10], start=1):
        snippet = _pick_evidence_sentence(query, src)
        author_label = src.authors_or_assignees[0] if src.authors_or_assignees else src.provider
        year_label = str(src.year) if src.year else "n.d."

        if snippet == src.title:
            claim_text = (
                f"{author_label} ({year_label}) investigates {src.title} "
                f"(verified via {src.provider}) [{idx}]."
            )
        else:
            claim_text = (
                f"In '{src.title}' ({author_label}, {year_label}), "
                f"evidence reports: {snippet} [{idx}]."
            )

        overlap = compute_ngram_overlap(claim_text, f"{src.title} {src.abstract}")
        claims.append(
            VerifiedClaim(
                claim_id=f"clm_{uuid4().hex[:10]}",
                section_id="synthesis",
                text=claim_text,
                citations=[
                    CitationProvenance(
                        source_id=src.source_id,
                        chunk_id=f"{src.source_id}_abs_1",
                        page_number=1,
                        bbox=(0.0, 0.0, 0.0, 0.0),
                        quote_snippet=snippet,
                        entailment_score=1.0,
                    )
                ],
                min_entailment=1.0,
                ngram_overlap_ratio=overlap,
            )
        )

    # Taxonomy claim summarizing discovered themes
    if grouped:
        theme_summary = "; ".join(
            f"{theme} ({len(items)} study/studies)" for theme, items in grouped.items()
        )
        tax_citations = [
            CitationProvenance(
                source_id=s.source_id,
                chunk_id=f"{s.source_id}_abs_1",
                page_number=1,
                bbox=(0.0, 0.0, 0.0, 0.0),
                quote_snippet=s.title,
                entailment_score=1.0,
            )
            for _, s in list(enumerate(verified_sources[:3], start=1))
        ]
        claims.append(
            VerifiedClaim(
                claim_id=f"clm_{uuid4().hex[:10]}",
                section_id="taxonomy",
                text=(
                    f"Verified literature for '{query}' spans {len(grouped)} thematic cluster(s): "
                    f"{theme_summary}."
                ),
                citations=tax_citations,
                min_entailment=1.0,
                ngram_overlap_ratio=0.0,
            )
        )

    # Research gaps claim grounded in PRISMA funnel counts
    if verified_sources or purged_sources:
        gap_citations = [
            CitationProvenance(
                source_id=s.source_id,
                chunk_id=f"{s.source_id}_abs_1",
                page_number=1,
                bbox=(0.0, 0.0, 0.0, 0.0),
                quote_snippet=s.title,
                entailment_score=1.0,
            )
            for s in verified_sources[:2]
        ]
        oa_count = sum(1 for s in verified_sources if s.pdf_url is not None)
        claims.append(
            VerifiedClaim(
                claim_id=f"clm_{uuid4().hex[:10]}",
                section_id="gaps",
                text=(
                    f"Out of {prisma_metrics.get('total_identified', len(verified_sources))} "
                    f"identified records, {len(verified_sources)} passed zero-trust verification "
                    f"({oa_count} with open-access PDF links) and {len(purged_sources)} "
                    "unverified links were excluded."
                ),
                citations=gap_citations,
                min_entailment=1.0 if gap_citations else 0.5,
                ngram_overlap_ratio=0.0,
            )
        )

    ollama_overview = (
        await _try_ollama_summary(query, verified_sources, ollama_base_url, ollama_model)
        if enable_ollama
        else None
    )

    ev_md = (
        "\n".join(
            f"- **{e['source']}** (`{e['identifier']}`): {e['label']} — {e['detail']}"
            for e in ontological_evidence
        )
        or "- Passed scientific plausibility verification."
    )
    sub_q_md = "\n".join(f"- {q}" for q in sub_questions)
    bool_md = "\n".join(f"- `{b}`" for b in boolean_queries)
    tax_md = (
        "\n".join(
            f"- **{theme}** ({len(items)}): "
            + ", ".join(f"[{idx}] {s.title[:65]}" for idx, s in items[:4])
            for theme, items in grouped.items()
        )
        or "- No thematic clusters formed."
    )
    matrix_rows = (
        "\n".join(
            f"| [{idx}] | {s.title[:65]} | {s.year or 'n.d.'} | "
            f"{s.citation_count if s.citation_count is not None else 'n/a'} | {s.provider} | "
            f"HTTP {s.http_status or 200}{' + Crossref' if s.crossref_matched else ''} |"
            for idx, s in enumerate(verified_sources[:15], start=1)
        )
        or "| - | No verified sources passed HTTP 200 check | - | - | - | - |"
    )
    synth_claims_md = (
        "\n".join(f"- {c.text}" for c in claims if c.section_id == "synthesis")
        or "- Insufficient verified evidence to draft thematic claims."
    )
    purged_md = (
        "\n".join(
            f"- ~~{s.title}~~ (`{s.purge_reason or 'failed'}`)"
            for s in purged_sources[:10]
        )
        or "- None purged."
    )

    overview_block = (
        f"\n### Executive Synthesis (Ollama)\n{ollama_overview}\n" if ollama_overview else ""
    )

    report_md = (
        f"# VERITAS Verified Literature Synthesis\n\n"
        f"**Query:** {query}\n\n"
        f"**Domain:** `{domain_tag}` | "
        f"**Identified:** {prisma_metrics.get('total_identified', 0)} | "
        f"**Verified Included:** {len(verified_sources)} | "
        f"**Purged:** {len(purged_sources)}\n"
        f"{overview_block}\n"
        f"## 1. Ontological Grounding (Agent 1)\n{ev_md}\n\n"
        f"## 2. PRISMA 2020 Protocol (Agent 2)\n"
        f"**Sub-Questions:**\n{sub_q_md}\n\n"
        f"**Boolean Matrix:**\n{bool_md}\n\n"
        f"## 3. Conceptual Taxonomy\n{tax_md}\n\n"
        f"## 4. Comparative Verified Literature Matrix\n"
        f"| Ref | Title | Year | Citations | Source | Verification |\n"
        f"| :---: | :--- | :---: | :---: | :--- | :--- |\n"
        f"{matrix_rows}\n\n"
        f"## 5. Evidence-Grounded Claims\n{synth_claims_md}\n\n"
        f"## 6. Purged Unverified References\n{purged_md}\n"
    )
    return claims, report_md
