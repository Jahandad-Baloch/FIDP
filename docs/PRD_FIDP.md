# Product Requirements Document: Financial Intelligent Document Processing (FIDP)

**Version:** 1.0 (baseline for initial release) **Status:** Draft for build kickoff **Basis:** Architecture decisions, post-hoc grounding strategy, frontend data models, geometry index prototype, and Pydantic contract models

---

## 1. Overview

### 1.1 Product summary

FIDP is a self-hosted web application that turns native (digital) financial PDFs, starting with bank statements and invoices, into structured, validated JSON. Every extracted value is linked back to the exact words on the source page. A reviewer sees the PDF and the JSON side by side. Clicking a value in one pane highlights its source in the other. Low-confidence, ambiguous and unlinked fields are routed to a review queue before the data is approved and exported.

### 1.2 Problem

LLM-based extraction produces schema-valid JSON quickly, but reviewers cannot trust it without finding each value in the source document. Existing options each fall short:

- **Plain LLM extraction** gives no evidence trail. Asking an LLM for coordinates produces hallucinated boxes.
- **Layout-aware cloud services** return geometry, but their output does not match the buyer's schema, and they send sensitive documents to a third party.
- **Manual re-keying and spot checks** are slow and error-prone, especially where the same amount appears several times on a statement.

### 1.3 Solution approach

The product separates three jobs and gives each to the tool that does it best:

1. **The LLM** produces schema-conformant values (what it is good at).
2. **pdfplumber** produces exact geometry: words, lines, segments, table rows and column roles.
3. **A deterministic aligner** links each JSON value to its words and stores the links in a provenance map, kept outside the extraction JSON and keyed by JSON Pointer.

Arithmetic checks (running-balance chain, summary totals) verify the result independently of the model.

### 1.4 Product strategy: open core, one codebase

The product serves two goals from one codebase:

|  | Public GitHub edition | Upwork catalog offering |
| --- | --- | --- |
| What it is | The full working app, run with `docker compose up` on synthetic demo documents | A service built on the same code: deploy, configure and customize for a client |
| What it proves | Architecture, code quality, testing, tooling | Delivery of working systems |
| Revenue | None | Setup, custom document types, bank-specific adapters, private or local-LLM deployment, integrations, support |

The public repo is licensed Apache-2.0. Premium extras (additional bank or vendor adapters, SSO, hardened deployment pack) stay in a private tier and are out of scope for this PRD's initial release.

---

## 2. Goals, Non-Goals and Success Metrics

### 2.1 Goals

- **G1.** Extract structured data from native bank-statement and invoice PDFs with every value traceable to source words.
- **G2.** Make human review fast: a reviewer should only look at fields that need attention.
- **G3.** Keep sensitive documents under the customer's control: self-hosted, bring-your-own key, optional local LLM.
- **G4.** Make adding a new document type a bounded, documented task (a plugin, not a core change).
- **G5.** Serve as a credible portfolio piece: tested, typed, observable, with published evaluation results.

### 2.2 Success metrics

All targets are measured on the labeled synthetic evaluation set unless stated otherwise. They are initial targets to be confirmed after the first evaluation run.

| Metric | Definition | Target (v1.0) |
| --- | --- | --- |
| Alignment coverage | Share of extracted leaf values with a link status other than `unlinked` | ≥ 95% on bank statements, ≥ 90% on invoices |
| Alignment precision | Share of `exact` and `fuzzy` links whose spans match ground-truth words | ≥ 98% for `exact` links |
| Arithmetic integrity | Statements where the running-balance chain and summary totals reconcile on the geometry index | 100% on the Scotiabank-format fixtures |
| Review load | Share of leaf fields placed in the review queue under the default HITL policy on clean documents | ≤ 10% |
| Time to first review | Upload to document reaching `needs_review` (10-page statement, hosted LLM) | ≤ 60 s p95 |
| Setup effort | Clone to working demo with synthetic data | ≤ 10 minutes, one command |
| Extensibility | Time for an engineer to add a new document type following the guide | ≤ 2 working days (excluding adapter work for novel layouts) |

---

## 3. User Personas

### 3.1 Primary persona: Reviewer (Rina, finance operations analyst)

- **Role:** Verifies extracted data before it enters accounting or lending workflows.
- **Needs:** See the source for every value, correct mistakes quickly, trust what she approves.
- **Pain points today:** Re-keys data, hunts for numbers on multi-page statements, cannot tell which values the model guessed.
- **Success looks like:** Approves a clean statement in minutes and only inspects flagged fields.

### 3.2 Secondary persona: Operator / Admin (Omar, IT or operations lead at the client)

