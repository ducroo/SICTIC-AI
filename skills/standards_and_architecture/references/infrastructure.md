# Infrastructure

## Model calls

Use `generate_markdown` and `generate_json` from
`lib.infrastructure.ai_text_generation`. Use the shared embedding
and reranking services for retrieval.

Resolve models and endpoints through `lib.model_config`.
Do not hardcode providers, endpoints or credentials in skills.

Text generation and embeddings must use the shared LiteLLM-backed
services. Skills must not call provider APIs directly.

Agent workflows run the OpenAI Agents SDK with `agent_model` and
`agent_model_settings` from
`lib.infrastructure.ai_text_generation.agent_model`. Each model call goes
through LiteLLM and the shared scheduler, counts its tokens against a run
limit and is retried by the SDK on rate limits, timeouts and outages. Instead
of `generate_*` correction loops, the agent's tools validate what it records,
and the skill checks that the run is complete before saving. Disable SDK
tracing. Agents read a startup's documents through `DataRoom` in
`lib.datasets.data_room`, optionally limited to one source folder, with the
tools and the run with one follow-up (`run_agent`) from
`lib.infrastructure.ai_text_generation.agent_tools`. Checklist audits by an
agent use the shared state and tools described under
[Checklist audits by an agent](assessments.md#checklist-audits-by-an-agent). The agents in
`dd_checks` and `submission_ready` are such workflows.

Use the generation APIs' schema validation and `Review` mechanism;
reviewers are supported for both Markdown and JSON. Do not recreate
JSON repair or output-correction loops in skills.

Use `validate_json_schema` from
`lib.infrastructure.ai_text_generation.json` for structural validation outside
generation, such as loaded JSON artifacts or outputs assembled in code. Reuse
the relevant response schema; for a larger artifact, compose an envelope schema
with the response schema. Express required fields, types, allowed values and
scoring bounds in the schema instead of handwritten checks.

`generate_json` already validates its output against the supplied schema. Do not
repeat that validation immediately after generation or before saving the same
unchanged result. `validate_json_schema` performs local validation only: it
raises on invalid data without calling a model or retrying. Keep domain checks
that JSON Schema cannot express, such as reconciliation, cross-record totals
and evidence support, in domain code or a `Review` reviewer.

The JSON pipeline has three responsibilities: `repair_json_payload` parses and
repairs unambiguous JSON syntax; `validate_json_schema` checks the contract
without modifying data; an optional `Review` reviewer checks business rules.
Reviewers receive schema-valid data, and generation validates their returned
payload again. The provider response format omits unsupported `if`/`then`/`else`
keywords, `allOf` composition and regular-expression `pattern` keywords, which providers
reject or stall on; the prompt and local validator retain the full schema,
including those checks. Put nonblank-text constraints and structural field
dependencies in schemas. Perform business review once within generation; afterwards only
convert or render the accepted result. Keep adapter `None` handling for absent
evidence. Standalone text parsers use the same repair, validation and business
review sequence explicitly.

Use `cacheable_prompt_prefix` for reusable shared context where
supported. Prompt caching does not replace insight freshness checks.

## Provider access and document conversion

Use `ApifyAdapter`, `DealumAdapter` and `WebSearchAdapter` for their
provider operations. Business decisions belong in domain libraries
or skills, not generic adapters. The Dealum integration only reads;
a test guards that it sends no other requests than GET and HEAD.
Requested insight emails follow the opt-in rule in AGENTS.md and are sent
through send_gmail. application_feedback separately emails one startup
draft to APPLICATION_FEEDBACK_RECIPIENTS after verifying review freshness.
`send_html_email` in `lib.infrastructure.gmail` wraps
`gws gmail +send` for both insight and product emails. Its failures are
not retried, because a failed send may still have been delivered. A missing
`gws` program (configuration) and a failed `gws` login (authentication)
happen before contacting Gmail, so callers may send again on a later run.

Apify API/HTTP failures use `InfrastructureError` with provider `apify` and the
operation name; web search preserves that structured error. Capacity, credit,
authentication, rate limits and transport failures remain distinguishable from
invalid responses. Callers decide whether an unavailable acquisition step allows
an incomplete output; adapters do not silently substitute empty results.

Use dataset-scoped `QdrantAdapter` operations and preserve dataset
filtering within shared collections. Deleting a dataset is different
from `QdrantAdmin.delete_collection`, which deletes the whole
collection. Adapter initialization can reconcile legacy layouts;
do not assume it is read-only.

Use `document_conversion.convert_document` for individual conversion.
It returns `DocumentConversion(markdown, warnings)`. Preserve warnings,
normalization and shared format handling. Dataset ingestion owns
source selection, persistence and indexing.
Normalization removes pictures embedded in the text as `data:image/` addresses.
Ingestion converts a stored text again if it still needs normalization.

Spreadsheet conversion prefers cached calculated values. For XLSX/XLSM formula
cells without a cached result, retain the formula in the Markdown cell and mark
the calculated result as unavailable; this is not a blank submitted cell.
Exclude unavailable-formula cells from header-label inference while retaining
them in the rendered table. What-If Data Table formulas retain deterministic
range, input-reference and flag metadata rather than Python object descriptions.
Conversion does not evaluate formulas. The spreadsheet conversion marker lets
normal ingestion replace older extracts that omitted uncached formulas.

PDF conversion uses a page-selective OCR stage before Docling layout analysis.
A PDFium geometry heuristic detects multiple uncovered text-like vector rows;
only flagged pages receive full-page OCR. Ordinary pages keep the standard OCR
path. Native PDF inspection shares Docling's PDFium lock; OCR model options are
not mutated across concurrent documents. Empty, severely reduced or failed
selective OCR logs a warning and restores the original cells before normal OCR.
Successful selective OCR keeps native text and adds uncovered OCR cells through
Docling's standard overlap filter, preserving precise native numbers and URLs.
Detection is heuristic: isolated outlined labels can be missed and complex
diagrams can cause extra OCR. Existing parsed PDFs remain cached; targeted
reconversion removes only the selected derived Markdown and then uses normal
dataset synchronization, preserving raw sources and other parsing checkpoints.

## Scheduling and retries

Shared services own their scheduler integration. Skills must not add
duplicate scheduler leases around already scheduled services.

Register new capacity-controlled operations with `register_operation`
and a `JobProfile`, then execute through `scheduler.run`.
Keep scheduling metadata non-sensitive.

Preserve shared concurrency, lease and cloud-budget policies.
Do not modify scheduler state directly; use `snapshot()` for diagnostics.

The default scheduler has one dispatcher thread per process, shared across
caller event loops. Jobs await grant futures instead of polling. The dispatcher
batches registrations, releases and heartbeats under one shared-state lock;
arrivals and completions wake it immediately. While requests wait, it polls
at the configured interval for capacity changes in other processes. With only
running work it wakes for heartbeats; with no work it exits and restarts on demand.
Scheduler-state I/O failures allow three consecutive attempts before failing waiting
callers. Running jobs remain tracked, and the dispatcher continues heartbeat and
cleanup attempts. Retried registrations are idempotent even if an earlier write
was published before reporting an error. Persistent storage outages can still
exceed the shared lease lifetime; retries do not change lease-expiry policy.

Scheduler waiting and provider request timeouts are separate.
Use the shared transient-error retry mechanism and keep provider
retries distinct from output-correction attempts. Do not add
overlapping retry loops or silently retry permanent errors.

## Known implementation discrepancies

Some existing adapters still expose standard or provider exceptions;
callers cannot assume every failure has InfrastructureError metadata.

Docling picture-description requests currently use a direct HTTP model
endpoint, conflicting with the LiteLLM rule. This requires separate
review; it is not authorization to introduce further direct model calls.
