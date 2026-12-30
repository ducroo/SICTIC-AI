---
name: dataset_maintenance
description: Diagnose, reset and reconcile dataset indexes and storage layouts. Inventory and apply versioned migrations for insight skill names, roster LinkedIn-ID formatting and the legacy Qdrant layout.
---

# Dataset maintenance

Operate on dataset indexes and storage through the existing shared abstractions.

## Operations and effects

| CLI operation | Scope and default |
|---|---|
| `diagnose` | List present/orphaned tenants for the selected embedding model. Adapter initialization may reconcile legacy layouts. |
| `prune` | List orphaned tenants; delete them only with `--apply`. |
| `delete --dataset D` | Immediately delete D's tenant across shared model collections **and its parsed directory**. Raw sources and insights remain. |
| `delete --dataset D --embeddings M` | Immediately delete one tenant/model and reset matching index metadata; preserve parsed files. |
| `delete --embeddings M` | Immediately delete the entire shared model collection and reset affected dataset manifests. |
| `rebuild-index --datasets D` | Reset that tenant for the configured embedding model, preserving parsing checkpoints; then synchronize by default. `--no-sync` stops after reset. |
| `activate` / `archive` | Set/remove refresh eligibility markers; do not delete the dataset. |
| `archive-by-stage` | Preview startup dossiers absent from Dealum, rejected or not selected to pitch. Pass `--apply` to archive them immediately. |
| `create` | Create the standard startup dossier and activate it. |
| `dataset-from-insight` | Reconcile selected insights into a generated dataset; can remove obsolete target files. Writes by default; `--dry-run` previews. Does not index. |
| `migrate` | Inventory registered migrations and save a JSON plan. `--apply --plan PATH` revalidates and applies that saved plan with file backups and a progress journal. See [migration workflow](references/migrations.md). |
| `migrate-startup-dossiers` | Plan layout changes and write a JSON manifest; `--apply` performs them. Conflicts produce an unsuccessful CLI exit. |
| `migrate-insight-manifests` | Preview reconstructable freshness metadata; `--apply` writes it. Skip manual/dynamic or unknown cases. |

A rebuild preserves valid parsed output, but subsequent normal synchronization
can reparse changed sources, missing output or changed parser configuration.
There is no blanket “never re-parses” guarantee.

Operations return their existing diagnostic/count/result types. Errors can leave
earlier operations completed; no cross-operation rollback is promised.
Legacy insight-manifest reconstruction contains old ranking/profile recipes;
it does not establish equivalence with every current skill cache key.

## Occasional archiving by Dealum stage

`archive-by-stage` checks active and unmarked startup dossiers against one
Dealum application list using the shared matching, alias and latest-application
rules. It groups candidates by absence, `Not selected to pitch`, `Rejected by Jury`
and `Rejected for other reason`. A name miss with a live stored Dealum ID is
reported separately for review. Already archived, community and generated
datasets are excluded.

Each invocation checks current data. Lookup errors, an empty application list,
ambiguous matches or unknown matched stages stop classification before any
marker changes. Only `--apply` writes archive markers. This operation ignores
inactivity and leaves `bulk_refresh` rules unchanged. Use `activate` to reverse
an archive. No dossier content is deleted.

## Usage

```bash
conda run -n sictic-env python -m skills.dataset_maintenance archive-by-stage
conda run -n sictic-env python -m skills.dataset_maintenance archive-by-stage --apply
conda run -n sictic-env python -m skills.dataset_maintenance diagnose
conda run -n sictic-env python -m skills.dataset_maintenance prune
conda run -n sictic-env python -m skills.dataset_maintenance rebuild-index --datasets example-startup --no-sync
conda run -n sictic-env python -m skills.dataset_maintenance dataset-from-insight --target-dataset example-generated --skill person_profile --dry-run
conda run -n sictic-env python -m skills.dataset_maintenance migrate
conda run -n sictic-env python -m skills.dataset_maintenance migrate --only skill_names
conda run -n sictic-env python -m skills.dataset_maintenance migrate --only roster_linkedin_ids
conda run -n sictic-env python -m skills.dataset_maintenance migrate --apply --plan /absolute/path/to/inventory.json
```

Read [the migration workflow](references/migrations.md) before applying a plan.
The default inventories `skill_names`, `roster_linkedin_ids` and `qdrant_layout`; `--only` selects a
comma-separated subset. Preview does not initialize a dataset Qdrant adapter,
scrape profiles, run models or change active data. An unavailable Qdrant server
is reported as a conflict; use `--only skill_names` or `--only roster_linkedin_ids`
for the respective file-only maintenance operation.
Stop refresh jobs and independent writers before applying. File backups do not
back up database vectors. Apply verifies that the selected migrations have no
remaining work; required index rebuilds still happen through normal synchronization.

These operations are not harness or bulk_refresh jobs. Use command `--help`
for selectors; `delete` has no dry-run flag.

`rebuild-index`, `activate` and `archive` accept comma-separated `--datasets`,
with `--dataset` retained as a compatibility alias. `delete --dataset` selects
one dataset. `create STARTUP` accepts one positional startup.
`dataset-from-insight` uses one `--target-dataset` and comma-separated
`--source-datasets`; its older `--source-dataset` alias remains supported.

## References

- [Index operations](maintenance.py), [CLI](__main__.py)
- [Dossier migration](startup_dossiers.py), [insight metadata migration](insight_manifests.py)
- [Migration workflow and extension contract](references/migrations.md), [migration implementation](migrations/__init__.py)
- [Shared storage contracts](../standards_and_architecture/SKILL.md#datasets-and-storage)
