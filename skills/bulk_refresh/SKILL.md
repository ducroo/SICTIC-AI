---
name: bulk_refresh
description: Run registered insight workflows over selected startup and community dossiers with prerequisite ordering. Use for an intentional batch refresh or an externally scheduled run.
---

# Bulk refresh

Update dossier refresh states, then prepare selected dossiers and execute their
stage-mandatory or explicitly selected registry workflows.

## Operations and effects

The async `bulk_refresh(datasets=None, skills=None, exclude=None)` returns `None` on success.
Selectors are comma-separated strings or `all`. No dossier selector means
active startup/community dossiers after state updates; when skills are also
omitted, include open, unarchived Application dossiers for screening. With
explicit skills and no dossier selector, keep the active-dossier selection; `all` includes inactive
ones. Named dossiers may also be inactive and explicit selection does not activate
them. Generated dossiers are excluded. Omitted skills select mandatory skills
per dossier's stage; `skills=all` selects the full applicable registry. Named
skills expand their prerequisites. Domain restrictions always apply.

## Dossier scope and state

First determine candidate dossiers, resolve their Dealum stages and update markers
using the existing local timestamps. Then acquire Dealum sources for active
dossiers and selected open, unarchived Application dossiers, including newly
discovered dossiers. Application dossiers are created without an active marker.
All candidate states are decided before downloads begin; downloads cannot keep
an already expired dossier alive. Non-Dealum dossiers use local files from the
separate external sync. This step performs no parsing, embedding or insight generation.
Named selectors limit all state updates
and imports to those named dossiers. A named missing startup is created only when
its resolved Dealum stage is always active or Application; an absent match or other stage is an
error without dossier creation. Startup aliases use the shared canonical slug.
Broad selectors also discover missing
dossiers in the always-active stages and, for default skill selection or an
explicit dossier scope, Application, using the shared Dealum matcher and
`ensure_startup_dossier`; historical pitched/rejected applications are not imported
just because no local dossier exists. Existing archived dossiers in scope are
still assigned their current stage, but are not downloaded or automatically reactivated.
When Dealum has no matching application, bulk refresh logs a debug message
for archived dossiers and a warning for other dossiers.

| Dealum stage | Refresh state |
|---|---|
| `Under Review`, `Jury`, `Pitching`, `Jury reserves (for pitching)`, `Matchmaking`, `Selected (for Pitching)` | Active regardless of age |
| `Application`, `Rejected by Jury`, `Rejected for other reason`, `Not selected to pitch` | Three-month inactivity rule for existing dossiers |
| `Pitched @ SICTIC` | Three-month inactivity rule |
| Successfully confirmed absent from Dealum; community dossiers | Three-month inactivity rule |

The inactivity interval is three calendar months, configured in
`config/bulk_refresh/lifecycle.json`. Use the latest file edit in `datasets/`,
including the active marker and non-ingestible source files. Exclude hidden files,
Finder folder icons (`Icon\r`), raw Dealum API JSON, manifests and the archived
marker. Insights and parsed data
are outside this source directory. A pitched stage observation never resets the
active marker. Unchanged Dealum source files retain their timestamps on import.

Active dossiers outside the always-active stages expire when their latest edit
reaches the cutoff. An archived marker takes precedence over every stage: new source
material and later stage changes never reactivate it. Only manual activation removes
that block. An unmarked dossier defaults to archived unless an always-active stage
applies. An unmarked dossier at stage `Application` stays unmarked, so
it is activated once it reaches an always-active stage. Renaming the active
marker to archived is not a qualifying source edit. Archiving changes
eligibility only; it does not delete or zip anything.

Application-stage screening does not activate unmarked dossiers. Existing active
Application dossiers retain the inactivity rule; explicitly archived dossiers
remain protected. Selected active Application dossiers are downloaded even with
explicit skills. Explicit skills without a dossier selector do not discover new
Application dossiers or include unmarked ones. Missing dossiers in Under Review,
Jury, jury reserves, Pitching, Matchmaking and Selected (for Pitching) are still
discovered normally. Pitched and rejected history is never imported merely
because it exists in Dealum.
Explicit dossier selection can process local archived files, but does not remove
the archive or enable downloads.

Missing credentials, failed lookups, ambiguous applications and unknown/missing
stages are errors, not “absent from Dealum.” Affected startup work is skipped;
unrelated dossiers continue and the run raises at the end. Community dossiers do
not require a Dealum lookup. A broad discovery failure is also reported.

## Mandatory skills

The existing registry declares `mandatory_stages` alongside domains and
dependencies. `"*"` means every stage; `None` means confirmed absent from Dealum.
Stage-specific mandatory declarations apply to startups, not community dossiers;
wildcard declarations also apply to supported community dossiers.