- **Role:** Deploys, configures and maintains the system.
- **Needs:** Simple deployment, controlled credentials, choice of LLM provider (including local), clear failure visibility.
- **Pain points:** Data-residency and privacy concerns, opaque third-party services, secrets in browsers.
- **Success looks like:** Runs three containers, sets a master key, supplies a provider key or local endpoint, and sees pipeline health.

### 3.3 Secondary persona: Integrator / Developer (Dev, client engineer or freelancer)

- **Role:** Adds document types, adapters and exports.
- **Needs:** A clear plugin contract, generated types, tests, an evaluation harness.
- **Success looks like:** Copies `_template`, fills five files, and sees alignment metrics for the new type.

### 3.4 Evaluator persona: Hiring manager or prospective client (Hana)

- **Role:** Reviews the public repo and demo to judge engineering quality and fit.
- **Needs:** A working demo in minutes, ADRs, published eval results, readable architecture.
- **Success looks like:** Runs `docker compose up`, sees the PDF-to-JSON sync demo, reads the README results.

---

## 4. User Journeys

### 4.1 Journey A: Upload and process a document (Reviewer)

1. Rina opens the queue and drags one or more PDFs into the upload area.
2. The client shows an `UploadItem` with progress and client-side errors (wrong type, oversize). If the same SHA-256 was already uploaded by her, the server returns the existing document and the UI says so.
3. She leaves document type on **Auto** or chooses Bank statement or Invoice.
4. The document appears in the queue as `queued`, then `processing`. Live node progress arrives over SSE.
5. On completion the status becomes `needs_review`, `approved` (if policy allows auto-approval and everything is clean), or `failed` with a readable error and a retry action.

### 4.2 Journey B: Review and correct (Reviewer)

1. Rina opens a `needs_review` document. The workspace loads the PDF viewer, the JSON editor, and the review list.
2. The review list shows fields flagged as low confidence, unlinked, ambiguous, fuzzy (if enabled), failed a validation check, or on the always-review list.
3. She selects a review item. The editor scrolls to the node and the PDF scrolls to the page and pulses the highlight.
4. She confirms the value, edits it, or rejects it. Edits record an append-only `Correction`. Edited values are re-aligned locally (search near the previous box first, then page, then document).
5. If the aligner cannot find a source, she drag-selects words in the PDF and assigns them to the field. This creates a `manual` link that re-alignment never overwrites.
6. She saves. If another save has landed since she opened the document, the server returns `version_conflict` and she is shown the difference rather than losing work.
7. When the review list is empty and no error-severity checks fail, she approves the document.

### 4.3 Journey C: Navigate PDF and JSON together (Reviewer)

- **JSON to PDF:** Hovering or focusing a node highlights its rectangles. Selecting an object such as a transaction highlights its full row band, with its fields in a stronger tint. Gutter badges show link status: green exact, amber fuzzy or ambiguous, red unlinked, grey derived.
- **PDF to JSON:** Clicking a word selects and reveals the matching node. If several nodes match, repeated clicks cycle through them. Clicking an unlinked area does nothing destructive and offers an "assign to field" action.

### 4.4 Journey D: Export (Reviewer)

1. After approval, Rina chooses JSON, CSV or XLSX export. The export is stored as an artifact and the document becomes `exported`.
2. If a webhook is configured, the approved result is also posted to it (see FR-EXP-4).

### 4.5 Journey E: Configure the system (Operator)

1. Omar sets the Fernet master key in the environment and starts the stack.
2. In Settings he adds a provider credential. The key is write-only: afterward the UI shows only provider, label, last four characters and status.
3. He selects the default LLM (provider, model, temperature) from the model catalog. For a local model he supplies an OpenAI-compatible base URL.
4. He sets the HITL policy: global confidence threshold, per-field overrides, always-review fields, which link statuses trigger review, and whether clean documents are auto-approved. The review queue in the client updates immediately.
5. He opens the Pipeline page to see the graph for each document type and live node status and metrics (latency, tokens, cost).

### 4.6 Journey F: Re-run a document (Reviewer or Operator)

1. A user triggers a re-run, optionally changing document type or model.
2. A new run is created with a snapshot of the settings in effect, linked to its parent run. A new result version is created in the lineage.
3. Earlier results and all human corrections remain available and are never silently overwritten.

### 4.7 Journey G: Add a document type (Integrator)

1. Dev copies `doctypes/_template`.
2. Dev fills in the schema (Pydantic), prompt, layout adapter, validators and descriptor.
3. Dev adds the type to the registry. The frontend picks it up from the served descriptor with no frontend code change.
4. Dev adds labeled fixtures and runs the evaluation harness to see per-field coverage and precision.

---

## 5. Functional Requirements

Priority key: **P0** required for v1.0, **P1** should ship in v1.0 if schedule allows, **P2** post-v1.0 candidate.

