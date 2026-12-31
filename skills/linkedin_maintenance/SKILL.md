---
name: linkedin_maintenance
description: Identify outstanding LinkedIn profiles, import manual JSON, diagnose cache state and migrate profile filenames, manual roster LinkedIn IDs, and related dossier files.
---

# LinkedIn maintenance

Reconcile manual LinkedIn retrieval with dossier caches and the shared registry.

## Operations and effects

- `missing`: read rosters from active startup/community dossiers and call the
  resolver with `allow_scrape=False`. It can register missing profiles or
  reconcile cached state; it is not read-only. Print distinct URLs for open/failed
  registry entries. Missing or malformed rosters can abort the scan.
- `import`: read one JSON object or an array. Write cleaned profile JSON through
  `LinkedInProfileStore` to registered dossiers and an optional explicit dossier,
  then remove resolved registry identities. Provider error/not-found records
  update registry status. Invalid/unidentified entries or entries without a
  target are skipped; writes already completed can remain after a later error.
  `publicIdentifier` takes precedence over URL/request fields. Stored filenames
  use its slug, while the payload retains the original normalized ID. Filename
  collisions and existing noncanonical filenames require separate migration;
  imports do not rename or consolidate existing cache files implicitly.
  For Apify exports with `originalQuery.url` or legacy `originalQuery.query`,
  reconcile the original request while saving under the returned `publicIdentifier`. A verified handle change is
  recorded in the local scrape journal and alias lookup after storage succeeds.
  Existing profile versions and manual roster files are preserved.
- `diagnose`: report registry entries and missing/cached dossiers without fetching
  profiles or writing changes.
- `migrate`: preview filename and manual roster ID updates; `--apply --plan PATH` applies
  the unchanged saved preview with backups. Read [the migration workflow](references/migration.md)
  before using it. Keep the newest same-identity JSON by file modification time,
  update manual roster IDs from unambiguous cached profiles, rename related source
  filenames, remove matching generated insights and preserve individual manual
  profiles. Conflicts block apply. The migration works from local cached profiles.
- `retry --linkedin-ids`: explicitly reset only the named failed requests for
  a later resolver pass. This command makes no external requests. Collection
  failures retain their known run ID; other failures receive a fresh attempt
  budget. Unknown IDs, open requests and confirmed missing profiles are rejected
  before any changes. Prior run journals are retained.

`lib.people.linkedin.maintenance` owns import and diagnostic behavior;
`lib.people.linkedin.migration` owns migration planning and application. These
operations do not generate person profiles. Manual roster writes belong to the
explicit migration apply. There is no harness command or bulk_refresh registration.

## Usage

```bash
conda run -n sictic-env python -m skills.linkedin_maintenance missing
conda run -n sictic-env python -m skills.linkedin_maintenance import profiles.json --dossier sictic-members
conda run -n sictic-env python -m skills.linkedin_maintenance diagnose
conda run -n sictic-env python -m skills.linkedin_maintenance migrate
conda run -n sictic-env python -m skills.linkedin_maintenance migrate --apply --plan /path/to/preview.json
conda run -n sictic-env python -m skills.linkedin_maintenance retry --linkedin-ids jane-doe,john-doe
```

## References

- [Workflow adapter](maintenance.py), [CLI](__main__.py)
- [Shared import and diagnostics](../../lib/people/linkedin/maintenance.py)
- [Migration workflow](references/migration.md), [implementation](../../lib/people/linkedin/migration.py)
- [LinkedIn persistence contracts](../standards_and_architecture/references/people.md#linkedin-retrieval-and-persistence)