| Skill | Mandatory stages |
|---|---|
| `startup_sector` | All startups, at every stage |
| `startup_profile`, `persons_in_dataset` | All supported dossiers except Application-stage startups |
| `submission_ready` | `Application`, `Under Review` |
| `application_feedback` | `Application`, `Under Review`, after `submission_ready` |
| `startup_website_import` | `Jury`, jury reserves, `Pitching`, `Matchmaking`, `Selected (for Pitching)`, `Pitched @ SICTIC` |
| `startup_traction` | `Pitched @ SICTIC`, absent from Dealum |

Application-stage defaults run only `startup_sector`, `submission_ready` and the
feedback draft of [application_feedback](../application_feedback/SKILL.md). Registry
`excluded_mandatory_stages` suppresses the wildcard profile/discovery defaults;
explicit skill selections and dependencies remain unaffected.

`person_profile` is not mandatory at any stage. It remains available through
explicit skill selection, `--skills all`, or as a prerequisite of a selected skill.

`jury-review` and automatic company-research submission have no registry stage
declarations. CompanyResearch collection below only retrieves existing requests.
Mandatory means invoke with
normal cache reuse, not force regeneration. Selected `prepares_sources` jobs
finish before insight jobs for the same dossier; bulk execution synchronizes their
acquired content. This is execution ordering, not a required dependency: failed
website acquisition is logged and reported, while insights continue with available
evidence. Only declared `depends_on` dependencies propagate skill-failure skips.
Explicit skill lists do not implicitly add website crawling.

## Execution and compatibility

`exclude` / `--exclude` accepts comma-separated source dossier names using the
same normalization as `--dossiers`. With exclusions and no dossier selector,
start from all startup/community dossiers, including inactive ones. Otherwise
subtract exclusions from the explicit selection. Unknown excluded source names
raise before preparation; known names outside the selection have no effect.
Excluding every selected dossier logs and returns without doing work.

After target resolution, select skills and build dossier–skill jobs and their
dependencies. Before ingestion, collect completed CompanyResearch reports and
LinkedIn profiles from existing requests for healthy selected dossiers. CompanyResearch
collection is restricted to selected startups; it performs no company lookup,
new research submission, held-queue advancement or polling. LinkedIn uses
`collect_pending_profiles`, without new scraping submissions or waiting for actors.
Then synchronize selected dossiers before scheduling those jobs.
Source acquisition during target resolution is separate from this expensive
parsing/indexing step. The scheduler supports async callables and runs synchronous
callables in worker threads, allowing the canonical website importer to register
directly without another entry point.
Independent ready jobs run concurrently. Cross-domain dependencies cover
prerequisite nodes within the selected dossier scope; they do not add dossiers.
The [registry](../skill_registry.py) owns supported domains and dependencies.
Entries with `bulk_refresh=False` never run here. A run is refused before any work
if an allowed skill depends on one of them.

After each job batch containing successful `persons_in_dataset` jobs, collect
LinkedIn results again for those dossiers before the next batch can start
dependent person/team profiles. Synchronize only dossiers whose LinkedIn source
content changed. Snapshot the full checkpoint scope before collection, since a
shared actor run can publish profiles into multiple registered dossiers through
the resolver's existing routing. Running requests remain registered for a later
run. These checkpoints do not submit new jobs; selected discovery/enrichment
skills retain their normal submission behavior.

Collection errors are logged and included in the final problem table; available
evidence and independent insight jobs continue. A failure to ingest newly collected
profiles skips remaining jobs for that dossier and their dependants. Unchanged
LinkedIn content does not cause an extra synchronization.

Pre-ingestion failures skip affected jobs and their dependants. Skill failures
also propagate skips, while independent work continues. Completed artifacts
remain saved. After runnable work finishes, problems raise `BulkRefreshError`;
an empty dossier selection logs and returns.

Side effects are those of preparation and selected skills, including source
imports, discovery, enrichment, conversion, indexing and report generation.
Each skill owns artifact reuse. The command does not itself install a schedule.
One run shares its Dealum application snapshot and successful imports across
composed workflows. This run-local reuse does not change standalone import calls.
Google Drive synchronization and cron scheduling remain external. At Application
and Under Review stages, application_feedback emails each new or changed
screening decision once per startup to APPLICATION_FEEDBACK_RECIPIENTS, with a
draft reply when the review has concerns. No separate nightly sender is needed.

## Usage

```bash
conda run -n sictic-env python -m skills.bulk_refresh --dossiers example-startup,sictic-members --skills expert_search
conda run -n sictic-env python -m skills.bulk_refresh --dossiers all --skills startup_profile
conda run -n sictic-env python -m skills.bulk_refresh --exclude sictic-members --skills persons_in_dataset
```

This operational tool has no harness command.

## References

- [Implementation](bulk_refresh.py), [CLI](__main__.py)
- [Registry contract](../standards_and_architecture/SKILL.md#bulk-refresh-registry)