### 5.1 Document intake and queue

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-DOC-1 | Upload one or more PDFs via drag-and-drop or file picker, with progress and client-side validation of type and size. | P0 |
| FR-DOC-2 | Compute SHA-256 on upload and deduplicate per user, returning the existing document with a `deduplicated` flag. | P0 |
| FR-DOC-3 | Store each file through a `Storage` interface; the v1.0 implementation is a local volume. | P0 |
| FR-DOC-4 | Queue view lists documents with filename, size, page count, detected type, status, review summary and timestamps; supports filter, sort and bulk selection. | P0 |
| FR-DOC-5 | Document status follows the defined state machine (`uploaded`, `queued`, `processing`, `needs_review`, `in_review`, `approved`, `exported`, `failed`, `cancelled`); illegal transitions are rejected. | P0 |
| FR-DOC-6 | Users can cancel a queued or processing document and retry a failed or cancelled one. | P0 |
| FR-DOC-7 | Failed documents show a structured error with machine-readable code, message and retryability. | P0 |
| FR-DOC-8 | Scanned or image-only PDFs are detected and rejected with a clear message (see out of scope). | P1 |

### 5.2 Processing pipeline

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-PIPE-1 | Pipeline runs: ingest, geometry, classify, extract, align, validate, HITL gate, export, as a defined graph per document type. | P0 |
| FR-PIPE-2 | Orchestration uses LangGraph behind a thin `PipelineRunner` interface, with interrupt and resume at the HITL gate mapped to `waiting_human`. | P0 |
| FR-PIPE-3 | Jobs are dispatched from a PostgreSQL-backed queue using `SELECT … FOR UPDATE SKIP LOCKED`; no Redis or Celery. | P0 |
| FR-PIPE-4 | Each run stores a `RunConfigSnapshot` (document type, schema version, pipeline id, LLM selection, HITL policy, prompt version, geometry parameters). Later settings changes never alter past runs. | P0 |
| FR-PIPE-5 | Each node records status, attempt, timestamps, metrics (latency, tokens in and out, cost) and error. | P0 |
| FR-PIPE-6 | Pipeline events (`run_status`, `node_update`, `document_status`) are streamed to the client over SSE. | P0 |
| FR-PIPE-7 | Failed nodes can be retried; a transient LLM failure does not discard completed upstream nodes. | P1 |
| FR-PIPE-8 | A `classify` node uses keyword heuristics first, falls back to the LLM, and routes low-confidence classifications to `waiting_human`. The detected type is written back to the document record. | P0 |

### 5.3 Geometry and layout index

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-GEO-1 | Build a persistent index per document containing words (stable ids, boxes, reading order, region, role), lines, segments (split at wide gaps), table rows with per-line cell rectangles, and key-value pairs. | P0 |
| FR-GEO-2 | Recover numeric column roles (withdrawn, deposited, balance) by clustering right edges of money tokens, then verify them with running-balance arithmetic; when only two numeric columns exist, try both role assignments and keep the one with fewer chain failures. | P0 |
| FR-GEO-3 | Expose the index as the generalized `LayoutIndex` (`tables[]`, `key_values[]`) through an adapter from the prototype output. | P0 |
| FR-GEO-4 | Serve the index per page and gzipped so the client loads it lazily. | P0 |
| FR-GEO-5 | Provide query operations used by the sync layer: hit test, row at y, words in rect, and spans for word ids. | P0 |
| FR-GEO-6 | Record page rotation and crop box and apply the transform to the viewer coordinate space; verify against a rotated fixture. | P0 |
| FR-GEO-7 | Layout adapters are document-type specific; the bank-statement adapter ships with the Scotiabank layout, and the invoice adapter ships with a line-items table plus header key-values. | P0 |
| FR-GEO-8 | Support a second bank layout through the adapter contract (header words, date rule and closing-row rule are adapter parameters, not hard-coded). | P1 |

### 5.4 Extraction

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-EXT-1 | Extraction produces JSON that validates against the document type's Pydantic model; the generic `ExtractionResult[T]` envelope is shared by all types. | P0 |
| FR-EXT-2 | LLM providers are pluggable adapters: OpenAI, Anthropic, Google, and an OpenAI-compatible endpoint (Ollama, vLLM, LM Studio). | P0 |
| FR-EXT-3 | Each model declares capabilities in the model catalog (structured output, native PDF input, local, context window, cost per million tokens). | P0 |
| FR-EXT-4 | The prompt includes text with line markers (for example `[p2:L14] …`) and requests evidence line ids per field in a sidecar structure, which is stripped before storing the extraction. Evidence is a hint, never ground truth. | P1 |
| FR-EXT-5 | Output that fails schema validation triggers a bounded retry; persistent failure marks the node failed with the validation error. | P0 |
| FR-EXT-6 | Token counts, latency and cost are recorded per call. | P0 |

