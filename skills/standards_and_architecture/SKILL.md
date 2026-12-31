---
name: standards_and_architecture
description: The definitive source of truth for all coding conventions, environment constraints, and architecture layouts in the SICTIC-AI repository. The AI must review this skill before writing, modifying, or refactoring any Python code to ensure strict adherence.
---

# Standards and Architecture

This skill defines repository technical contracts. Read it before modifying code.

Follow the repository-root [AGENTS.md](../../AGENTS.md) for scope,
approval, implementation review and verification procedures.

See [Architecture and layout reference](references/architecture.md)
for the storage layout, module map and skill-directory example.

## Automatic checks

[tests/architecture](../../tests/architecture/test_code_standards.py) enforces these
rules on every pull request: `lib/` does not import `skills/`, provider libraries
stay in their owning modules, settings use `get_env_var`, logging uses
`get_logger`, private names stay in their module, core code does not exit the
process, and the bulk registry has no dependency cycle. It also stops the number
of handlers that swallow every exception from growing. Known violations are
recorded per file and may only decrease; raising a count or adding an exception
needs maintainer agreement. `ruff.toml` defines the lint rules.

## Environment and common conventions

- Execute Python through the `sictic-env` Conda environment, bootstrapped
  from `environment.yml` by `install.sh`.
- The installer adds the repository root through a `.pth` file, so
  `skills` and `lib` imports work from any CWD without `PYTHONPATH`.
- Python files and skill packages use lowercase snake_case names.
  Dataset names are lowercase.
- Functions instantiate single-use dependencies unless sharing persistent
  state such as a database connection pool. Preserve existing optional client
  and storage injection points for testing and caller-owned resources.

## People: identity, evidence and workflows

### Canonical person object

Use [lib.people.model.Person](../../lib/people/model.py) between discovery,
enrichment, profiling and consumers. Preserve identity, contact, evidence and
profile fields; table-specific values belong in namespaced `adhoc_data`.

`Person` normalizes LinkedIn IDs and emails on construction. Reuse its module's
`normalize_email_addresses` and `extract_email_addresses`. Full-name cleanup
belongs to LinkedIn resolution's `sanitize_name`, not the constructor.

### Identity and matching

Use `Person.identifier`: **LinkedIn ID → first normalized email → slugified
full name**. `Person.display_name` is display text, not artifact identity.
Use `extract_linkedin_id` from `lib.people.linkedin` for URLs or ID inputs.
It preserves Unicode in the actual LinkedIn handle (NFC and lowercase), decoding
URL escapes before normalization. Never use `slugify` as person-ID normalization.
Use `slugify(Person.identifier)` for filenames only. The shared `slugify` decodes
URL escapes, lowercases and normalizes to Unicode NFC. It preserves Unicode
letters, combining marks, numbers, hyphens and underscores; other characters
become hyphens, with repeated/edge hyphens removed. Extensions are appended
separately. Empty stems and Windows device names raise; no length limit is applied.
Use this one shared function for every filename, without caller-specific
normalization variants. Existing ASCII-folded filenames require explicit migration.

Person-profile file association belongs to `lib.people.profiles`: build the
filename-owner index from canonical roster people and check stored LinkedIn
metadata before reading or replacing a profile. Empty filename slugs and distinct
identities with the same slug are errors, not permission to merge people.
Legacy Markdown without metadata can still be associated with an unambiguous
roster filename owner. Do not derive a LinkedIn handle by reversing a slug.

Reconcile through `Person.match_score`, `matches`, `find_matches`, `find_best_match`
and `merge`. Candidate selection returns only exact LinkedIn-ID matches when
present; otherwise it ranks qualifying shared scores, preserving input order on
ties. `find_best_match` returns the first selection. Dropping an ID for a retry
is an explicit caller policy, not an automatic shared fallback.
On merge, prefer the structured name from the person's own LinkedIn profile;
without an available matching profile name, retain the existing longer-name rule.
Confirm the match before merging; `merge` does not validate compatibility.
LinkedIn-cache resolution uses the stricter `find_cached_person` policy and
preserves explicit ID boundaries. Do not substitute general matching for it.
Preserve existing thresholds and workflow-specific rules for supplied contacts.

