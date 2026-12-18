"""Research job lifecycle, SSE telemetry, and graph endpoints."""

import json
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.events import event_bus
from app.db.models import AuditEventORM, ClaimORM, ResearchJobORM, SourceORM
from app.db.session import AsyncSessionLocal, get_db
from app.graph.state import ResearchState
from app.graph.workflow import build_veritas_graph
from app.schemas.research import (
    CitationProvenance,
    GraphEdge,
    GraphNode,
    GraphResponse,
    PRISMAFunnelMetrics,
    ResearchCreateRequest,
    ResearchCreateResponse,
    ResearchJobResponse,
    ResumeCheckpointRequest,
    SourceRecord,
    VerifiedClaim,
)

router = APIRouter(prefix="/research", tags=["research"])


async def _record_audit(
    db: AsyncSession, job_id: str, stage: str, event_type: str, payload: dict
) -> None:
    db.add(
        AuditEventORM(
            id=f"aud_{uuid4().hex[:10]}",
            job_id=job_id,
            stage=stage,
            event_type=event_type,
            payload_json=payload,
        )
    )


def _build_initial_state(job_id: str, query: str, config: dict) -> ResearchState:
    return {
        "job_id": job_id,
        "query": query,
        "config": config,
        "domain_tag": "general",
        "plausibility_verdict": "pending",
        "ontological_evidence": [],
        "refutation_summary": None,
        "sub_questions": [],
        "boolean_queries": [],
        "arxiv_search_query": "",
        "openalex_search_query": "",
        "active_connectors": [],
        "inclusion_criteria": [],
        "exclusion_criteria": [],
        "raw_sources": [],
        "verified_sources": [],
        "purged_sources": [],
        "prisma_metrics": {},
        "draft_claims": [],
        "report_markdown": "",
        "critic_feedback": {},
        "loop_count": 0,
    }