### 5.5 Alignment and provenance

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-ALN-1 | For every JSON leaf, generate candidate surface forms: amounts (separators, parentheses, trailing minus, currency symbols, CR/DR), dates (all statement formats, year inferred from period), strings (fuzzy token-sequence match tolerant of wraps, hyphenation and split tokens). | P0 |
| FR-ALN-2 | Align arrays first: map each array item (for example a transaction) to a table row using sequence alignment on key fields, then align fields inside the row using row membership and column role. | P0 |
| FR-ALN-3 | Align scalars by label proximity, page and uniqueness. | P0 |
| FR-ALN-4 | Assign each link a status (`exact`, `fuzzy`, `ambiguous`, `derived`, `unlinked`, `manual`) and confidence. Ambiguous links carry at least two candidates; unlinked links carry no spans. | P0 |
| FR-ALN-5 | Store provenance as a pointer-keyed map outside the extraction JSON, with stable `node_id`s so links survive insert, delete and reorder. | P0 |
| FR-ALN-6 | Manual links have highest priority and are never overwritten by re-alignment. | P0 |
| FR-ALN-7 | Use LLM evidence line ids as a prior score boost when present. | P1 |
| FR-ALN-8 | Locale-aware amounts (for example `1.234,50`) and RTL text. | P2 |

### 5.6 Validation

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-VAL-1 | Each document type declares a catalog of validation checks; results are stored as a `ValidationReport` with severity, status, message, affected pointers, expected and actual values. | P0 |
| FR-VAL-2 | Bank statements: running-balance chain across pages, summary totals versus row sums, opening and closing balance consistency. | P0 |
| FR-VAL-3 | Invoices: line-item amounts versus subtotal, subtotal plus tax versus total, quantity times unit price versus amount. | P0 |
| FR-VAL-4 | Failed checks surface on the affected fields and feed the review queue. | P0 |

### 5.7 Review workspace (frontend)

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-UI-1 | Split view: PDF viewer (pdfjs-dist with custom overlay layer) and JSON editor (Monaco with jsonc-parser for pointer-to-text-range mapping). | P0 |
| FR-UI-2 | A single `SelectionState` store drives both panes to prevent feedback loops; selection origin is tracked. | P0 |
| FR-UI-3 | Highlights track zoom and rotation using the viewport transform. | P0 |
| FR-UI-4 | Link-status badges in the editor gutter and a confidence display that can be toggled in preferences. | P0 |
| FR-UI-5 | Review list computed client-side from field metadata, links, validation and HITL policy, mirroring the server logic so threshold changes apply instantly. | P0 |
| FR-UI-6 | Editing validates against the type's JSON Schema; schema errors are shown inline. | P0 |
| FR-UI-7 | Undo and redo of edits; optional draft autosave; dirty-field tracking; optimistic-concurrency save with conflict handling. | P0 |
| FR-UI-8 | Drag-select words in the PDF to create a manual link to a chosen field. | P0 |
| FR-UI-9 | Reverse index (word id to node ids) and hit testing on the client for fast PDF-to-JSON selection. | P0 |
| FR-UI-10 | Resizable panel layout and viewer state (page, zoom, rotation) persisted as local preferences. | P1 |
| FR-UI-11 | Descriptor-driven rendering: labels, entity arrays and validation hints come from the served `DocumentTypeDescriptor`; no document-type constants in UI code. | P0 |

### 5.8 Results, corrections and versioning

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-RES-1 | Results are versioned with an integer `version` used for optimistic concurrency, and a `parent_version`. | P0 |
| FR-RES-2 | Corrections are append-only records of operation, pointer, node id, old and new values, user, time and optional reason. | P0 |
| FR-RES-3 | Per-field metadata stores confidence, source (`llm`, `derived`, `manual`) and review state (`pending`, `confirmed`, `edited`, `rejected`). | P0 |
| FR-RES-4 | Node ids agree across `node_ids`, `field_meta` and provenance; the server rejects inconsistent results. | P0 |
| FR-RES-5 | Approval records status, approver and time. | P0 |
| FR-RES-6 | Re-runs create a new result in the lineage and never overwrite human corrections silently. | P0 |

### 5.9 Settings, credentials and HITL policy

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-SET-1 | Per-user settings: default document type, LLM selection, HITL policy, UI preferences. | P0 |
| FR-SET-2 | Provider keys are stored server-side with Fernet encryption (master key from an environment variable). Keys are write-only; the API returns only a masked view (last four characters, status). Keys never go in browser storage. | P0 |
| FR-SET-3 | HITL policy: global confidence threshold, per-field thresholds by pointer pattern, always-review patterns, and toggles for unlinked, ambiguous, fuzzy and failed-check review, plus auto-approve-when-clean. | P0 |
| FR-SET-4 | Validate provider credentials on creation and mark them `invalid` or `revoked` when calls fail with authentication errors. | P1 |

