# Checklist audits and ranking

## Checklist audits

Use `lib.batch_audit.batch_audit` for structured checklist assessment. Domain
questions, statuses, evidence restrictions and synthesis rules belong in the
owning skill's configuration.

`parse_checklist` accepts one H1 title, H2 chapters and H3 checks with self-contained
descriptions and optional terminal `**Keywords:**`. Generated numbers are
positional. Titles and original IDs remain in audit JSON; descriptions drive
per-check prompts and retrieval.

Callers supply explicit instructions and an object response schema with named
`properties` (including nested schemas when needed). The schema defines
assessment fields, required values and scoring constraints; the prompt defines
the rubric and missing-evidence policy. `generate_json` owns generation validation
and correction retries; the audit engine does not duplicate those checks.
Successful retrieval with no hits still permits assessment from supplied context; missing evidence
and technical errors remain distinct. Use shared generation and validation.

The API returns one canonical JSON `InsightFile` per checklist. Version 2 stores
the response schema and nests each assessment under `result`, alongside the
engine-owned check number, name and `error`. If a check fails technically, the run
raises and the audit is not saved; no domain status is synthesized. Run several
audits with `finish_audits`, so that the successful ones are saved, unless a forced
refresh holds them back. Older files can
contain checks with a null result and an error. Old audit formats
are unsupported and require regeneration or replacement. Use
`validate_audit_document(..., require_complete=True)` before final output, and
`json_to_markdown_table` for tables whose columns follow schema properties and
titles. `ranked_checks_to_markdown_table` lists successful checks from several
audits in one such table, sorted by a numeric result field such as an
importance score and limited by a minimum value and a count. The full stored
audit is checked by the same `validate_json_schema` helper used by generation, using the envelope schema in `config/batch_audit/`
and the embedded assessment schema. Reuse and final output require null errors
through that schema; there is no separate error-scanning validator. Generated
results are not revalidated before saving. Structural
validation does not establish expected checklist coverage or citation accuracy. Synthesis belongs to the caller.

Callers may supply an `evidence` prefix and set `retrieve=False` to assess
only that evidence with shared `generate_json`. Default retrieval is unchanged.
Non-default evidence/retrieval settings participate in freshness. Different
applicants use distinct checklist H1 titles; the criteria body can be shared.

Audit reuse is per checklist; technical-error artifacts are ineligible.
The engine does not synchronize on a cache hit. Callers that require current
index state synchronize before lookup and document their additional dependencies.

### Checklist audits by an agent

`lib.batch_audit.agent_review` is the agent form of batch audit: an agent
reads the documents and records each check through tools, instead of one
model call per check. A skill subclasses `ChecklistReview` with its audit
skill name and, if it has one, its final step (for example a proposed
action), and builds its agent from the shared `document_tools` and
`checklist_tools` (`get_checklist`, `record_check`, `recorded_checks`) and its
own final tool; `run_agent` and `run_checklist_review` run it and check that
it finished. `ChecklistReview`:

- validates each result against the skill's audit result schema and rejects
  unknown check numbers;
- records the results of a complete, valid manual audit
  (`batch_audit/<skill>-<checklist>-manual.json`) with the checklist's check
  numbers before the run; the agent cannot change them. Callers add
  `manual_audit_digests` to their cache key, so a new or changed manual audit
  runs the agent again;
- withdraws a submitted final step when a check changes after it;
- saves the agent's audits in the batch_audit format and identity, and
  returns the manual audit for a checklist that has one.

The agents of `dd_checks` and `submission_ready` use it.

## Ranking workflows

Use the existing `skills.ranking` engine to compare stored profiles directly.
`ranking_top_k` selects ranked IDs, or `ranking_strikes` for `expert_search`;
`ranking_rationale` adds explanations while preserving identity and order.
`rank_person_rows` supplies structured results; `ranking_persons` supplies the
common Markdown table.

Resolve people through the existing roster and select stored insights through
shared readers. Person ranking currently requires LinkedIn IDs; output contact
metadata comes from canonical `Person` objects. The engine does not discover
people, refresh profiles, copy insights or index documents.

Keep domain objectives in their owning skill's configuration. Each workflow
documents its eligibility, prerequisites, cache dependencies, artifact identity
and failure behavior. Ranking orders supplied candidates; it does not enforce
domain exclusions. Reuse shared generation, validation and insight lifecycle
APIs. See the [ranking skill](../../ranking/SKILL.md) for batching, ID recovery and
output adapters; keep those details there.
