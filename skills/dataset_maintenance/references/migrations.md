# Dataset migrations

`dataset_maintenance migrate` is the common entry point for inventorying and
applying versioned data migrations. It uses configured storage domains and routed
storage; application data and local parsed/cache data may live on different disks.
It is an operational command, outside the harness and `bulk_refresh` registry.

## Inventory, inspect, apply, verify

```bash
# Inventory all registered migrations; save the printed plan path.
conda run -n sictic-env python -m skills.dataset_maintenance migrate

# Or inventory only skill naming, without connecting to Qdrant.
conda run -n sictic-env python -m skills.dataset_maintenance migrate --only skill_names

# Inventory Qdrant for another model, if required on this installation.
conda run -n sictic-env python -m skills.dataset_maintenance migrate \
  --only qdrant_layout --embeddings ollama/qwen3-embedding:8b

# Apply the exact reviewed inventory. Do not repeat selectors here.
conda run -n sictic-env python -m skills.dataset_maintenance migrate \
  --apply --plan /absolute/path/to/inventory.json
```

Preview writes only its JSON report, by default under machine-local
`cache/dataset_migrations/previews/`. `--plan PATH` chooses another report location,
outside active `storage/` and `docling_data/`. It prints a summary, conflicts and
the report path. Exit 0 means the inventory completed without conflicts; exit 2
means conflicts need review; command/application failures exit 1. Inspect each
migration's detailed inventory and warnings in the saved report, not just counts.
Unknown selectors are errors. All registered migrations run by default, including
ones added in the future; use `--only` to keep an operation explicitly scoped.

Before applying, stop local refresh, profiling and ingestion jobs and prevent
independent machines or external storage synchronization from writing the same
trees. The maintenance lock serializes these migration commands; existing insight
manifest locks also protect metadata updates. Ordinary source/insight writers,
Qdrant writers and other machines do not all participate in the maintenance lock.

Apply rebuilds the inventory against the current code, storage roots, embedding
model and Qdrant endpoint. It rejects edited plans, new/missing/changed inventory
files, changed timestamps, targets and changed collection inventories. A plan is
machine-specific: generate it on the installation to be migrated. After changes
or a deployment, make a new preview rather than editing a saved plan.

Every affected existing local file is backed up byte for byte with its modification
time under `cache/dataset_migrations/runs/<run-id>/backup/`. The run also contains
the original `plan.json`, a `result.json` status/error journal and a durable
`progress.jsonl` event per completed action. Backup hashes
and timestamps are verified before any migration handler is applied. Apply then
runs another inventory and records its summary; a remaining action or conflict
makes the run unsuccessful. This proves the selected structural migrations are
complete, not that dependent indexes or generated datasets have been refreshed.

Errors can leave partial work. There is no automatic rollback or automatic replay
of a partially applied saved plan. Keep the run directory, inspect `completed`
and the error in `result.json` (or `progress.jsonl` after abrupt interruption), recover affected files from backups if necessary,
and inventory again before continuing. Never overwrite manual changes made after
the run with an old backup. Database recovery requires a separately retained
Qdrant backup; the local file backups do not contain database vectors.

## Registered migrations

### `roster_linkedin_ids`, version 1

Normalize ID cells in every stored manual/model-generated `persons_in_dataset`
Markdown roster, including superseded model versions, through the shared LinkedIn
parser. Decode URL escapes, normalize lowercase/NFC and extract the handle from a
profile URL or Markdown link. This changes representation only; it does not infer
a different handle from a person's name, an ASCII filename, or another cached
profile. For example, `egl%c4%97-…` becomes `eglė-…`.

```bash
conda run -n sictic-env python -m skills.dataset_maintenance migrate --only roster_linkedin_ids
conda run -n sictic-env python -m skills.dataset_maintenance migrate --apply --plan PATH
```

The saved inventory lists each old/new cell and its line number. Apply uses the
common verified file backups and journal. It changes only ID-cell text, retaining
names, emails, other columns, prose, whitespace around cells, line endings and
file modification times. It does not regenerate manual rosters or alter freshness
metadata: decoded identities and source/configuration revisions remain the same.
Generated datasets containing copied rosters are outside this migration's scope.

Malformed roster tables and unsafe paths are conflicts. IDs that cannot be parsed
or still contain percent escapes after decoding are preserved and reported as
warnings. Suspicious symbols/punctuation are also flagged for identity review;
their representation can be decoded, but the characters themselves are retained.
Warnings do not block normalization of other cells and remain in the final
inventory. Accent-stripped but otherwise
well-formed IDs and handle aliases are not repaired by this representation migration.

Canonical skill paths are a prerequisite. If legacy `persons-in-dataset` paths
are found, the inventory blocks apply and asks for `--only skill_names` first.
Then create a fresh roster inventory. This prevents overlapping rename/edit
operations in an all-migrations run on an older installation.

### `skill_names`, version 1

Bring insight skill names into the repository's snake_case convention:

| Old | New |
|---|---|
| `insights/person-profile/jane-doe-gpt-6-luna.md` | `insights/person_profile/jane-doe-gpt-6-luna.md` |
| `insights/persons-in-dataset-startup-manual.md` | `insights/persons_in_dataset-startup-manual.md` |
| `insights/submission-ready/<run-id>/response.json` | `insights/submission_ready/<run-id>/response.json` |
| `insights/batch-audit/submission-ready-readiness-gpt-6-luna.json` | `insights/batch_audit/submission_ready-readiness-gpt-6-luna.json` |

