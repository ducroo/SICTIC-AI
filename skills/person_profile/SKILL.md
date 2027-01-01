---
name: person_profile
description: Generate individual profiles from an existing person roster, LinkedIn enrichment and dossier evidence, including founder-trait assessment for founders. Use for selected people or the complete roster.
---

# Person profile

Generate standard individual profiles for use directly or by other skills.

## Inputs and outputs

Returns one profile per selected person. In Python, omitting `include` selects
everyone in the roster, and `include_dataset_context=False` leaves out the dossier
evidence. The `person_profile_as_person_objects` adapter runs the same workflow and
returns populated `Person` objects.

Explicit unmatched names currently create sparse `Person` inputs for profiling;
they do not change the roster. The roster remains required even for these calls.

## Workflow and dependencies

Read the existing roster, resolve LinkedIn profiles and synchronize the dossier
before selecting reusable individual profiles. On a cache miss, combine the
resolved LinkedIn payload with `build_person_dossier` evidence when
`include_dataset_context` is enabled, then synthesize the profile.
The shared gatherer scans current parsed sources for full-word, ordered name
combinations unique within the existing roster, or exact email/LinkedIn matches.
Combinations require two words and eight letters; exact full names are exempt
from the length requirement but still checked for ambiguity. The threshold lives
in `config/people/dossier.json`. No discovery or NER call is needed.
Personal documents are included once (up to the existing 20,000-character limit);
other matches remain distinct chunks, excluding passages already in full documents.
Documents whose filename stem exactly matches `slugify(Person.identifier)` are
also included in full, even without a name mention or a CV-style filename.
The identifier slug must belong to exactly one roster row. These documents enter
`Person.dossier` during profiling; LinkedIn JSON remains separate. Missing parsed
output and oversized documents retain matching chunks. The retrieval-policy
version participates in generated profile freshness; manual precedence remains.
The profile prompt resolves attribution and ignores uncertain or unrelated evidence.
The roster and retrieval settings participate in profile freshness, so new name
collisions invalidate generated profiles; manual profiles retain precedence.

The prompt fixes the headings and their order. The model copies the LinkedIn texts
word for word, adds details from other sources below them with their source, and
keeps the LinkedIn version where sources differ. The discrepancy section lists only
material differences, such as an empty LinkedIn profile, a role missing from LinkedIn
or dates more than 6 months apart; the prompt defines them. Sections without content
are left out. The founder-trait section is for everyone whom a source calls a founder
or co-founder, also of a past company or a consulting firm.
The last section, "Investment Track Record and Preferences", comes from the same
evidence: a track record such as `datasets/track-record/<linkedin-id>.md` enters
`Person.dossier` like any other document of the person. No code handles it
separately. Without the section, no activity is recorded.
A manual profile is used as written, also by the ranking skills. Whoever writes one
includes this section, because nothing adds the track record afterwards.
[Shared profile standards](../standards_and_architecture/references/people.md#standard-person-profiles)
own identifiers, filenames, manual precedence and compatibility between consumers.
Profile filenames remain slugified; roster IDs and the `linkedin-id` metadata
header preserve the original handle. Shared filename-owner and metadata checks
reject ambiguous slugs or a stored profile belonging to another handle before
reuse or generation. Existing file migration is a separate maintenance action.

Direct calls never discover people. Run [persons_in_dataset](../persons_in_dataset/SKILL.md)
first when the roster is missing; bulk refresh declares that dependency.

## Side effects and failure behavior

LinkedIn resolution can fetch profiles and update stored JSON and registry state.
Resolution and synchronization occur even before a manual or reusable profile
is selected. Expected LinkedIn/Apify acquisition failures are logged; profiling
continues with successful enrichment and available dossier evidence. Newly generated
profiles with unresolved LinkedIn retrieval carry a Markdown INCOMPLETE notice.
The notice does not change reuse rules or manual precedence. Unexpected errors
and synchronization failures still raise. Generation settings affect freshness metadata, not filenames.

A missing or invalid roster raises. An empty roster with no explicit names
returns `[]`. With no dossier, mentions or LinkedIn payload, generation saves a
profile with a no-information note. Individual generation failures are collected:
successful files remain, but the API raises instead of returning a partial list.

## Usage

Both the harness and the direct CLI need `--include`: comma-separated names, or
`all` for the complete roster. On a large roster, `all` can order many missing
LinkedIn profiles.

```bash
conda run -n sictic-env python -m skills.harness -- /person_profile "<DOSSIER>" --include "<NAME>"
conda run -n sictic-env python -m skills.person_profile --dossier "<DOSSIER>" --include all
conda run -n sictic-env python -m skills.person_profile --dossier "<DOSSIER>" --include "<NAME_1>, <NAME_2>"
```

`/help` lists the options, and `python -m skills.person_profile --help` explains them.
Bulk refresh selects everyone.

## References

- [Implementation and adapter](person_profile.py)
- [Profile prompts and query](../../config/person_profile/)
- [LinkedIn resolution contract](../standards_and_architecture/references/people.md#linkedin-retrieval-and-persistence)