For merger comparisons, `Person.merge_all` exposes the existing incremental
consolidation (also used by extraction's `merge_person`). `Person.merge_all_alternative` is an
experimental alternative, not used by production workflows: stable groups of
LinkedIn IDs, names with emails, email-only records, then others; exact ID lookup;
email-only records merge directly into the first target with an exact email match,
including when multiple targets match. Other records use email-restricted fuzzy selection;
strictly greater than 85 using token-sort similarity. It compares full names with
full names and derived LinkedIn/email names in both directions, never two derived
names. Different explicit IDs remain separate, and ties retain target order.
Experimental matching normalizes Unicode with NFKC, case folding and punctuation/
spacing cleanup, preserving non-Latin letters. This does not change canonical
identifiers or filename normalization.
Both routines mutate retained objects; compare independent deep copies of one
candidate list. `PersonExtractor.extract_candidates` supplies unmerged local
candidates for this purpose; normal `extract` retains its sparse-email behavior.
Run `SICTIC_PERSON_MERGE_BENCHMARK=1` with
`python -m pytest -s tests/people/test_person_merge_comparison.py` for a synthetic
comparison. Set `SICTIC_PERSON_MERGE_DATASET` for a local parsed dataset and
`SICTIC_PERSON_MERGE_REPORT` for a JSON report with timing, counts and identity/evidence
signatures. Local datasets also require `SICTIC_DISCOVERY_BENCHMARK_STORAGE` and
`SICTIC_DISCOVERY_BENCHMARK_RUNTIME` pointing to their storage roots (pytest's
default storage is isolated). This compares merger policies, not end-to-end
discovery runtime.

### Authoritative roster and table parsing

The [persons_in_dataset skill](../persons_in_dataset/SKILL.md) owns discovery
and initial roster creation. [lib.people.discovery](../../lib/people/discovery.py)
owns reading and rendering. Its synchronous readers never discover or enrich:

- `manual_persons_in_dataset`: absent file returns `None`.
- `persons_in_dataset`: absent file raises, directing callers to the skill.
- Both return `[]` for an intentionally empty valid table and reject invalid input.

The manual roster is authoritative. Preserve edits. Without one, the general
reader selects an existing model-generated Markdown roster through InsightFile;
generated discovery JSON is not an alternative input. Empty discovery must not
create a permanent empty roster. Consumers read without implicit discovery or
freshness enforcement; bulk refresh may run the declared discovery dependency.
The discovery sources and `sictic-members` cache-only path belong in the skill.

Use the roster reader for roster inputs. For other person tables, use
[markdown_table_to_person_objects](../../lib/people/markdown.py) and preserve
additional columns under their tag.

### Person evidence gathering

Use [build_person_dossier](../../lib/people/dossier.py) for separate dossier and
incidental-mention lists. Its `get_filtered_chunks`, `person_in_filename` and
`is_personal_document` own retrieval filtering and document selection.
Dossier retrieval scans current parsed sources using shared enumeration/chunking,
matching full-word ordered name combinations unique within the existing roster,
or exact person contact identifiers. It preserves synchronization, and keeps the
query argument for caller compatibility rather than semantic ranking. The optional
Person input supplies enriched contact details without changing identity matching.
An exact filename-stem match with `slugify(Person.identifier)` also selects a
document when that slug has one roster owner. It expands into `Person.dossier`
under the existing full-document size limit, with matching chunks retained when
the parsed full document is missing or too large. The shared retrieval version
participates in standard person_profile cache keys when dataset context is used.
Dossiers deduplicate full documents and remove covered mentions; other mentions
are deduplicated by chunk ID. Profile synthesis validates attribution.
Dossiers exclude LinkedIn documents; profiling supplies that evidence separately.
Preserve source-document and page metadata; do not recreate selection in skills.
Local discovery uses shared source enumeration/chunking and the person extraction
module. Candidate evidence belongs in `Person.mentions`; its merge deduplicates
by chunk identity, preserving different passages from the same document page.

### LinkedIn retrieval and persistence

Use [LinkedInResolver](../../lib/people/linkedin/service.py):

- `get_cached_persons`: cached `Person` objects without external requests.
- `resolve_pending_profiles`: resolve this dataset's registered requests in one
  existing resolver pass before the standard manual/reusable insight lookup.
- `collect_pending_profiles`: collect existing runs without new submissions or
  waiting; return this dataset's unresolved people for the existing resolver.
- `get_profiles`: enriches people; may fetch profiles, write stored files and
  registry state, or raise unresolved-profile errors.
  Successfully retrieved profiles are attached before unresolved-profile errors
  are raised, so callers that handle those errors retain partial enrichment.
- `get_profiles(allow_scrape=False)`: can still register missing profiles;
  it is not read-only.
- `resolve_linkedin_id`: follow verified handle redirects, returning the supplied ID
  when there is no usable mapping.
- `get_all_persons`: display-name strings, not a roster or complete objects.

Use [LinkedInProfileStore](../../lib/people/linkedin/store.py); its `write`
applies shared `clean_linkedin_payload`. Stored LinkedIn JSON and generated
profile Markdown are distinct artifacts. Do not vary stored payloads by skill.
Raw filenames are `<slugify(publicIdentifier)>.json`; payload identity takes
precedence over the caller's requested ID. URL/explicit-ID fallbacks retain a
`publicIdentifier` in stored JSON even though cleaning removes source URLs.
Cache reads take identity from the payload, never from the filename. Unidentified
payloads are reported and skipped; conflicting snapshots or filename owners
require explicit migration/review. Writes reject empty slugs, conflicting owners
and existing noncanonical filenames instead of migrating them implicitly.
LinkedIn-focused search and local employment-evidence condensation belong in
the LinkedIn module. Condensation does not modify stored payloads or generate
person profiles.

Use [LinkedInRegistry](../../lib/people/linkedin/registry.py) mutation methods
and their locked updates, not independent load–modify–save or direct JSON edits.
Use `linkedin_profile_not_found` to distinguish confirmed absence from failed or
pending retrieval. [diagnose_registry and import_profiles](../../lib/people/linkedin/maintenance.py)
own maintenance; copying JSON alone does not reconcile stored profiles and registry.

`LinkedInAcquisitionCoordinator` owns submission, collection and remote cleanup.
New submissions use `harvestapi/linkedin-profile-scraper`, with `urls` and the
explicit profile-details mode without paid email search. Existing runs are
collected by their recorded Apify run IDs, independently of which Actor started them.
Its separate thread/process lock protects the full acquisition operation;
registry write locks stay short and actor waits happen outside the coordinator
lock. Reload state after waiting. Registration without an explicit status
preserves an existing run or failure atomically. Manual imports share this
coordination lock. Continue using the resolver APIs from skills.

When a result includes `originalQuery.url` or legacy `originalQuery.query`, use the
echoed personal LinkedIn URL to identify the request. If both fields appear,
they must identify the same handle. The returned `publicIdentifier` still
owns the cache filename. Complete the original request only after its profile has
been stored in all registered datasets. Without `originalQuery`, retain exact-ID
association; never infer redirects from names, suffixes or result ordering.
Invalid/unrequested provenance and conflicting returned IDs do not resolve a
request. Persist verified redirects in the run journal after the profile writes
and before clearing requests. The local `linkedin_aliases.json` index is rebuilt
from journal evidence when absent. Resolve verified aliases before profile-cache
lookup, submission and generated roster enrichment. Conflicting or cyclic
aliases fall back to the supplied ID. Older profile files remain available to
discovery. Manual roster files retain their authoritative values.

Atomic, fsynced run journals live in `linkedin_runs/` next to the existing
runtime registry. They retain inputs, requested IDs, actor metadata, results,
failure logs and reconciliation outcomes. Preserve this evidence and finish all
profile writes and registry reconciliation before deleting a remote run. If
failure logs cannot be collected, save available good profiles but retain the
remote evidence. Saved results can be replayed after an interrupted local write.
Profile validation and filename collisions fail only the affected request and
retain its result in the journal; other results in the same run can complete.
Disk-write errors still retain the run for replay before any requests are cleared.

Retry limits and delays belong to `config/linkedin/acquisition.json`. Persist
attempt counts, error kinds and due times in registry entries. Automatic retries
require a diagnosed transient error and remaining budget; legacy failures and
unexplained empty/malformed results stay blocked. A timeout while waiting keeps
the run ID. Ambiguous submission transport errors require explicit recovery,
because repeating a POST could start a second paid job. Maintenance `retry`
resets selected failures without starting scraping; collection errors resume
the known run. Preserve the existing status strings, identity and cache layout.

### Standard person profiles

[person_profile](../person_profile/SKILL.md) reads the roster, enriches LinkedIn
and gathers dataset evidence. Its standard prompt includes founder-trait
instructions; only explicitly identified active startup founders get that section.
The headings and their order are fixed, because the ranking and team skills read them.

`person_profile` returns `list[InsightFile]`; `person_profile_as_person_objects`
returns populated `list[Person]` from the same workflow. Explicit-name selection
and its current out-of-roster behavior are documented in that skill.

Pass `Person.identifier` to `InsightFile`: `<identifier>-<model>.md` with shared
filename normalization. Preserve manual profile precedence and the existing
`include_dataset_context` option. Do not add assessment or workflow suffixes.
Registry and direct team calls use the same standard profile settings and caches.

### Skill responsibilities

Use these skill documents for selection rules, prompts, CLI options and limitations:

| Owner | People workflow |
|---|---|
| [persons_in_dataset](../persons_in_dataset/SKILL.md) | Discovery and editable-roster creation. |
| [person_profile](../person_profile/SKILL.md) | Enrichment and standard individual profiles, with investment track records. |
| [linkedin_maintenance](../linkedin_maintenance/SKILL.md) | Missing-profile diagnostics and manual imports. |
| [member_preferences](../member_preferences/SKILL.md) | Roster identities and namespaced preferences. |
| [team_profile](../team_profile/SKILL.md), [team_profile_revised](../team_profile_revised/SKILL.md) | Team assessment using standard profiles. |
| [ranking](../ranking/SKILL.md), [suggested_startups](../suggested_startups/SKILL.md) | Selection from existing identities and profiles. |
| [deep_dive_invitation](../deep_dive_invitation/SKILL.md) | Supplied contacts, preferences and reconciliation. |
| [bulk_refresh](../bulk_refresh/SKILL.md) | Declared discovery/profiling dependencies. |

Do not assume all consumers support every identity fallback. In particular,
the ranking skills only consider members with a LinkedIn ID.

### Compatibility coverage

Use [Person tests](../../tests/models/test_person.py),
[table parsing](../../tests/people/test_markdown_people.py),
[dossiers](../../tests/people/test_dossier.py), and [LinkedIn tests](../../tests/linkedin/)
(identity, resolver, store, registry and maintenance).
[Discovery tests](../../tests/skills/test_persons_in_dataset_skill.py) and
[standard profile tests](../../tests/person_profile/test_person_profile_standard.py)
cover the roster/profile boundary.

## Insights: artifacts and freshness

Use `lib.insights.InsightFile` for managed insight artifacts.
It owns paths, filenames, model suffixes, selection and freshness
metadata. Skills must not recreate that logic or edit manifests.

### Naming, reading and saving

Pass the dataset, skill and canonical identifier to `InsightFile`.
Preserve existing identifiers and directory conventions. Use its
path properties and `content()` rather than reconstructing paths.

Use the supported `extension` argument for structured artifacts
such as JSON; not every insight is Markdown.

Save through `save()`. Manual precedence is applied during selection;
`save()` itself does not prevent overwriting a manual file.
Automated generation must preserve manual overrides.

`InsightFile.refreshed` is an in-memory flag, initially `False`, set to `True`
after a successful `save()` on that instance. This includes identical-content
saves, manual saves and saves without indexed revisions. It records a completed
save, not necessarily an LLM call or a content change. Freshly constructed or
selected objects start at `False`; return the saved object to preserve the flag.
It is not persisted, does not change reuse rules, and is not a delivery receipt.
A failed save does not set it or erase an earlier successful save on that instance.

When a workflow produces partial output, describe that limitation in its Markdown
for the deal lead. Such notices do not change InsightFile or its freshness rules.

### Selection and freshness

- `find(selection="reusable")`: manual override first, then a ranked
  model with matching configuration and indexed source revisions.
- `find(selection="manual")`: the manual version only. Use it instead of
  `"reusable"` when the caller asks for a forced refresh.
- `find(selection="any")`: preferred existing artifact without a
  freshness guarantee.
- `is_reusable()`: freshness of the exact file/model; does not select
  alternatives or apply manual-override precedence.
- `exists()`: file existence only.
- `find_all(selection="any")`: one preferred file per logical insight
  across startup/community datasets. Bulk reusable selection is unsupported.

Provide the relevant `source_datasets` and `config_key`, including
prompts, settings and supplied dependency content that affect the
result. Another insight changing does not automatically invalidate
this one.

Missing indexed source revisions prevent verified reuse. Saving may
still write the artifact without new freshness metadata.

Reusable selection logs cache hits and misses at INFO level. Rejected candidates
include the model, artifact path and all detected mismatch reasons. Dataset revision
changes name the datasets; configuration, prompt and input changes share one reason
without exposing their content. Missing files, freshness metadata and indexed
revisions are distinguished. Revision lookup stops at the first missing revision
and names that dataset. Logging does not change selection or freshness policy.

Use `has_insufficient_context()` to recognize the exact
`INSUFFICIENT_CONTEXT` sentinel; this is separate from freshness.

### Consumers and outputs

Insight-producing skill APIs return a flat `list[InsightFile]`,
including cached results.

Use `select_insights` for read-only selection of preferred stored
artifacts; it does not guarantee freshness.

Use `dataset_from_insight` to reconcile files in a generated dataset.
It can remove obsolete target files, supports `dry_run=True`, and
does not itself perform indexing.

Use shared `strip_model_tag` and `insight_model_slug` helpers when
interpreting existing filenames.

## Checklist audits

Use `lib.batch_audit.batch_audit` for structured checklist assessment. Domain
questions, statuses, evidence restrictions and synthesis rules belong in the
owning skill's configuration.

`parse_checklist` accepts one H1 title, H2 chapters and H3 checks with self-contained
descriptions and optional terminal `**Keywords:**`. Generated numbers are
positional. Titles and original IDs remain in audit JSON; descriptions drive
per-check prompts and retrieval.

Callers supply explicit instructions and an object response schema with named
`properties` (including nested schemas when needed). The schema defines
assessment fields, required values and scoring constraints; the prompt defines
the rubric and missing-evidence policy. `generate_json` owns generation validation
and correction retries; the audit engine does not duplicate those checks.
Successful retrieval with no hits still permits assessment from supplied context; missing evidence
and technical errors remain distinct. Use shared generation and validation.

The API returns one canonical JSON `InsightFile` per checklist. Version 2 stores
the response schema and nests each assessment under `result`, alongside the
engine-owned check number, name and `error`. If a check fails technically, the run
raises and the audit is not saved; no domain status is synthesized. Run several
audits with `finish_audits`, so that the successful ones are saved. Older files can
contain checks with a null result and an error. Old audit formats
are unsupported and require regeneration or replacement. Use
`validate_audit_document(..., require_complete=True)` before final output, and
`json_to_markdown_table` for tables whose columns follow schema properties and
titles. `ranked_checks_to_markdown_table` lists successful checks from several
audits in one such table, sorted by a numeric result field such as an
importance score and limited by a minimum value and a count. The full stored
audit is checked by the same `validate_json_schema` helper used by generation, using the envelope schema in `config/batch_audit/`
and the embedded assessment schema. Reuse and final output require null errors
through that schema; there is no separate error-scanning validator. Generated
results are not revalidated before saving. Structural
validation does not establish expected checklist coverage or citation accuracy. Synthesis belongs to the caller.

Callers may supply an `evidence` prefix and set `retrieve=False` to assess
only that evidence with shared `generate_json`. Default retrieval is unchanged.
Non-default evidence/retrieval settings participate in freshness. Different
applicants use distinct checklist H1 titles; the criteria body can be shared.

Audit reuse is per checklist; technical-error artifacts are ineligible.
The engine does not synchronize on a cache hit. Callers that require current
index state synchronize before lookup and document their additional dependencies.

### Checklist audits by an agent

`lib.batch_audit.agent_review` is the agent form of batch audit: an agent
reads the documents and records each check through tools, instead of one
model call per check. A skill subclasses `ChecklistReview` with its audit
skill name and, if it has one, its final step (for example a proposed
action), and builds its agent from the shared `document_tools` and
`checklist_tools` (`get_checklist`, `record_check`, `recorded_checks`) and its
own final tool; `run_agent` and `run_checklist_review` run it and check that
it finished. `ChecklistReview`:

- validates each result against the skill's audit result schema and rejects
  unknown check numbers;
- records the results of a complete, valid manual audit
  (`batch_audit/<skill>-<checklist>-manual.json`) with the checklist's check
  numbers before the run; the agent cannot change them. Callers add
  `manual_audit_digests` to their cache key, so a new or changed manual audit
  runs the agent again;
- withdraws a submitted final step when a check changes after it;
- saves the agent's audits in the batch_audit format and identity, and
  returns the manual audit for a checklist that has one.

The agents of `dd_checks` and `submission_ready` use it.

## Ranking workflows

Use the existing `skills.ranking` engine to compare stored profiles directly.
`ranking_top_k` selects ranked IDs; `ranking_rationale` adds explanations while
preserving identity and order. `rank_person_rows` supplies structured results;
`ranking_persons` supplies the common Markdown table.

Resolve people through the existing roster and select stored insights through
shared readers. Person ranking currently requires LinkedIn IDs; output contact
metadata comes from canonical `Person` objects. The engine does not discover
people, refresh profiles, copy insights or index documents.

Keep domain objectives in their owning skill's configuration. Each workflow
documents its eligibility, prerequisites, cache dependencies, artifact identity
and failure behavior. Ranking orders supplied candidates; it does not enforce
domain exclusions. Reuse shared generation, validation and insight lifecycle
APIs. See the [ranking skill](../ranking/SKILL.md) for batching, ID recovery and
output adapters; keep those details there.

## Datasets and storage

### Paths and storage

Use `lib.datasets.paths` and `DatasetLocation` for dataset locations,
following `config/storage_domains.json`. Do not hardcode domain roots.

- `dataset_location` requires an existing dataset.
- `find_dataset_location` returns `None` when absent.
- `dataset_location_for_domain` resolves a location for creation in
  an explicit domain; it does not create the dataset.

Dataset slugs must be unique across domains. Use `list_dataset_names`,
`list_all_dataset_names` and `iter_domains` for enumeration.

Use `get_storage()` for ordinary application-data access, with relative
paths and no `..` components. Use domain abstractions such as
`InsightFile` for managed artifacts. Use `local_path()` when an
integration requires an OS path.

Application data uses `LOCAL_STORAGE_PATH`. `cache/` and `docling_data/`
use the configured machine-local storage root. Docling output is durable
parsed data. `cache/` also holds records that cannot be rebuilt; see
[what to keep in `cache/`](references/architecture.md#what-to-keep-in-cache).

### Temporary datasets

Temporary datasets may hold documents or text supplied directly by the user
through CLI, Google Chat or another interface. Save supplied text as a source
file and use `lib.ephemeral_dataset.prepare_ephemeral_dataset` with those files;
then invoke skills using the returned dataset name.

Preparing a new temporary dataset resets that name in the `generated` domain:
clear its complete dossier (source files, insights including manual overrides,
and metadata), parsed data and search index before ingesting the new material.
Never reset a permanent startup or community dataset through this workflow.
Index-cleanup failures must stop preparation so old evidence cannot carry over.

`discard_ephemeral_dataset` performs this same guarded cleanup without preparing
or ingesting replacement files. It raises on cleanup failure; the pitch-deck
service logs that failure separately while retaining the completed review.

Prepare once per investigation. Subsequent skills use the same dataset name
without preparing it again; their insights and manual edits remain available
throughout that investigation. Use distinct names for concurrent investigations.
Input files must be outside the directories being reset. This reset rule is an
explicit exception to retaining manual insights across separate investigations;
ordinary skill calls still preserve manual precedence.

If additional documents are provided for the same startup, add them to its
existing `datasets/` folder and run any insight skill against that dataset.
This continues the same investigation: no wipe or call to
`prepare_ephemeral_dataset` is needed. Use normal dataset synchronization and
insight freshness handling; preserve existing sources and manual insights.

### Sources and document references

Use `list_source_files` and `snapshot_source_files` for ingestible
source enumeration and hashing. Preserve their shared exclusion rules.

Use `parsed_filepath` to map source documents to parsed Markdown.

`resolve_document_path` returns the closest source-document path and
a similarity score. It does not enforce a minimum score or reject
ambiguity; callers must apply their acceptance policy.

Preserve `Chunk` objects and document/page metadata. Use `Chunk.to_md()`
for standard evidence rendering and the shared page-marker and
spreadsheet helpers when processing those formats.

### Ingestion and synchronization

Use `sync_datasets` to reconcile sources, parsed documents and Qdrant
indexing. It can convert documents, call model services, replace
indexed content and remove obsolete derived data.

Conversion, chunking, embeddings, sparse encoding, indexing and
manifests belong to the shared pipeline. Do not recreate these stages
in skills or modify revision metadata directly. Preserve document
replacement ordering: write replacement chunks before deleting
obsolete chunks.

Synchronization returns `IngestionResult` objects with counts and
`IngestionFailure` details. Use `raise_on_error=True` when downstream
work requires successful ingestion; the default can log failures and
return partial results. Permanent document-conversion problems
(unsupported format, corrupt/invalid files, and other non-recoverable
`InfrastructureError` responses) are ignored with an `ignored_reason`
so the rest of the dossier can sync; recoverable conversion failures
remain `IngestionFailure` entries and can still trip `raise_on_error`.
The retained `force` parameter does not force a rebuild.

Storage `refresh()` does not fetch external data in the current local
implementation. Application-storage mirroring is external to skills.
Existing source acquisition through Dealum/website imports is separate;
`ensure_startup_dataset` can perform a gated Dealum import and optional sync.
It can return a failure status while retaining local data unless strict errors
are requested. Document those existing side effects without adding new imports.

### Search and evidence

Use `lib.datasets.chat` for one model answer grounded in retrieved evidence;
`skills.dataset_chat` exposes the same functions. Use `dataset_search` for semantic retrieval. It synchronizes the dataset
before searching, so it is not read-only—even for an empty query.

Use `raise_on_error=True` when retrieval failures must remain distinct
from no matching evidence. Some retrieval failures otherwise return
an empty list; ingestion failures still propagate.

Reranking failures fall back to retrieval order, including when
`raise_on_error=True`. Retrieval, reranking and document-diversity
policies belong to the shared pipeline.

### Dataset state

Use `is_active_dataset`, `activate_dataset` and `archive_dataset`
for refresh-status markers. Archiving changes refresh eligibility;
it does not delete the dataset.
`update_dataset_inactivity` applies the bulk_refresh calendar-month expiry rule
using `latest_dataset_edit`; the existing `archive_dataset(age_days=...)` retains
its marker-age semantics for compatibility. Bulk archive markers are terminal for
automation; only manual activation removes the block. Bulk stage policy and expiry
rules are documented in the bulk_refresh skill.

Use the `dossier_maintenance` skill for operational maintenance rather
than adding repair or rebuild logic to unrelated skills.

## Infrastructure

### Configuration and prompts

Use `load_repository_config(*sections)` for repository configuration
and `get_env_var` for environment settings.

Keep prompts, instructions and skill tuning parameters under `config/`.
Required configuration must fail clearly when absent; defaults belong
only to explicitly optional settings.

Use `config_cache_key` for effective configuration. Do not edit
compiled configuration caches directly.

### Model calls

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
[Checklist audits by an agent](#checklist-audits-by-an-agent). The agents in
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

### Provider access and document conversion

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

### Scheduling and retries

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

### Logging and errors

Use `get_logger(__name__)` from `lib.infrastructure.logging`.
Do not configure separate handlers in skills. Bootstrap modules retain
their existing logging initialization to avoid import cycles.

Log internal progress and failures. Reserve console output for CLI
results and user-facing errors.

At infrastructure boundaries, use `InfrastructureError` with kind,
provider, operation and recoverability metadata. Chain the original
exception. Domain validation may use standard exceptions. A workflow that rejects
the caller's input before it starts raises `InputError`: the command line then exits
with code 2 and the API answers with HTTP 400.

Do not silently convert technical failures into missing evidence or
successful empty results. Preserve documented fallback behavior,
such as optional reranking fallback.

Core functions raise exceptions; they do not exit the process.
CLI wrappers use `lib.cli.run_command` for execution and error handling,
and `format_insights` for insight output. The existing Dealum batch CLI
implements its own per-startup error aggregation; this is a retained
implementation discrepancy, not a pattern for new wrappers.

### Known implementation discrepancies

Some existing adapters still expose standard or provider exceptions;
callers cannot assume every failure has InfrastructureError metadata.

Docling picture-description requests currently use a direct HTTP model
endpoint, conflicting with the LiteLLM rule. This requires separate
review; it is not authorization to introduce further direct model calls.

## Skills and orchestration

### Public APIs and structure

Keep one canonical workflow per skill and minimize public entry points.

User-facing workflows belong under `skills/`; shared infrastructure
and domain primitives belong under `lib/`. Preserve established
ownership, including the shared ranking package under `skills/ranking`.

Skill packages use snake_case names and contain `SKILL.md`.
Executable workflows normally have `__init__.py`, a thin `__main__.py`
and their implementation. Instruction-only skills need no CLI;
operational tools and shared utilities retain their established APIs.
Follow the [skill directory structure](references/architecture.md#skill-directory-structure).

Name the primary workflow API after the skill. Put the startup or dossier
first where applicable. Name its parameters as on the command line: `--top-k`
is `top_k`. Older option spellings are aliases on the command line only; Python
has one name. Preserve existing defaults and return types.

Use the skill directory's snake_case name consistently in registry keys,
dependencies, configuration, InsightFile calls and hardcoded insight paths.
For example, `person_profile` remains `person_profile` in a filename; do not
convert its underscores to hyphens. Existing stored files are migrated separately.

Insight-producing APIs return `list[InsightFile]`, including cached
results. Explicit adapters may return domain objects while sharing
the same underlying workflow.

### Skill table

`SKILL_REGISTRY` in `skills/skill_registry.py` is the central table of skills;
every skill has an entry. Write each fact about a skill once, and add a property
only when code reads it. Prompts and settings stay in `config/`, instructions in
`SKILL.md`. `SkillSpec` in `skills/skill_spec.py` documents the properties.

- `func` and `render` name functions as text. Do not import workflows in the
  table: the harness and every CLI read it at start-up.
- `inputs` declares the workflow's parameters, under the same names. The harness command is built from
  them, and so is the direct CLI unless it needs subcommands, a batch mode or its
  own exit codes. Do not parse those inputs or repeat the summary elsewhere.
- `side_effects` states what the skill does outside the repository's storage and
  index beyond reading and model calls, such as sending email or ordering
  profiles. It is shown in the harness help and the CLI help.
- `harness=False` keeps a skill with inputs out of the harness and so out of the
  hosted review site.
- `bulk_refresh=False` keeps a skill out of every bulk refresh: `all` and stage
  defaults skip it, and naming it is an error.

Tests compare the entries with the skill directories and with the signatures and
defaults of the workflows, and fail when a parameter and its option have different
names. `/config`, `/sync` and `/dataset_chat` are written by
hand in `skills/harness/harness.py`; the options of `startup_website_import` are
declared in its own CLI.

### Finished and failed runs

A run that finishes saves its result, and the latest version wins. A run that
fails saves nothing over the stored files, and never deletes any. This applies to
every skill, with or without a forced refresh. `batch_audit` does not save an audit
with a failed check. A forced refresh of a skill whose files depend on each other
holds them back with `save_when_finished` (`lib/insights/held.py`).

### Forced refresh

A skill that saves a generated report and reuses it takes `force_refresh` in its
workflow and `--force-refresh` in its CLI and harness command. The option
generates the report again although the stored one is current:

- It covers the skill's own files, including its intermediates and `batch_audit`
  checklists. Do not pass it to prerequisite skills; they reuse their results.
- Manual files still win and are never changed.
- Skills that always generate, imports, skills that send email and maintenance
  tools do not take it.

`--fresh` remains an older option spelling for `captable_build` and `cla_review`.

### CLI and harness

Everything about one startup, community or other subject is its dossier. A dossier
contains datasets (source files, in `datasets/`) and insights (generated reports,
in `insights/`). Skills work on dossiers, so user-facing text says "dossier" unless
it means the source files.

Name user-facing parameters by subject: `startup` for startup-specific workflows
and `dossier` for workflows supporting any dossier. Use singular names for
one input and plural names for selectors accepting multiple inputs, even when
only one is supplied (`--startup` versus `--startups`). Use role prefixes only to
distinguish inputs, such as `--source-dossiers` and `--target-dossier` when both
are present.

These options mean the same in every skill:

| Option | Meaning |
|---|---|
| `--dossier`, `-d` | The dossier the skill works on (`--dossiers` for several) |
| `--startup`, `-s` | The startup the skill works on (`--startups` for several) |
| `--include`, `-i` | The people to select, comma-separated, or `all` |
| `--exclude`, `-x` | The people to leave out |
| `--top-k`, `-k` | The number of results of a ranking |
| `--force-refresh` | Generate a current report again |

Startup skills that accepted `--dataset`/`-d` keep them as older spellings. In
`bulk_refresh`, `--exclude` names dossiers. Where selecting everyone can cost
money, such as in `person_profile`, omitting `--include` is an error (`explicit`).

Use the same names for the same subject and cardinality across skills, direct
CLIs and the harness. Option names use lowercase hyphen-separated words without
redundant `-name` suffixes; positional labels follow the same subject/cardinality
rules. Existing positional syntax and list parsing remain supported. Older option
spellings remain compatibility aliases; document and prefer canonical names.
The workflow functions use the same names, see [Public APIs and structure](#public-apis-and-structure). Shared
functions in `lib/` and script-internal helpers keep `dataset_name`.

Keep Typer entry points in `__main__.py`, built with `build_cli` where the
skill table declares the inputs. They parse and validate arguments, call the
public API and format results; business logic belongs in the implementation.

Use `lib.cli.run_command` and `format_insights` where applicable.
Programmatic callers import the public API rather than invoking a CLI.

Slash-command exposure belongs to `skills.harness`. Code that must detect failures
calls its `execute_command`, which raises `HarnessError`
(`HarnessUsageError` for invalid input); `dispatch_command` returns
failures as text for interactive use. One-shot commands exit with code 1 on failure.
Document supported commands in the skill's Usage section.
Harness registration does not imply bulk_refresh registration.

### Bulk-refresh registry

Register batch workflows in the [skill table](#skill-table) with their
callable, supported domains and prerequisite skill keys.
The registry also owns `mandatory_stages` for default per-dataset selection.
`excluded_mandatory_stages` suppresses defaults at selected stages without
affecting explicit skill selection or prerequisite expansion.
Selected `prepares_sources` jobs run before insight jobs for the same dataset;
this ordering does not add required dependencies or propagate failure skips.
These acquisition jobs are not implicitly added to explicit skill selections.

Bulk callables must support invocation with the dataset as their
single positional argument. The scheduler awaits async callables and runs
synchronous callables in worker threads. A skill may resolve an optional input
through its documented shared evidence helpers, as website import does for URLs.
Other required inputs must not be hidden
behind invented defaults just to make a skill batch-compatible.

Dependencies must reference registered skills and form an acyclic
graph. Let bulk_refresh expand dependencies and schedule eligible work;
do not reproduce its dependency graph inside individual skills.

A failed prerequisite causes dependent work to be skipped while
unrelated work can continue. Cross-domain dependencies apply to
matching prerequisite nodes within the selected dataset scope;
they do not automatically select additional datasets.

### Composition and compatibility

A skill may call another skill's public API to compose a workflow.
Direct calls do not automatically execute registry dependencies.

Respect each dependency's contract: some generate or refresh artifacts;
others only read existing inputs. Do not turn a read-only dependency
into implicit discovery or generation.

When both registry execution and direct composition invoke a
dependency, use compatible settings and reuse its managed artifacts.
Do not create competing variants or repeated regeneration.

Keep prompts and configuration with their owning skill. A new option
or dependency must be checked against existing callers, freshness
behavior and possible concurrent writes.

### Verification

For new or changed skills, update the relevant harness coverage and
contract tests. Verify public return types, CLI argument handling,
dependency order, failure propagation and artifact reuse as applicable.

Preserve explicit distinctions between insight-producing, operational
and instruction-only skills; not every skill belongs in bulk refresh.
