# Datasets and storage

## Paths and storage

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
[what to keep in `cache/`](architecture.md#what-to-keep-in-cache).

## Temporary datasets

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

## Sources and document references

Use `list_source_files` and `snapshot_source_files` for ingestible
source enumeration and hashing. Preserve their shared exclusion rules.

Use `parsed_filepath` to map source documents to parsed Markdown.

`resolve_document_path` returns the closest source-document path and
a similarity score. It does not enforce a minimum score or reject
ambiguity; callers must apply their acceptance policy.

Preserve `Chunk` objects and document/page metadata. Use `Chunk.to_md()`
for standard evidence rendering and the shared page-marker and
spreadsheet helpers when processing those formats.

## Ingestion and synchronization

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

## Search and evidence

Use `lib.datasets.chat` for one model answer grounded in retrieved evidence;
`skills.dataset_chat` exposes the same functions. Use `dataset_search` for semantic retrieval. It synchronizes the dataset
before searching, so it is not read-only—even for an empty query.

Use `raise_on_error=True` when retrieval failures must remain distinct
from no matching evidence. Some retrieval failures otherwise return
an empty list; ingestion failures still propagate.

Reranking failures fall back to retrieval order, including when
`raise_on_error=True`. Retrieval, reranking and document-diversity
policies belong to the shared pipeline.

## Dataset state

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
