---
name: submission_ready
description: Screen named Dealum applications at any stage, or automatically select Application and Under review submissions, for completeness and initial eligibility.
---

# Submission ready

Produce an Ops screening report and proposed action for human review.

## Inputs and outputs

The async `submission_ready(startups=None)` accepts startup names or codes.
Omission processes Application and Under review applications. Explicit names or
codes run at any stage, including an unknown stage. On success, return a flat
`list[InsightFile]`: checklist then response
for each startup. Canonical JSON audits remain internal; final Markdown artifacts
are timestamped.

## Engines

`engine` in `config/submission_ready/settings.json` selects who screens an
application:

- `agent` (default): an agent with the OpenAI Agents SDK reads the
  application, assesses every check and proposes the action. Its tools reach
  only the selected application's `dealum/YYYY-MM-DD/` folder, so the
  restriction to the application is a source filter, not only an
  instruction. A benchmark on three startups found no clear difference in
  quality from the pipeline, at about half the cost and with more consistent
  results between runs; see the
  [benchmark review](../../docs/reviews/submission-ready-agent-benchmark-2026-12-18.md).
- `pipeline`: the checklist audit through batch audit, with retrieval and one
  model call per check, and a separate model call for the proposed action.
  It stays as a fallback until the agent has run in production for a few
  weeks.

Both engines use the same checklist, policy, schemas, allowed actions and
business review, and save the same files: the audit as
`batch_audit/submission_ready-<checklist>-<model>.json`, and the checklist
report and the response of each run. So
[application_feedback](../application_feedback/SKILL.md) works the same with
both.

## Workflow and dependencies

Automatic batches select only Application and Under review. Named requests
ignore the stage filter and force a Dealum import;
automatic batches apply the six-hour per-startup gate and run sequentially.
Within bulk refresh, reuse that run's application snapshot and successful import
instead of acquiring the same submission twice. Standalone named calls still import.
Import preserves the prior snapshot until attachments have downloaded.
Synchronize before the checklist audit. No profile skill is a registry prerequisite.
Bulk refresh defaults to this skill for Application and Under Review;
at both stages, it is followed by per-startup feedback drafting and reviewer delivery through
[application_feedback](../application_feedback/SKILL.md).

Use `config/submission_ready/` for policy, questions, statuses and proposed actions.
In the pipeline, the prompt restricts evidence to the selected application's `dealum/YYYY-MM-DD/`
folder, using its `createDate` through the importer's shared date helper. Other
documents, including earlier applications, must not fill gaps or establish
inconsistencies. The resolved folder participates in the audit's instruction
cache key. Retrieval itself searches
the whole startup dossier. This is the accepted prompt-based restriction, not a
source filter. Business attractiveness and jury assessment are outside the task.

The pipeline runs the checklist through [batch audit](../standards_and_architecture/references/assessments.md#checklist-audits),
render its table, and generate a schema-validated action allowed for the current
stage. Missing or ambiguous evidence is Unclear; technical errors are failures.

The response separates **Eligibility concerns** from **Missing or inconsistent
information**. Confirmed wrong geography is an eligibility concern; missing or
ambiguous evidence is not confirmed ineligibility. The proposed-action field
remains limited to progression or sending concerns for Application and Under review.
At other or unknown stages, the schema permits only `Assessment only`: report
findings without recommending a stage transition or outreach.
The skill does not propose an additional rejection action. Consolidate duplicate
concerns and do not block progression solely for missing optional routing details.
The concerns become the feedback to the startup, so each one names what was
found and where (the document and its page or slide, or the application-form
answer in plain words), the SICTIC criterion behind it, and what to upload,
correct or confirm.

Audit reuse follows indexed revisions and configuration. A stage-only change can
reuse the audit and create a new response; unrelated indexed changes can invalidate
it. Timestamped output reuse uses exact-model `is_reusable()`, with stage and
audit content in its key, rather than manual-first output selection.

Naming a startup imports its application again but still reuses the analysis of
unchanged documents. `--force-refresh` repeats the audit and the response, with
either engine, and saves them in a new run folder. Without startup names it does
so for every application in scope. A manual audit still wins.

The skill supplies `audit_response_schema.json` to the engine. Assessment fields
and status values are schema-defined; results are nested under `result` in the
version-2 audit artifact. A technical error in a check stops the run, and the
audit is not saved.

The action schema enforces stage-specific actions and nonblank rationales.
The business reviewer trims text, drops blank concerns, and checks that sending
concerns has at least one concern. Eight concerns is prompt guidance only;
neither the schema nor the reviewer imposes a count limit.
Rendering consumes the accepted result without repeating those checks.

### Agent

After synchronization, the agent's result is reused while the configuration,
the stage, the application folder, a manual audit and the indexed dossier
revision are unchanged; a stage change runs the agent again. Otherwise one agent runs with
the configured model through LiteLLM, following `agent_instructions.md`, with
the limits under `agent` in `settings.json`. Its tools are the shared document
tools `list_documents`, `read_document` and `search_text` on the application's
folder, and `get_checklist`, `record_check`, `recorded_checks` and
`submit_proposed_action`. `record_check` validates each result against
`audit_response_schema.json` and rejects unknown check numbers.
`submit_proposed_action` needs every check recorded and validates the action
against the stage's allowed actions and the business review of the pipeline.
When a check changes after the action was submitted, the action is withdrawn
and the agent has to submit it again. When the agent does not finish, it is
asked once more; if checks or the action are still missing, the run raises
and saves nothing.

A manual audit, `batch_audit/submission_ready-<checklist>-manual.json`, takes
precedence as in the pipeline: its results are recorded before the run, the
agent cannot change them and only proposes the action, and the report uses the
manual audit. It counts only when it is complete and has the checklist's check
numbers. Adding or changing it runs the agent again. The review state and the
checklist tools are the shared agent form of batch audit, see
[the standards](../standards_and_architecture/references/assessments.md#checklist-audits).

## Side effects and failure behavior

Import Dealum data, synchronize, call models and save artifacts. The agent
sends the application's documents to the configured model provider; SDK
tracing is disabled, and its model calls wait for the shared scheduler. Do not send
messages or change Dealum stages; humans decide on the proposed action.
[application_feedback](../application_feedback/SKILL.md) calls this skill
for a startup and uses the returned response, so audit selection and freshness
stay here. It reads the action and the two concern lists back with
`proposed_action(report)` and `stated_concerns(report)`, and emails the screener
the decision, with a draft reply for applications with concerns.

Continue after individual startup failures. Successful artifacts and diagnostic
failure reports can remain saved, but any failure raises after processing;
failure reports are not appended to a returned partial-success list.

Known limitations: discovery/import/sync have a local three-attempt retry covering
all exceptions, including permanent failures. Other steps do not share that retry,
despite the broad failure wording. An “Older usable result” notice identifies
stored files without proving a complete, fresh prior run.

## Usage

```bash
conda run -n sictic-env python -m skills.harness /submission_ready
conda run -n sictic-env python -m skills.harness '/submission_ready "<STARTUP>"'
```

The direct CLI accepts repeated `--startups` options; `--startup` remains an alias.
The harness accepts multiple positional `startups` separated by spaces.

## References

- [Implementation](submission_ready.py), [agent](agent.py), [agent wiring](agent_runner.py)
- [Policy and configuration](../../config/submission_ready/)
- [Shared audit contract](../standards_and_architecture/references/assessments.md#checklist-audits)