### 5.10 Export and integration

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-EXP-1 | Export approved results as JSON. | P0 |
| FR-EXP-2 | Export as CSV (for example one row per transaction or line item). | P0 |
| FR-EXP-3 | Export as XLSX. | P1 |
| FR-EXP-4 | Optional webhook that posts the approved result on approval or export. | P1 |
| FR-EXP-5 | Exports are stored as artifacts and reference the result version they were made from. | P0 |

### 5.11 Document-type plugin system

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-PLG-1 | Each document type is a self-contained module: `schema.py`, `prompt.md`, `layout_adapter.py`, `validators.py`, `descriptor.py`. | P0 |
| FR-PLG-2 | A registry discovers modules and serves the list of descriptors; the core never imports a specific type. | P0 |
| FR-PLG-3 | A `_template` module and a written walkthrough document how to add a type. | P0 |
| FR-PLG-4 | Two types ship in v1.0: bank statement and invoice. The invoice type serves as proof that the plugin system works. | P0 |

### 5.12 Evaluation and observability

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-EVL-1 | An evaluation harness computes alignment coverage and precision per field type on a labeled synthetic set, runnable from the command line and in CI. | P0 |
| FR-EVL-2 | Evaluation results are published in the README. | P0 |
| FR-EVL-3 | OpenTelemetry tracing for LLM calls and pipeline nodes. | P1 |
| FR-EVL-4 | A synthetic fixture generator produces statements and invoices with known ground truth. | P0 |

### 5.13 Catalog and API conventions

| ID | Requirement | Priority |
| --- | --- | --- |
| FR-API-1 | The REST API is defined by Pydantic models; OpenAPI is generated from them and TypeScript types are generated with `openapi-typescript`. Hand-written duplicates of wire types are not allowed. | P0 |
| FR-API-2 | All wire models reject unknown fields so schema drift fails loudly. | P0 |
| FR-API-3 | Errors use a common envelope (code, message, details, retryable, trace id); list endpoints use a paged envelope. | P0 |
| FR-API-4 | Static catalog (document types, models, pipeline definitions) is served read-only. | P0 |

---

## 6. Non-Functional Requirements

### 6.1 Security and privacy

| ID | Requirement | Metric or acceptance criterion |
| --- | --- | --- |
| NFR-SEC-1 | Provider keys encrypted at rest with Fernet; master key supplied only through environment. | No plaintext key in the database, logs, API responses or browser storage; verified by automated test and log scan. |
| NFR-SEC-2 | Documents and extracted data never leave the deployment except through the configured LLM provider. | With a local OpenAI-compatible endpoint configured, no outbound network calls carry document content (verified by a network-isolated integration test). |
| NFR-SEC-3 | Every record carries `user_id`; every query is scoped to the authenticated user. | Cross-user access tests return not found or forbidden for 100% of tested endpoints. |
| NFR-SEC-4 | Authentication on all non-public endpoints. v1.0 uses a simple built-in auth; SSO is a private-tier extra. | No unauthenticated access to document, result or settings endpoints. |
| NFR-SEC-5 | Uploads are validated (type, size cap, PDF structure) and handled without executing embedded content. | Malformed and oversize files are rejected with a structured error; default size cap is configurable (initial value 25 MB). |
| NFR-SEC-6 | Sensitive content is excluded from logs and traces by default. | Default log and trace output contains no document text or amounts; verified by test. |
| NFR-SEC-7 | Dependency licenses are compatible with closed client customizations. | No AGPL dependencies (PyMuPDF excluded); license check runs in CI. |
| NFR-SEC-8 | The public repo contains no real personal data. | Real statements are git-ignored; a pre-commit and CI scan blocks files that match the author's name, address or account number; fixtures are synthetic or from public datasets only. |

### 6.2 Availability and reliability

| ID | Requirement | Metric |
| --- | --- | --- |
| NFR-REL-1 | Single-node deployment of three runtime containers (api, worker, postgres) plus the web container. | `docker compose up` brings the stack to healthy with no other services. |
| NFR-REL-2 | Availability target for a customer-operated single-node deployment. | 99.5% monthly for the API (excluding provider outages); the product provides health endpoints and restart policies but does not promise multi-node high availability. |
| NFR-REL-3 | No lost work on worker crash. | A job claimed by a crashed worker returns to the queue within 60 s; runs resume from the last checkpoint. |
| NFR-REL-4 | Saves are atomic and conflict-safe. | Concurrent saves from stale versions are rejected with `version_conflict` in 100% of test cases; no silent overwrite. |
| NFR-REL-5 | Backup and restore. | Documented procedure; restore of a database and storage volume brings back documents, results and corrections without loss. |
| NFR-REL-6 | Graceful provider failure. | Provider timeouts and rate limits trigger bounded retry with backoff; documents end in `failed` with a retryable error rather than hanging. |

