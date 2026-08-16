# Pseudonymization Service

The **Entity Detection & Pseudonymization** service is the hard gate in the SecureX AI RAG pipeline: raw chunks in → sanitized chunks out → embedding/vector store. It also owns the reverse path (RBAC-gated de-pseudonymization on read). The core differentiator vs. plain NER is **identity-level resolution** — many aliases (`Niraj Chaudhari`, `N. Chaudhari`, `Mr. Chaudhari`) → one canonical entity → one stable pseudonym (`EMPLOYEE_001`), tenant-scoped, reversible, cross-document consistent.

> **Ordering note:** the Cloud Storage doc pseudonymizes *before* chunking, but the dedicated implementation plan (and its `/entities/resolve` contract) runs it *after* chunking, operating on chunk batches. We follow the implementation plan — the gate operates on chunks; it's the more specific doc and gives a clean per-chunk API.

## Stack

| Layer | Choice |
|---|---|
| NLP service | **Python 3.11 + FastAPI** |
| NER | **spaCy** (`en_core_web_trf` or `en_core_web_lg`) |
| Fuzzy match | **rapidfuzz** (process.extractOne, ≥85 threshold) |
| Contextual disambiguation | **sentence-transformers** `all-MiniLM-L6-v2` |
| Co-reference | **fastcoref** (spaCy experimental_coref as fallback) |
| ID/regex detection | Pydantic rules + regex compiled per entity_type |
| Orchestration/RBAC | **TypeScript/Express** (existing backend) |
| Registry | **Postgres** — see schema below; **RLS** per tenant |
| Crypto | Reversible map via **Fernet** (or AES-GCM) KMS-wrapped key; irreversible entities get `reversible=false` |
| Transport | HTTP (single `/entities/resolve` + `/entities/depseudonymize`) |

## Architecture

```
Express (auth, RBAC, tenant ctx)
   │  POST /entities/resolve {tenant_id, document_id, chunks[]}
   ▼
FastAPI:
  detect (spaCy + regex + policy rules)
   → normalize (title/punct/case/abbrev)
   → resolve (exact → fuzzy → contextual → create-new)
   → pseudonymize (deterministic, reversible w/ encryption)
   → alias-learn (high conf auto-add; low conf → review queue)
   │
   ▼
Postgres (Global Entity Registry, RLS)      return {sanitized_chunks, entities_found}
```

