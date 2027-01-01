---
name: expert_search
description: Rank SICTIC members for a startup's due-diligence needs using stored person profiles and the startup profile. Use to find people who can judge its customers, market or technology.
---

# Expert search

Find the members who can best judge whether a startup's key claims are true.

## Inputs and outputs

Returns one Markdown ranking. The person filters accept names, emails or LinkedIn
IDs using the [shared ranking selection rules](../ranking/SKILL.md).

Save through `InsightFile` in the startup's insights directory as
`expert_search-<startup>-<model>.md`.

## Workflow and dependencies

Resolve the dossier through `ensure_startup_dataset`. Preserve a manual ranking
override before preparing dependencies. Otherwise request the normal
`startup_profile`, insert its content into the configured expert_search objective,
and rank stored `person_profile` insights from `sictic-members`.
The objective looks for first-hand insight into the startup's customers, its market
or its technology, then weighs calibre and rare knowledge. Skills in team building,
finance or legal matters do not count. Profiles are compared with `ranking_strikes`,
described under [ranking](../ranking/SKILL.md#workflow-and-dependencies).

Direct calls require an existing member roster and person profiles; they do
not discover or refresh members. Bulk refresh runs the prerequisites in the
[registry](../skill_registry.py) first: `startup_profile` for the startup, and
`person_profile` for the community dossiers in the same run, so that the ranking
uses current profiles.

Use `InsightFile.find(selection="reusable")` after reading the startup profile.
Freshness depends on indexed revisions of the startup and `sictic-members`,
plus the objective, shared ranking/structured_output configuration, supplied
startup_profile content, the stored profiles of the selected members and runtime
filters/limit. A changed startup profile or member profile invalidates the ranking
even without reindexing. Edits to the roster alone are not tracked by this cache.

## Side effects and failure behavior

Startup preparation may import or index documents and generate its profile.
Ranking reads member profiles, calls the shared ranking engine when needed,
and saves the completed report. It performs no outreach.
Input and generation failures propagate without saving a new ranking.
Missing indexed revisions prevent verified cache reuse.

## Usage

```bash
conda run -n sictic-env python -m skills.harness '/expert_search "<STARTUP_NAME>"'
conda run -n sictic-env python -m skills.harness -- /expert_search "<STARTUP_NAME>" --exclude "Jane Doe,John Doe" --top-k 8
conda run -n sictic-env python -m skills.expert_search --startup "<STARTUP_NAME>" --top-k 8
```

`/help` lists the options, and `python -m skills.expert_search --help` explains them.

## References

- [Implementation](expert_search.py)
- [Objective](../../config/expert_search/objective.md)
- [Shared ranking contracts](../ranking/SKILL.md)
- [Insight freshness](../standards_and_architecture/references/insights.md#selection-and-freshness)