### 6.3 Performance

Targets assume a single node with 4 vCPUs and 8 GB RAM and a hosted LLM; local-LLM latency depends on customer hardware.

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-PERF-1 | Geometry index build for a native 10-page statement. | ≤ 5 s p95 |
| NFR-PERF-2 | Alignment for a statement with 200 transactions. | ≤ 5 s p95 |
| NFR-PERF-3 | End-to-end upload to `needs_review` for a 10-page statement. | ≤ 60 s p95 |
| NFR-PERF-4 | Review workspace: open a processed document and show the first page with highlights. | ≤ 2 s p95 on broadband |
| NFR-PERF-5 | Selection sync latency (click in one pane to highlight in the other). | ≤ 100 ms p95 for documents up to 20 pages |
| NFR-PERF-6 | Re-alignment after a single field edit. | ≤ 300 ms p95 (debounced) |
| NFR-PERF-7 | Hit testing. | Linear scan acceptable up to statement scale (about 20 pages); an R-tree replaces it if profiling shows the budget at risk. |
| NFR-PERF-8 | Throughput. | At least 30 ten-page documents per hour per worker, bounded by LLM latency. |

### 6.4 Accuracy and data quality

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-ACC-1 | Alignment coverage and precision on the labeled set. | See section 2.2; regressions of more than 1 percentage point fail CI. |
| NFR-ACC-2 | Money values use `Decimal`, never floating point. | Enforced by type checks and tests. |
| NFR-ACC-3 | Coordinates are stored in one canonical space (PDF points, origin top-left, unrotated). | Conversion to viewer space occurs only at render time. |
| NFR-ACC-4 | Hallucination signal. | Values with no source in the document are marked `unlinked` and are always eligible for review under the default policy. |

### 6.5 Maintainability and quality

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-MNT-1 | Test suites: pytest (backend), Vitest (frontend), Playwright (end to end). | CI green on every pull request; backend line coverage ≥ 80% on core and doctypes. |
| NFR-MNT-2 | Static analysis: ruff, pyright, TypeScript strict mode. | Zero errors on main. |
| NFR-MNT-3 | Architecture decision records for major choices. | One short ADR per decision in section 3 of the architecture document. |
| NFR-MNT-4 | Contract tests. | Generated TypeScript types match the committed OpenAPI spec; CI fails on drift. |
| NFR-MNT-5 | Replaceability behind interfaces. | `PipelineRunner`, `Storage` and LLM provider adapters each have at least one alternate or fake implementation used in tests. |

### 6.6 Usability and accessibility

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-UX-1 | Status is never conveyed by color alone. | Badges include icon or text; verified by accessibility check. |
| NFR-UX-2 | Keyboard navigation for review list, editor and viewer controls. | All review actions reachable without a mouse. |
| NFR-UX-3 | Supported browsers. | Current and previous major versions of Chrome, Edge, Firefox and Safari on desktop. |
| NFR-UX-4 | Light and dark themes with adjustable highlight opacity. | Contrast meets WCAG 2.1 AA for text and badges. |

### 6.7 Deployability and portability

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-DEP-1 | One-command local startup with synthetic demo documents preloaded. | Clone to demo in ≤ 10 minutes. |
| NFR-DEP-2 | Configuration through environment variables with documented defaults. | Missing required variables fail fast at startup with a clear message. |
| NFR-DEP-3 | Database migrations are versioned and repeatable. | Upgrade from the previous tagged release succeeds in CI. |
| NFR-DEP-4 | PostgreSQL is the only supported database. | JSONB used for extraction, field metadata, validation and provenance. |

### 6.8 Observability

| ID | Requirement | Target |
| --- | --- | --- |
| NFR-OBS-1 | Structured logs with trace ids that match `ApiError.trace_id`. | Every error response carries a trace id present in logs. |
| NFR-OBS-2 | Per-node metrics. | Latency, tokens and cost recorded for 100% of LLM calls. |
| NFR-OBS-3 | Health and readiness endpoints. | Report database, queue and storage status. |

---

## 7. Scope

### 7.1 In scope for the initial release (v1.0)