async def _persist_discovery_and_complete(
    db: AsyncSession,
    job: ResearchJobORM,
    result: dict,
) -> None:
    """Persist verified/purged sources, PRISMA counts, and final summary report."""
    verified_sources = result.get("verified_sources", [])
    purged_sources = result.get("purged_sources", [])
    all_sources = verified_sources + purged_sources
    if not all_sources:
        all_sources = result.get("raw_sources", [])

    evidence = result.get("ontological_evidence", [])
    prisma_data = result.get("prisma_metrics") or PRISMAFunnelMetrics().model_dump()

    for item in all_sources:
        db.add(
            SourceORM(
                id=item["source_id"],
                job_id=job.id,
                source_type=item["source_type"],
                provider=item["provider"],
                doi_or_patent_id=item.get("doi") or item.get("patent_number"),
                title=item["title"],
                authors_json=item.get("authors_or_assignees", []),
                year=item.get("year"),
                venue_or_office=item.get("venue_or_office"),
                url=str(item["url"]),
                pdf_url=str(item["pdf_url"]) if item.get("pdf_url") else None,
                abstract=item.get("abstract", ""),
                http_status=item.get("http_status"),
                crossref_matched=bool(item.get("crossref_matched", False)),
                title_similarity=item.get("title_similarity"),
                verification_status=item.get("verification_status", "pending"),
                purge_reason=item.get("purge_reason"),
                license_tag=item.get("license_tag", "Unknown"),
                prisma_stage=item.get("prisma_stage", "identified"),
                exclusion_reason=item.get("exclusion_reason"),
            )
        )
        if item.get("verification_status") == "verified":
            await event_bus.publish(
                job.id,
                "source_verified",
                "verification",
                {
                    "source_id": item["source_id"],
                    "title": item["title"],
                    "http_status": item.get("http_status"),
                    "crossref_matched": item.get("crossref_matched", False),
                },
            )
        elif item.get("verification_status") == "purged":
            await event_bus.publish(
                job.id,
                "source_purged",
                "verification",
                {
                    "title": item["title"],
                    "url": str(item["url"]),
                    "reason": item.get("purge_reason"),
                },
            )

    job.status = "completed"
    job.prisma_json = prisma_data
    await event_bus.publish(job.id, "prisma_updated", "verification", prisma_data)

    sub_q_md = "\n".join(f"- {q}" for q in result.get("sub_questions", []))
    bool_md = "\n".join(f"- `{b}`" for b in result.get("boolean_queries", []))
    ev_md = (
        "\n".join(
            f"- **{e['source']}** (`{e['identifier']}`): {e['label']} — {e['detail']}"
            for e in evidence
        )
        or "- Passed scientific plausibility checks."
    )
    verified_md = (
        "\n".join(
            f"{idx}. **{s['title']}** ({s.get('year') or 'n.d.'}) — "
            f"[{s['provider']}]({s['url']}) · `HTTP {s.get('http_status') or 200}`"
            for idx, s in enumerate(verified_sources[:15], start=1)
        )
        or "- No sources passed zero-trust verification in this query window."
    )
    purged_md = (
        "\n".join(
            f"- ~~{s['title']}~~ (`{s.get('purge_reason', 'failed')}`)"
            for s in purged_sources[:10]
        )
        or "- None purged."
    )
    job.report_md = (
        f"# VERITAS Zero-Trust Research Summary\n\n"
        f"**Query:** {job.query}\n\n"
        f"**Domain:** `{job.domain_tag}` | "
        f"**Plausibility:** `{job.plausibility_verdict}` | "
        f"**Identified:** {prisma_data.get('total_identified', 0)} | "
        f"**Verified Included:** {len(verified_sources)} | "
        f"**Purged:** {len(purged_sources)}\n\n"
        f"### 1. Ontological Grounding (Agent 1)\n{ev_md}\n\n"
        f"### 2. PRISMA 2020 Protocol (Agent 2)\n"
        f"**Sub-Questions:**\n{sub_q_md}\n\n"
        f"**Boolean Matrix:**\n{bool_md}\n\n"
        f"### 3. Verified Literature (Agent 3 & Agent 5)\n{verified_md}\n\n"
        f"### 4. Purged Unverified References\n{purged_md}"
    )
    await event_bus.publish(
        job.id,
        "completed",
        "finalize",
        {"status": "completed", "message": "Zero-trust verification finished"},
    )


async def _run_scaffold_pipeline(job_id: str, req: ResearchCreateRequest) -> None:
    """Execute the automated LangGraph pipeline asynchronously and emit SSE events."""
    graph = build_veritas_graph()
    async with AsyncSessionLocal() as db:
        job = await db.get(ResearchJobORM, job_id)
        if not job:
            return
        job.status = "running"
        await _record_audit(db, job_id, "orchestrator", "stage_started", {"stage": "plausibility"})
        await db.commit()

    await event_bus.publish(
        job_id,
        "stage_started",
        "plausibility",
        {"agent_name": "Plausibility Gatekeeper", "message": "Evaluating scientific premise"},
    )

    initial_state = _build_initial_state(job_id, req.query, req.model_dump())
    result = await graph.ainvoke(initial_state)

    async with AsyncSessionLocal() as db:
        job = await db.get(ResearchJobORM, job_id)
        if not job:
            return

        job.domain_tag = result.get("domain_tag")
        job.plausibility_verdict = result.get("plausibility_verdict")
        job.refutation_summary = result.get("refutation_summary")
        evidence = result.get("ontological_evidence", [])

        await event_bus.publish(
            job_id,
            "plausibility_result",
            "plausibility",
            {
                "verdict": job.plausibility_verdict,
                "domain_tag": job.domain_tag,
                "evidence": evidence,
                "refutation_summary": job.refutation_summary,
            },
        )

        if job.plausibility_verdict == "refuted":
            job.status = "refuted"
            await event_bus.publish(
                job_id,
                "completed",
                "plausibility",
                {"status": "refuted", "refutation_summary": job.refutation_summary},
            )
        elif req.human_checkpoint:
            cfg = dict(job.config_json or {})
            cfg["paused_state"] = {
                "sub_questions": result.get("sub_questions", []),
                "boolean_queries": result.get("boolean_queries", []),
                "inclusion_criteria": result.get("inclusion_criteria", []),
                "exclusion_criteria": result.get("exclusion_criteria", []),
                "ontological_evidence": evidence,
            }
            job.config_json = cfg
            job.status = "awaiting_approval"
            await event_bus.publish(
                job_id,
                "prisma_ready",
                "prisma",
                {
                    "sub_questions": result.get("sub_questions", []),
                    "boolean_queries": result.get("boolean_queries", []),
                    "inclusion_criteria": result.get("inclusion_criteria", []),
                    "awaiting_approval": True,
                },
            )
        else:
            await _persist_discovery_and_complete(db, job, result)

        await _record_audit(
            db,
            job_id,
            "orchestrator",
            "pipeline_finished",
            {"status": job.status, "plausibility_verdict": job.plausibility_verdict},
        )
        await db.commit()