Aliases come from canonical repository skill folders containing `SKILL.md`, plus
the shared insight producers `batch_audit`, `structured_output` and `job_criteria`.
The exact mapping is saved in the inventory and revalidated at apply time. Only
the first directory component under a dossier's insight root, or the leading
skill prefix of a root insight filename, is changed. The `batch_audit` producer
also embeds its calling skill at the start of the filename identity; that known
prefix is migrated in both old and already canonical audit directories. Longest
skill prefixes win. Nested run directories and all filename extensions are supported.

The inventory covers discoverable datasets in every configured domain, including
inactive and generated datasets. Non-discoverable entries are reported as warnings;
unknown skill names and empty legacy directories have no automatic migration.
Symlinks encountered as files or parent components are conflicts, not followed.

Manual and generated insight files are renamed without changing their bytes or
modification times. Apart from the explicitly typed calling-skill audit prefix,
no person/LinkedIn identity, dataset name, model suffix,
delimiter, report text, JSON body, hyperlink, raw source or parsed document is
rewritten. In particular, hyphens inside `jane-doe`, `gpt-6-luna` or a run ID stay
hyphens. This is not a global text find-and-replace. LinkedIn identity filenames
remain the responsibility of `linkedin_maintenance migrate`.

Freshness-manifest entry paths are migrated in the existing routed
`.insight-manifest.json` files. Their model, configuration hashes, indexed source
revisions and other metadata are preserved, including entries for currently absent
artifacts. The migration does not invent freshness metadata for legacy files.
Malformed/unsupported manifests are conflicts rather than silently discarded.

If a destination already exists with identical content, retain the canonical file
and its timestamp and remove the backed-up legacy duplicate. Different contents
block the entire saved plan; there is no newest-file or generated-over-manual
preference. Incompatible freshness entries for the same destination also block
apply. Old skill directories are removed only when empty; lock files are ignored.

After this migration, existing reports can be read under their canonical skill
paths. Generated datasets containing copies of old insight files and embedded
links/references inside report bodies are not rewritten: reconcile relevant
generated datasets with `dataset-from-insight`, then synchronize them if needed.

### `qdrant_layout`, version 1

Expose the existing collection-per-dataset → shared-per-embedding-model migration.
Inventory uses `QdrantAdmin`, avoiding the automatic migration side effects of
constructing `QdrantAdapter`. It covers the selected embedding model (the configured
default unless `--embeddings` is given), exact legacy collection names belonging
to known datasets, shared collection dimensions/BM25 configuration, point counts
and the affected local ingestion manifests. Unrelated/unknown collections remain
untouched. An unreachable server or incompatible dimensions/configuration is an
inventory conflict, never interpreted as an empty database.

Apply calls the adapter's existing compatibility implementation; it does not copy
legacy vectors into the shared collection. It prepares the shared collection,
clears affected indexing checkpoints and dataset revisions while retaining parsing
checkpoints, then deletes the exact legacy collections. The report lists
`datasets_to_sync`: normal dataset synchronization must rebuild those indexes.
Do not expect search completeness until that rebuild succeeds. Take an operational
database backup before applying if recovery of old vectors is required.

Qdrant collection names, point counts and dimensions are checked for staleness;
the inventory does not hash every vector or payload. Same-count concurrent database
updates cannot be detected reliably. Stop writers as described above.

The normal adapter's automatic compatibility path remains for older installations.
An explicit maintenance run works even if the process previously checked that
model's layout. Retain both paths until the operational audit described in
[installation and operations](../../../docs/installation-and-operations.md#qdrant-legacy-migration)
permits removing legacy compatibility. Already migrated installations have zero
legacy actions; reindexing/BM25 repair is a separate `rebuild-index` operation.

## Adding a future migration

Implement one focused handler module in `migrations/` and register its stable
snake_case ID in `MIGRATIONS` in `migrations/__init__.py`. Keep domain transformation
logic in its existing owner; the handler should inventory and call that shared
implementation. Do not add a second path/layout/identity normalization rule.

Each handler supplies:

- `inventory(storage, *, embeddings, admin)`: no active-data writes, model calls,
  scraping or implicit adapter migration. Return JSON-serializable, deterministically
  ordered data with a handler `version`, `summary`, `conflicts`, `pending` count,
  detailed actions and preconditions. Include file fingerprints in `checks`,
  affected originals in `backup_paths`, and existing insight manifests to lock in
  `manifest_locks` when applicable. Report unsupported/ambiguous input explicitly.
- `apply(step, *, storage, admin, record)`: execute only the reviewed actions,
  reuse established APIs, recheck preconditions close to file changes and call
  `record(...)` after completed operations. It runs only after all selected
  inventories validate and all local backups succeed. State database effects and
  recovery limits explicitly; local backups are not a database snapshot.

The common runner owns the outer plan schema version, selection, root/endpoint
binding, full re-inventory comparison, file backups, journal and post-inventory.
Change the relevant version when an existing migration's interpretation changes;
old saved plans must fail closed. Avoid a global "migration completed" marker:
new imports or restored old files can introduce work again, so inventory actual
state on every run.

Handlers currently run in sorted ID order, without inferred dependencies. Keep
their writes independent. If a new migration needs to transform the same files
as an existing one, coordinate that transformation in its domain owner and plan
the combined change explicitly before registering it; do not depend on incidental
registry order or weaken stale-file checks to permit overlapping writes.

Add pytest coverage for inventory without side effects, successful apply and
idempotence, conflicts, stale/edited plans, backups, partial failures and existing
consumer compatibility. Use isolated storage and mocked external services. Test
the actual behavior, not just report wording.

The older `migrate-startup-dossiers` and `migrate-insight-manifests` commands remain
available with their documented behavior. They are not registered here: they do
not yet satisfy this saved-plan/revalidation/backup contract. Wrap or refactor
them deliberately with regression coverage before adding them to the registry;
do not imply that the new runner retroactively protects their old entry points.