- Native (digital) PDFs only, for two document types: **bank statements** (Scotiabank-style layout first, with a second layout as a stretch) and **invoices**.
- Full pipeline: upload, queue, ingest, geometry, classify, extract, align, validate, HITL gate, export.
- Geometry index generalized to tables and key-values, with rotation and crop-box handling.
- Aligner with link statuses, manual links and a pointer-keyed provenance map.
- Review workspace with synchronized PDF and JSON panes, review list, corrections, versioning and approval.
- Queue, settings and pipeline-graph pages.
- LLM adapters: OpenAI, Anthropic, Google, and OpenAI-compatible endpoints.
- Server-side encrypted credentials; single reviewer per document, multi-user ready (every record has `user_id`).
- JSON and CSV export (XLSX and webhook as P1).
- Document-type plugin system with template and walkthrough.
- Evaluation harness, synthetic fixtures, CI, README with demo GIF, ADRs.
- Docker Compose deployment (api, worker, postgres, web) with local-volume storage.
- Upwork packaging in three tiers (Basic, Standard, Premium) based on the plugin system. Prices are set after cost-to-deliver estimates, and Upwork's current catalog rules are checked before listing.

### 7.2 Out of scope for the initial release

| Area | Excluded item | Reason or note |
| --- | --- | --- |
| Inputs | Scanned or image-only PDFs, photos, OCR pipelines | Native PDFs have exact geometry; scans need OCR or a layout service and a different alignment approach. Detect and reject. |
| Inputs | Non-PDF formats (images, Word, Excel, email) | Narrow the first release. |
| Document types | Purchase orders, receipts, tax forms, loan applications, and other types beyond bank statements and invoices | Added later through the plugin system or as paid customizations. |
| Layouts | Multiple bank layouts beyond the first (and one stretch layout) | Bank-specific adapters belong to the private premium tier and paid engagements. |
| Collaboration | Live co-editing, locks, presence, comments, assignment workflows | No buyer has asked for it; saves use optimistic versioning instead. |
| Models | Fine-tuning or training layout models | Unnecessary for native PDFs. |
| Models | LLM-generated bounding boxes | Unreliable; the aligner replaces them. |
| Cloud services | Textract, Azure Document Intelligence and similar as extraction sources | Output does not match the schema; matters mainly for scans. |
| Infrastructure | Redis, Celery, Kubernetes manifests, multi-node high availability, autoscaling | Deployment stays at three containers plus web. |
| Infrastructure | S3 or MinIO storage | The `Storage` interface allows a later drop-in. |
| Identity | SSO, SAML, SCIM, role-based access control, organization administration | Private premium tier. |
| Integrations | Direct accounting-tool connectors, SFTP delivery | Premium engagements; webhook is the generic hook. |
| Localization | Localized UI languages, locale-specific amount formats (for example `1.234,50`), RTL text | Tracked as P2; the robustness checklist lists them as known risks. |
| Compliance | Formal certifications (SOC 2, ISO 27001) and regulated-industry attestations | The product is a self-hosted tool; compliance is the operator's responsibility. |
| Commerce | Selling the code itself, billing, subscriptions, multi-tenant SaaS hosting | Revenue comes from services built on the open-core code. |
| Mobile | Native mobile apps and touch-optimized review | Desktop browsers only. |

### 7.3 Scope-control rules

1. A new feature enters v1.0 only if it appears in section 7.1 or replaces an item of equal or greater effort.
2. Anything that requires a change in the core to support a single document type is rejected; it belongs in a plugin.
3. Anything that stores provenance or UI state inside the extraction JSON is rejected; the schema stays clean.
4. Any new dependency must pass the license check (NFR-SEC-7).

---

## 8. Technical Constraints and Principles

These principles are decisions already made and form the baseline for the codebase.

- **Pydantic is the single source of truth.** API, JSONB columns and generated TypeScript types derive from the contract models.
- **Generic envelope, polymorphic payload.** `ExtractionResult[T]` is shared; only `extraction` varies by document type (discriminated union on `document_type`).
- **Three kinds of state stay separate:** server-owned durable (queue, runs, artifacts, results), server-owned derived and cacheable (layout index, provenance), and client-only (selection, viewer, draft).
- **Descriptor-driven UI.** Editor, review and highlight logic read the `DocumentTypeDescriptor`.
- **Snapshots, not references,** for run configuration.
- **Stable identity.** JSON Pointers change when arrays change, so every addressable node also has a `node_id`.
- **Stack:** FastAPI, Pydantic v2, PostgreSQL only; LangGraph behind `PipelineRunner`; pdfplumber and RapidFuzz; React, TypeScript, Vite, Tailwind, shadcn/ui; Zustand for client state, TanStack Query for server state; pdfjs-dist, Monaco and jsonc-parser; React Flow for the pipeline graph; SSE for events.
- **Repository layout:** `apps/api`, `apps/web`, `packages/contracts`, `eval`, `fixtures`, `docs`, `docker-compose.yml`, CI workflows.

### 8.1 Data model summary

