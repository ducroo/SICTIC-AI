---
name: potential_investors
description: Rank SICTIC members as potential investors for a startup using its profile and stored person profiles, considering professional fit, risk appetite and investment experience.
---

# Potential investors

Match a startup to members whose experience and investment interests fit.

## Inputs and outputs

The async `potential_investors(startup, include=None, exclude=None,
top_k=16)` returns one Markdown ranking in
`list[InsightFile]`. Optional person filters accept names, emails or LinkedIn
IDs using the [shared ranking selection rules](../ranking/SKILL.md).

Save through `InsightFile` in the startup's insights directory as
`potential_investors-<startup>-<model>.md`.

## Workflow and dependencies

Resolve the dossier through `ensure_startup_dataset`. Preserve a manual ranking
override before preparing dependencies. Otherwise request the normal
`startup_profile`, insert its content into the configured potential-investor
objective, and rank stored `person_profile` insights from `sictic-members`.
The objective considers professional fit, executive experience, risk appetite
and investment track record.

Direct calls require an existing member roster and person profiles; they do
not discover or refresh members. Bulk refresh registers `startup_profile` and
`person_profile` prerequisites; their execution follows registry scope.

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
conda run -n sictic-env python -m skills.harness '/potential_investors "<STARTUP_NAME>"'
conda run -n sictic-env python -m skills.harness -- /potential_investors "<STARTUP_NAME>" --exclude "Jane Doe,John Doe" --top-k 8
conda run -n sictic-env python -m skills.potential_investors --startup "<STARTUP_NAME>" --top-k 8
```

The harness and the direct CLI accept the same comma-separated `--include` and
`--exclude`, and `--top-k` (default 16). The harness takes the startup by
position and the direct CLI as `--startup`.

## References

- [Skill table: inputs, summary and prerequisites](../skill_registry.py)
- [Implementation](potential_investors.py)
- [Objective](../../config/potential_investors/objective.md)
- [Shared ranking contracts](../ranking/SKILL.md)
- [Insight freshness](../standards_and_architecture/references/insights.md#selection-and-freshness)