@router.post("", response_model=ResearchCreateResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_research_job(
    payload: ResearchCreateRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> ResearchCreateResponse:
    """Create a research job and enqueue the LangGraph pipeline."""
    job_id = f"job_{uuid4().hex[:12]}"
    job = ResearchJobORM(
        id=job_id,
        query=payload.query,
        config_json=payload.model_dump(),
        status="queued",
    )
    db.add(job)
    await db.commit()

    background_tasks.add_task(_run_scaffold_pipeline, job_id, payload)
    return ResearchCreateResponse(
        job_id=job_id,
        status="queued",
        stream_url=f"/api/v1/research/{job_id}/stream",
    )


@router.get("/{job_id}", response_model=ResearchJobResponse)
async def get_research_job(
    job_id: str, db: AsyncSession = Depends(get_db)
) -> ResearchJobResponse:
    """Return full research state, PRISMA counts, sources, and synthesized claims."""
    job = await db.get(ResearchJobORM, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Research job not found")

    src_rows = (
        await db.execute(select(SourceORM).where(SourceORM.job_id == job_id))
    ).scalars().all()
    claim_rows = (
        await db.execute(select(ClaimORM).where(ClaimORM.job_id == job_id))
    ).scalars().all()

    sources = [
        SourceRecord(
            source_id=row.id,
            source_type=row.source_type,  # type: ignore[arg-type]
            provider=row.provider,  # type: ignore[arg-type]
            title=row.title,
            authors_or_assignees=row.authors_json or [],
            year=row.year,
            venue_or_office=row.venue_or_office,
            doi=row.doi_or_patent_id if row.source_type == "academic" else None,
            patent_number=row.doi_or_patent_id if row.source_type == "patent" else None,
            url=row.url,  # type: ignore[arg-type]
            pdf_url=row.pdf_url,  # type: ignore[arg-type]
            abstract=row.abstract,
            http_status=row.http_status,
            crossref_matched=row.crossref_matched,
            title_similarity=row.title_similarity,
            verification_status=row.verification_status,  # type: ignore[arg-type]
            purge_reason=row.purge_reason,
            license_tag=row.license_tag,  # type: ignore[arg-type]
            prisma_stage=row.prisma_stage,  # type: ignore[arg-type]
            exclusion_reason=row.exclusion_reason,
        )
        for row in src_rows
    ]

    claims = [
        VerifiedClaim(
            claim_id=row.id,
            section_id=row.section_id,
            text=row.claim_text,
            citations=[CitationProvenance(**c) for c in (row.citations_json or [])],
            min_entailment=row.min_entailment,
            ngram_overlap_ratio=row.ngram_overlap,
        )
        for row in claim_rows
    ]

    prisma = PRISMAFunnelMetrics(**job.prisma_json) if job.prisma_json else None

    return ResearchJobResponse(
        job_id=job.id,
        query=job.query,
        status=job.status,  # type: ignore[arg-type]
        domain_tag=job.domain_tag,
        plausibility_verdict=job.plausibility_verdict,  # type: ignore[arg-type]
        refutation_summary=job.refutation_summary,
        prisma_metrics=prisma,
        sources=sources,
        claims=claims,
        report_markdown=job.report_md,
        critic_loops_used=job.critic_loops_used,
    )


@router.post("/{job_id}/resume")
async def resume_research_checkpoint(
    job_id: str,
    payload: ResumeCheckpointRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Resume a paused PRISMA checkpoint with user-approved queries and criteria."""
    job = await db.get(ResearchJobORM, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Research job not found")
    if job.status != "awaiting_approval":
        raise HTTPException(status_code=409, detail=f"Job is in '{job.status}' state")

    config = dict(job.config_json or {})
    paused_state = dict(config.get("paused_state") or {})
    config["approved_criteria"] = payload.model_dump()
    config["checkpoint_approved"] = True
    job.config_json = config
    await _record_audit(db, job_id, "prisma", "checkpoint_resumed", payload.model_dump())

    if not payload.approved:
        job.status = "failed"
        await db.commit()
        await event_bus.publish(job_id, "error", "prisma", {"approved": False})
        return {"job_id": job_id, "status": job.status}

    graph = build_veritas_graph()
    resume_state = _build_initial_state(job_id, job.query, config)
    result = await graph.ainvoke(resume_state)
    if paused_state.get("ontological_evidence") and not result.get("ontological_evidence"):
        result["ontological_evidence"] = paused_state["ontological_evidence"]
    if payload.boolean_queries:
        result["boolean_queries"] = payload.boolean_queries

    await _persist_discovery_and_complete(db, job, result)
    await db.commit()
    return {"job_id": job_id, "status": job.status}


@router.get("/{job_id}/graph", response_model=GraphResponse)
async def get_citation_graph(
    job_id: str, db: AsyncSession = Depends(get_db)
) -> GraphResponse:
    """Build D3.js nodes and edges from verified sources for a research job."""
    job = await db.get(ResearchJobORM, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Research job not found")

    src_rows = (
        await db.execute(
            select(SourceORM).where(
                SourceORM.job_id == job_id,
                SourceORM.verification_status != "purged",
            )
        )
    ).scalars().all()

    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []
    seen_authors: set[str] = set()

    for row in src_rows:
        nodes.append(
            GraphNode(
                id=row.id,
                label=row.title,
                node_type="patent" if row.source_type == "patent" else "academic",
                year=row.year,
                verified=row.verification_status == "verified",
            )
        )
        for author in (row.authors_json or [])[:3]:
            author_id = f"author:{author}"
            if author_id not in seen_authors:
                seen_authors.add(author_id)
                nodes.append(
                    GraphNode(id=author_id, label=author, node_type="author", verified=True)
                )
            edges.append(GraphEdge(source=row.id, target=author_id, relation="authored_by"))

    return GraphResponse(nodes=nodes, edges=edges)


@router.get("/{job_id}/stream")
async def stream_research_events(job_id: str, db: AsyncSession = Depends(get_db)):
    """Stream real-time telemetry events for a job via Server-Sent Events (SSE)."""
    job = await db.get(ResearchJobORM, job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Research job not found")

    async def event_generator():
        initial_payload = json.dumps({"job_id": job_id, "status": job.status})
        yield f"event: snapshot\ndata: {initial_payload}\n\n"

        if job.status in {"completed", "refuted", "failed"}:
            return

        async for evt in event_bus.subscribe(job_id):
            yield f"event: {evt.type}\ndata: {evt.model_dump_json()}\n\n"
            if evt.type in {"completed", "error"}:
                break

    return StreamingResponse(event_generator(), media_type="text/event-stream")
