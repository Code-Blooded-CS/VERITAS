# Changelog

All notable milestones and changes to **VERITAS** are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

---

## [Unreleased]
- Step 3: Agent 5 (Zero-Trust `aiohttp` HTTP 200 & Crossref DOI Auditor)
- Step 4: Academic Synthesizer & Peer-Review Critic loop
- Step 5: Live Verified/Purged badges in the Next.js Cockpit UI

---

## [0.2.0] - 2026-12-11
### Added
- **Agent 1 (Ontological Plausibility Gatekeeper):** Live Wikidata + NCBI Taxonomy lookup and biological/physical contradiction rules (`backend/app/agents/plausibility.py`).
- **Agent 2 (PRISMA 2020 Protocol Agent):** Sub-question decomposition, Boolean matrix generation, and domain capability routing (`backend/app/agents/prisma.py`).
- **Agent 3 (Free Academic Connectors):** Concurrent, keyless retrieval from arXiv, Crossref, Europe PMC, and OpenAlex with deduplication (`backend/app/connectors/academic.py`).
- **Interactive Cockpit Enhancements:** PRISMA funnel counters, retrieved literature cards, and human-in-the-loop pause/resume controls (`frontend/src/app/research/[jobId]/page.tsx`).
- **Community & Governance Files:** Added `CODE_OF_CONDUCT.md`, `FAQ.md`, `SECURITY.md`, `CITATION.cff`, `CHANGELOG.md`, and GitHub Issue/PR templates.

### Fixed
- Resolved GitHub Actions CI frontend check by anchoring `/lib/` and `/lib64/` in `.gitignore` so `frontend/src/lib/api.ts` is tracked.
- Fixed browser `EventSource` reconnect behavior on terminal job statuses (`completed`, `refuted`, `failed`).

---

## [0.1.0] - 2026-12-11
### Added
- **Phase 0 Scaffold:** Initialized FastAPI backend, SQLAlchemy async models (`research_jobs`, `sources`, `claims`, `audit_events`), LangGraph `ResearchState`, Next.js 14 App Router cockpit, `docker-compose.yml`, and GitHub Actions CI.

---

## [0.0.1] - 2026-11-25
### Added
- Complete pre-implementation documentation suite (`docs/01-PRD.md` through `docs/09-UML-AND-DFD-DIAGRAMS.md`).
- Rendered PNG and SVG exports for all 10 architecture, workflow, UML, and DFD diagrams (`docs/diagrams/`).
- Added `LICENSE` (MIT) and `CONTRIBUTING.md`.
- Initial project synopsis (`synopsis.tex`, `synopsis_multi_agent_research_assistant.md`) and `README.md`.