Python service owns all registry reads/writes per request (stateless from Express's side).

## Database schema

Base tables (from `entity-pseudonymization-implementation-plan.md` §3):

- `canonical_entities` — `id`, `tenant_id`, `entity_type` (PERSON, ORG, EMPLOYEE_ID, ...), `confidence_score`
- `entity_aliases` — `raw_text`, `normalized_text`, `source_document_id`, `confidence_score`; index on `(tenant_id, normalized_text)`
- `pseudonym_mappings` — `pseudonym` (`EMPLOYEE_001`), `reversible`, `encrypted_original`; unique index on `(tenant_id, pseudonym)`
- `entity_document_links` — cross-document identity graph: `canonical_entity_id`, `document_id`, `mention_count`

Additions:

- `alias_review_queue (id, tenant_id, candidate_text, matched_canonical_id, confidence, status, reviewer)` — human-review loop (governance differentiator).
- `pseudonym_seq(tenant_id, next_val)` or per-tenant counter table — deterministic `EMPLOYEE_001`-style numbering.

**RLS from day one**, not app-level WHERE only — one service bug shouldn't leak cross-tenant data.

## Implementation phases

| Phase | Deliverable | Verify with |
|---|---|---|
| 1. Detection baseline | FastAPI endpoint: chunk in → entity spans out (spaCy + regex for employee IDs, PAN, account numbers) | Unit tests on fixture docs; span-level precision/recall |
| 2. Normalize + exact match | Normalizer pipeline + registry schema live + exact alias lookup | `N. Chaudhari` vs `Niraj Chaudhari` with seeded aliases |
| 3. Fuzzy + contextual | rapidfuzz; sentence-embedding disambiguation of ambiguous matches; new-entity creation | Ambiguity test (two "Mr. Chaudhari"s) |
| 4. Pseudonymization | Deterministic pseudonyms; encrypted reversible store; `/entities/depseudonymize` gated by RBAC | Round-trip de-pseudo test; unauthorized → 403 |
| 5. Tenant isolation + policy | RLS policies; salary/medical policy rules from the chunking doc's policy layer | Cross-tenant leak attempt test |
| 6. Alias learning + graph | Auto-add vs review queue; `entity_document_links` population | Confidence-threshold behavior tests |

Phases 1–3 are the demoable core (identity resolution is the innovation). Phase 4 is comparatively simple once 1–3 work.

## Current status

**Done (implemented, tested, deployed against Neon):**

| # | Piece | Notes |
|---|---|---|
| 1 | Detection baseline | spaCy NER (lazy-loaded; regex fallback) + regex for EMP/CUST/PRJ IDs, email, phone, PAN, SSN, account numbers (`app/patterns/enterprise.py`) |
| 2 | Normalize + exact match | title/punct/case/abbrev normalization; exact alias lookup on `entity_aliases`; new-entity creation |
| 3 | Fuzzy resolution (rapidfuzz) | `partial_ratio` scan against same-`entity_type` aliases (≥85) — handles surname → full-name merging; alias auto-learn (≥0.9) vs `alias_review_queue` below that |
| 3.5 | Contextual disambiguation | when top fuzzy candidates are within `ambiguous_match_margin` (5.0), sentence-embedding tie-break via `entity_contexts` table (`all-MiniLM-L6-v2`); deterministic top-fuzzy fallback if model/context absent |
| 4 | Pseudonymization | deterministic per-tenant counter via `pseudonym_seq` table; reversible mapping (Fernet if `PSEUDO_ENCRYPTION_KEY` set, else plaintext); `/entities/depseudonymize` gated to `admin`/`hr_manager` roles (else 403) |
| 5 | Tenant isolation (RLS) | FORCE Row-Level Security on all 7 tenant tables via `SET LOCAL app.current_tenant` per session — a query that forgets `tenant_id` returns no rows instead of leaking |
| 5.5 | Redaction policies | `redaction_policies` table (tenant or `*`, entity_type, action `pseudonymize`/`mask`/`keep`, section keywords, priority); section-specific rules beat general ones |
| — | Postgres-only persistence | in-memory registry removed; service fails fast at startup if DB unreachable |
| — | API | `/health`, `/entities/resolve`, `/entities/depseudonymize`, `/entities/pseudonymize-query` |
| — | Schema | migrations `0001_initial_registry` + `0002_pseudonym_seq` + `0003_entity_contexts` + `0004_tenant_rls_and_policies` + `0005_index_pseudonym_mappings`; tables live in Neon |
| — | Latency work | one request-scoped session; per-request alias preload; deferred commit; batched alias/review/context writes (2 round-trips per doc instead of ~4 per mention); canonical+seq+mapping fused into one atomic CTE on Postgres (`create_and_assign`, 1 round-trip per new entity); all new entities in a request allocated in **3 bulk statements** (one counter reservation + canonical insert + mapping insert, Postgres) — ~1 round-trip total regardless of entity count; deterministic types (EMAIL/PHONE/IDs/PAN/SSN/ACCOUNT/GSTIN/INVOICE/MONEY/DATE) skip fuzzy scanning; per-tenant alias + policy snapshot caches (TTL, invalidated on writes); per-mention timing in logs; 20s background DB keepalive to stop Neon compute autosuspend from dominating warm-request latency |

**Known behavior:** resolution order is exact → fuzzy (rapidfuzz `partial_ratio`, same entity type, ≥85) → (if ambiguous) contextual disambiguation → new-entity, gated by redaction policy (default `pseudonymize`; `mask` → `[REDACTED]`, `keep` → left as-is). Detection: regex patterns (email, phone, EMP/CUST/PRJ IDs, PAN, SSN, account numbers, GSTIN, invoices) always win over spaCy labels on overlapping spans, so phone numbers are never mislabeled as dates/places. Fuzzy hits auto-add high-confidence aliases (≥0.9) or route to the review queue; high-confidence learning is collected per request and flushed in one batch, and fuzzy scanning includes aliases learned within the same request (so a lone first name merges with the full name seen earlier in the document). Every resolved mention stores its context window (±120 chars) in `entity_contexts`. Contextual disambiguation needs `sentence-transformers` installed and `0003` applied (model is preloaded at startup, so requests never pay model load); otherwise it degrades to the top fuzzy candidate. Deterministic entity types (email, phone, IDs, PAN/SSN, account numbers, GSTIN, invoices, money, dates) resolve exact-only — they never merge via fuzzy matching. RLS enforcement requires `0004` applied on Postgres (SQLite tests bypass the GUC). spaCy tags full names well but rarely lone first names. Tests: 54 pass, 3 skip (spaCy/sentence-transformers-dependent).

**Left to build (by plan phase):**

| Phase | What | Dependency |
|---|---|---|
| 6 | Cross-document graph — populate `entity_document_links` (mention counts); full alias-learning loop wired into resolution | — |

**Stretch / polish:** co-reference resolution via `fastcoref`; async ingestion queue; admin API/UI for the alias review queue and redaction policies.

## API contract (Express ↔ Python)

```
POST /entities/resolve
{
  "tenant_id": "uuid",
  "document_id": "uuid",
  "chunks": [{ "chunk_id": "uuid", "text": "..." }]
}

→ Response:
{
  "sanitized_chunks": [
    { "chunk_id": "uuid", "text": "EMPLOYEE_001 approved the payroll document." }
  ],
  "entities_found": [
    { "mention": "Niraj Chaudhari", "canonical_id": "uuid", "pseudonym": "EMPLOYEE_001", "confidence": 0.97 }
  ]
}
```

## Open decisions / risks

1. **Sync vs async ingestion** — batch sync per request is simplest for the capstone; async (queue) only if throughput matters.
2. **Embedding model parity** — query-pseudonymization (Query Processing doc §5) requires the same resolution engine on the query side; reuse the same service for `/entities/pseudonymize-query` to keep consistency.
3. **Confidence floor values** need tuning against the real corpus — bake as config, not constants.
4. **Ordering discrepancy** between docs (pseudo before vs after chunking) — resolved above; keep the note in the write-up since chunking also overlaps pseudonymization with security-section boundaries.

## Reference docs

- `entity-pseudonymization-implementation-plan.md`
- `Entity Detection & Pseudonymization Flow Design.md`
- `Upload Pipeline & Chunking Strategy.md`
- `Cloud Storage Architecture Design & Ingestion Pipeline.md`
- `Query Processing & Metadata Filtering Architecture Design & Semantic Retrieval Flow Design.md`
- `Retrieval Pipeline Review.md`

## Running locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m spacy download en_core_web_lg
uvicorn app.main:app --reload
```

Open `http://localhost:8000/docs` for the interactive API. Postgres is required: create a database, set `PSEUDO_DATABASE_URL`, run `alembic upgrade head` to create the tables, then start the service — it fails fast at startup if the database is unreachable. If spaCy/cryptography aren't installed, detection falls back to regex-only and reversible mappings are stored in plaintext.

### Project layout

```
app/
├── main.py                 # FastAPI entrypoint
├── core/                   # config (pydantic-settings), logging
├── api/                    # routers + registry dependency
│   └── routes/             # /health, /entities/resolve, /entities/depseudonymize, /entities/pseudonymize-query
├── schemas/                # API models + internal domain dataclasses
├── services/               # detection, normalization, resolution, pseudonymization, alias_learning, registry
├── models/                 # SQLAlchemy models (Global Entity Registry)
├── patterns/               # regex patterns for enterprise entities
└── db/                     # engine/session setup
alembic/                    # migrations (0001_initial_registry, 0002_pseudonym_seq, 0003_entity_contexts, 0004_tenant_rls_and_policies)
tests/                      # pytest suite (regex-based tests run without spaCy)
```
