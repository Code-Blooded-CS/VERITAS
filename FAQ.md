# Frequently Asked Questions (FAQ)

Plain-language answers about **VERITAS** for students, faculty reviewers, and first-time visitors.

---

### 1. What is VERITAS in simple words?
**VERITAS** (*Verified Evidence-Based Research, IP & Autonomous Synthesis System*) is an automated research assistant built for academic surveys and patent prior-art checking. Instead of just generating fluent text like a chatbot, it checks whether a topic makes scientific sense, runs a structured **PRISMA 2020** literature search, checks every website link live, and compiles cited findings.

---

### 2. Why build VERITAS when ChatGPT, Claude, or Gemini already exist?
General-purpose AI chatbots are built to answer conversationally, not to enforce academic auditability:
- **Premise Checking:** Chatbots often write speculative text even when asked about impossible ideas. VERITAS checks scientific ontologies (**Wikidata** and **NCBI Taxonomy**) first and halts impossible queries with evidence.
- **No Dead Links or Fake DOIs:** Generic AI tools frequently invent citations or output broken URLs. VERITAS checks URLs live (`HTTP 200`) and validates DOI metadata against **Crossref**.
- **Formal Methodology:** VERITAS follows **PRISMA 2020** (Identification → Screening → Eligibility → Included) and records why papers were included or excluded.
- **Literature + Patents Together:** Researchers can inspect scholarly papers alongside registered patents instead of searching separate systems.

---

### 3. Why do the docs mention "an elephant hatching an egg"?
It is our benchmark sanity-check example for **Premise Gullibility**. Because *Loxodonta* (elephants) belong to *Mammalia* (viviparous mammals, excluding monotremes like platypus and echidna), an elephant cannot hatch an egg. VERITAS detects this biological contradiction before searching papers and returns a formal refutation instead of hallucinating a review.

---

### 4. Do public users or evaluators need to pay or bring their own API keys?
**No.** VERITAS is designed around free, open scientific registries (**Wikidata, NCBI Taxonomy, arXiv, Crossref, Europe PMC, OpenAlex, USPTO**) and server-side processing—end users do not enter API keys.

---

### 5. What is the project timeline?
VERITAS is a two-semester final-year Computer Science & Engineering project by **Team Code Blooded**:
- **7th Semester (through January 15, 2027):** Complete documentation, system diagrams, Phase 1 working prototype (Plausibility Gatekeeper, PRISMA Engine, Free Academic Search, Link Audit), and 7th-semester project report.
- **8th Semester (January – June 2027):** Patent landscaping, PDF bounding-box provenance highlighting, D3.js citation network, IEEE/ACM LaTeX export, RAGAS evaluation, and final dissertation defense.

---

### 6. Who maintains VERITAS?
Maintained by **Team Code Blooded**: Pritam Jana, Sachin Kumar Singh, Rohit Kumar Ojha, Sagar Jha, and Bhaskar Raj. See [README.md](README.md) for role assignments.
