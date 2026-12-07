# LinkedIn filename migration

Use `migrate` to bring existing LinkedIn cache filenames into the shared
`slugify(publicIdentifier)` convention on any machine running this repository.
It is local maintenance, not profile retrieval or a bulk_refresh job.

## Preview, review, apply

```bash
conda run -n sictic-env python -m skills.linkedin_maintenance migrate
conda run -n sictic-env python -m skills.linkedin_maintenance migrate --apply --plan /absolute/path/from-preview.json
```

The default uses configured application storage. `--root /path/to/base` selects
another storage base containing `storage/`, for example a separate local temp
cache. Supply the same root when applying that preview. There are no machine-
specific paths in the skill. Generate a fresh preview on the Mac mini rather
than applying a plan generated against another machine's files.

Preview writes only its JSON report under machine-local
`cache/linkedin_profile_migration/previews/`. `--plan PATH` selects its report
location; reports must remain outside active `storage/`. The CLI prints counts,
conflicts and the report path. Conflicts produce exit code 2 and block apply.
Run apply with bulk refresh stopped; it shares the local acquisition lock with
imports and Apify collection, but does not coordinate independent machines or
external storage synchronization.

## Planned operations

- Recursively find individual profile JSON in folders named `linkedin` under
  `storage/`, including temporary caches. Dataset locations come from the normal
  domain configuration. Batch exports, errors and unidentified records are
  reported and skipped. Source JSON contents are not rewritten.
- Compute the filename from the shared profile-ID parser and `slugify`. A
  profile URL supplies the existing fallback when `publicIdentifier` is absent.
  An already correctly named profile needs no action.
- Group duplicate targets within each folder. For one canonical identity, keep
  the snapshot with the greatest file modification time and preserve that time.
  Equal newest timestamps with different contents require review. Different IDs
  sharing a slug and empty slugs are conflicts; never choose an identity by date.
- Rename related source files within the same dataset's raw tree when their
  exact filename stem matches the old stem, retaining their extension. Existing
  identical targets can be retained; differing targets are conflicts.
- Remove generated insight files whose filename identity matches the old stem.
  Match the model-tagged filename (with a skill prefix for root insights), not
  its body.
  Individual manual insights are preserved and listed for review.
- Update populated LinkedIn ID cells in manual `persons_in_dataset` and
  `persons-in-dataset` roster tables. Look up each ID in the same dossier's
  cached profiles. An exact profile identity takes precedence. Otherwise, use
  the old JSON filename only when it identifies a single profile. Write the
  profile's `publicIdentifier` and preserve the Markdown around the cell.
  Empty, unmatched and ambiguous cells remain as written. The preview lists
  each changed cell and its source profile.

Apply rebuilds the preview under the acquisition lock and refuses changed plans,
files, modification times or relevant inventories before changing active files.
Every affected original is backed up under a UUID run directory in machine-local
`cache/linkedin_profile_migration/runs/`, outside active profile folders. The run
contains the original plan, byte-preserving backups, original timestamps and a
progress/error journal. Apply writes and verifies the canonical profile files,
then applies and verifies the roster updates before removing the old profiles.
Original roster timestamps and winning profile
timestamps are preserved. Both roster filename styles can be processed before
or after the skill-name migration. Generate a fresh preview if you change the
skill filenames first, or if your saved LinkedIn plan predates roster updates.
An interrupted apply can leave partial work; no automatic rollback is promised.
Retain the run directory until verification is complete.

Inspect preserved manual insights and `datasets_to_sync` after applying. Normal
dataset synchronization reconciles parsed/indexed sources after renames; normal
skill workflows regenerate removed outputs. This command does not synchronize,
change the outstanding registry, start scraping, call models or send messages.
