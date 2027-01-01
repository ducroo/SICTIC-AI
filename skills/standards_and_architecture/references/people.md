# People: identity, evidence and workflows

## Canonical person object

Use [lib.people.model.Person](../../../lib/people/model.py) between discovery,
enrichment, profiling and consumers. Preserve identity, contact, evidence and
profile fields; table-specific values belong in namespaced `adhoc_data`.

`Person` normalizes LinkedIn IDs and emails on construction. Reuse its module's
`normalize_email_addresses` and `extract_email_addresses`. Full-name cleanup
belongs to LinkedIn resolution's `sanitize_name`, not the constructor.

## Identity and matching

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

## Authoritative roster and table parsing

The [persons_in_dataset skill](../../persons_in_dataset/SKILL.md) owns discovery
and initial roster creation. [lib.people.discovery](../../../lib/people/discovery.py)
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
[markdown_table_to_person_objects](../../../lib/people/markdown.py) and preserve
additional columns under their tag.

## Person evidence gathering

Use [build_person_dossier](../../../lib/people/dossier.py) for separate dossier and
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

## LinkedIn retrieval and persistence

Use [LinkedInResolver](../../../lib/people/linkedin/service.py):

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

Use [LinkedInProfileStore](../../../lib/people/linkedin/store.py); its `write`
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

Use [LinkedInRegistry](../../../lib/people/linkedin/registry.py) mutation methods
and their locked updates, not independent load–modify–save or direct JSON edits.
Use `linkedin_profile_not_found` to distinguish confirmed absence from failed or
pending retrieval. [diagnose_registry and import_profiles](../../../lib/people/linkedin/maintenance.py)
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

## Standard person profiles

[person_profile](../../person_profile/SKILL.md) reads the roster, enriches LinkedIn
and gathers dataset evidence. Its standard prompt includes founder-trait
instructions. Everyone whom a source calls a founder or co-founder gets that
section, also for a past role or for an investment or consulting firm; it states
for each company whether the role is current, past or unclear. Having the section
does not make a person a founder of the startup under review: the team audit
assesses only the active founders of that startup.
The headings and their order are fixed, because the ranking and team skills read them.

`person_profile` returns `list[InsightFile]`; `person_profile_as_person_objects`
returns populated `list[Person]` from the same workflow. Explicit-name selection
and its current out-of-roster behavior are documented in that skill.

Pass `Person.identifier` to `InsightFile`: `<identifier>-<model>.md` with shared
filename normalization. Preserve manual profile precedence and the existing
`include_dataset_context` option. Do not add assessment or workflow suffixes.
Registry and direct team calls use the same standard profile settings and caches.

## Skill responsibilities

Use these skill documents for selection rules, prompts, CLI options and limitations:

| Owner | People workflow |
|---|---|
| [persons_in_dataset](../../persons_in_dataset/SKILL.md) | Discovery and editable-roster creation. |
| [person_profile](../../person_profile/SKILL.md) | Enrichment and standard individual profiles, with investment track records. |
| [linkedin_maintenance](../../linkedin_maintenance/SKILL.md) | Missing-profile diagnostics and manual imports. |
| [member_preferences](../../member_preferences/SKILL.md) | Roster identities and namespaced preferences. |
| [team_profile](../../team_profile/SKILL.md), [team_profile_revised](../../team_profile_revised/SKILL.md) | Team assessment using standard profiles. |
| [ranking](../../ranking/SKILL.md), [suggested_startups](../../suggested_startups/SKILL.md) | Selection from existing identities and profiles. |
| [deep_dive_invitation](../../deep_dive_invitation/SKILL.md) | Supplied contacts, preferences and reconciliation. |
| [bulk_refresh](../../bulk_refresh/SKILL.md) | Declared discovery/profiling dependencies. |

Do not assume all consumers support every identity fallback. In particular,
the ranking skills only consider members with a LinkedIn ID.

## Compatibility coverage

Use [Person tests](../../../tests/models/test_person.py),
[table parsing](../../../tests/people/test_markdown_people.py),
[dossiers](../../../tests/people/test_dossier.py), and [LinkedIn tests](../../../tests/linkedin/)
(identity, resolver, store, registry and maintenance).
[Discovery tests](../../../tests/skills/test_persons_in_dataset_skill.py) and
[standard profile tests](../../../tests/person_profile/test_person_profile_standard.py)
cover the roster/profile boundary.
