---
name: advocates
description: Rank SICTIC members to represent the organization at an event using its description and stored person profiles. Use for panels, pitch events and presentations.
---

# Advocates

Find members whose experience fits an event's representation needs.

## Inputs and outputs

Returns one Markdown ranking. The person filters accept names, emails or LinkedIn
IDs using the [shared ranking selection rules](../ranking/SKILL.md).

Save through `InsightFile` under the `sictic-members` insights directory at
`advocates/<event-slug>-<model>.md`.

## Workflow and dependencies

Insert the event description into the configured advocates objective and rank
stored `person_profile` insights from `sictic-members`. The objective looks
for senior people with an investment track record, specific knowledge of the
event's topic and evidence that they are convincing in public. Without a specific
topic in the description, startups and angel investing are the topic.
An existing member roster and eligible person profiles are prerequisites.

Recompute on every invocation; this workflow does not select a cached or manual
output. Its configuration key records the objective, shared ranking and
structured_output configuration, event description and runtime filters/limit.
It is available through the harness, but not bulk refresh: an event name and
description are required.

## Side effects and failure behavior

Read existing people and profiles, call the shared ranking engine, and save
the completed report. There is no discovery, profile generation, ingestion or
outreach. Input and generation failures propagate without saving a new ranking.
Repeated invocations can replace the same event/model report.

## Usage

```bash
conda run -n sictic-env python -m skills.harness '/advocates "<EVENT_NAME>" --description "<EVENT_DESCRIPTION>"'
```

`/help` lists the options, and `python -m skills.advocates --help` explains them.

## References

- [Implementation](advocates.py)
- [Objective](../../config/advocates/objective.md)
- [Shared ranking contracts](../ranking/SKILL.md)