- **Relational entities:** users, user settings, provider credentials, documents, runs, run nodes, artifacts (layout index per run, uploaded file, exports), results (versioned, JSONB for document info, extraction, validation, field metadata, node ids, provenance) and corrections (append-only).
- **Static catalog:** document type descriptors, model catalog entries, pipeline definitions.
- **Client-only:** upload items, queue view, editor draft, selection, viewer state, manual link draft, panel layout, and derived review items.
- **Cross-cutting:** pipeline events, API errors, paged envelope.

### 8.2 Known limitations of the current prototype that the build must close

| Limitation | Required action |
| --- | --- |
| Rotation and crop box are recorded but not applied. | Implement and verify the transform to PDF.js viewport space (FR-GEO-6). |
| Table detection is tuned to one Scotiabank layout (header words, month-name dates, closing balance row). | Move these into adapter parameters (FR-GEO-7, FR-GEO-8). |
| Pages without a table header are skipped. | Handle continuation pages when a bank does not repeat the header. |
| Hit testing is a linear scan. | Acceptable at v1.0 scale; revisit under NFR-PERF-7. |
| Prototype tests reference a single real statement. | Replace with synthetic or public-dataset fixtures (NFR-SEC-8). |

---

## 9. Release Plan and Milestones

The build order follows the architecture document. The sync view is built before the queue and settings pages because it is the demo piece.

| Milestone | Content | Exit criteria |
| --- | --- | --- |
| M1: Contracts and scaffolding | Pydantic models, OpenAPI, generated TS types, compose file, CI | CI green; generated types in sync; empty stack boots |
| M2: Geometry and alignment | Generalized layout index, aligner, provenance map | Alignment coverage and precision measured on bank-statement fixtures |
| M3: Backend pipeline | Upload, queue, ingest, geometry, extract, align, validate, HITL gate | A fixture goes from upload to `needs_review` end to end |
| M4: Frontend core | PDF and JSON sync view, review list, corrections, manual links | Playwright test covers click-to-highlight both ways and a save with conflict |
| M5: Queue, settings, pipeline graph | Queue page, settings and credentials, React Flow graph with live status | Operator journey (4.5) works end to end |
| M6: Invoice type | Second document type through the plugin system | Added without core changes; invoice metrics reported |
| M7: Eval, docs and hardening | Evaluation harness, README with results and GIF, ADRs, security checks, Upwork packaging | All P0 requirements met; NFR targets measured and recorded |

---

## 10. Risks and Mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Alignment fails on unfamiliar layouts | Low coverage, high review load | Adapter contract, `unlinked` as an explicit status, manual links, per-field metrics in CI |
| LLM output drifts or fails schema validation | Failed documents | Bounded retry, schema-constrained output where supported, per-model capability flags |
| Repeated amounts cause wrong links | Silent mislinks | Row-first alignment, column roles verified by arithmetic, evidence line ids as prior |
| Real personal data committed to the public repo | Privacy breach | Git-ignore, pre-commit and CI scans, synthetic fixtures only |
| Coordinate transform errors under rotation or crop | Misplaced highlights | Canonical space plus a rotated-page test (FR-GEO-6) |
| Scope creep from client requests | Delayed release | Section 7 rules; requests become paid add-ons |
| LangGraph coupling | Hard to replace | `PipelineRunner` interface with a fake implementation in tests |
| AGPL or restrictive dependency introduced | Blocks closed customizations | License check in CI |
| Upwork catalog rules differ from assumptions | Packaging rework | Check current rules before listing; packaging is last milestone |

---

## 11. Assumptions and Open Questions

### Assumptions

- Input PDFs are native (digital), not scanned.
- One reviewer works on a document at a time; conflicts are rare and handled by version checks.
- Customers accept sending documents to their chosen LLM provider, or use a local model.
- Numeric targets are initial values to be recalibrated after the first evaluation run.

### Open questions

1. Which second bank layout (if any) should be the stretch target for FR-GEO-8?
2. What is the default maximum upload size and page count for the public demo?
3. Should auto-approve-when-clean be on by default in the demo, or off to showcase review?
4. Which public datasets supply the non-synthetic fixtures, and what are their licenses?
5. What authentication method ships in v1.0 (local accounts versus a single admin user)?
6. What retention policy applies to stored documents and artifacts (manual delete only, or configurable expiry)?

---

## 12. Glossary

- **Aligner:** deterministic step that links each JSON value to the words it came from.
- **Provenance map:** pointer-keyed mapping from JSON Pointer to link status, confidence and PDF spans.
- **Geometry index:** per-document index of words, lines, segments, table rows and key-values with exact coordinates.
- **HITL gate:** pipeline node that pauses a run (`waiting_human`) when review is required.
- **Node id:** stable identity for a JSON node that survives array insert, delete and reorder.
- **Descriptor:** served definition of a document type that drives the UI.
- **Open core:** public Apache-2.0 codebase with paid services and private extras built on it.
