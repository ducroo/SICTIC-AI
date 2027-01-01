---
name: standards_and_architecture
description: The definitive source of truth for all coding conventions, environment constraints, and architecture layouts in the SICTIC-AI repository. Review this skill, and the topic files that it names for the affected code, before writing, modifying, or refactoring any Python code.
---

# Standards and Architecture

This skill defines repository technical contracts. Read this file before modifying
code, and the topic files below that match the change. A rule in a topic file is as
binding as one here.

| If you change or use | Also read |
|---|---|
| Rosters, person identity or matching, person profiles, LinkedIn | [people.md](references/people.md) |
| How reports are named, saved, selected or reused | [insights.md](references/insights.md) |
| Checklist audits, review agents or rankings | [assessments.md](references/assessments.md) |
| Dossier paths, storage, source files, ingestion, indexing or search | [datasets.md](references/datasets.md) |
| Model calls, prompts' output schemas, agents, external providers, document conversion, scheduling or retries | [infrastructure.md](references/infrastructure.md) |
| A skill's inputs, options, harness command, `--force-refresh` or bulk refresh | [skill-interface.md](references/skill-interface.md) |
| Where code belongs, the storage layout or a new skill's directory | [architecture.md](references/architecture.md) |

Read [the skill table](../skill_registry.py) only to add a skill or to change a
skill's inputs, prerequisites or bulk-refresh rules. To run skills, use `/help`.

Follow the repository-root [AGENTS.md](../../AGENTS.md) for scope,
approval, implementation review and verification procedures.

## Automatic checks

[tests/architecture](../../tests/architecture/test_code_standards.py) enforces these
rules on every pull request: `lib/` does not import `skills/`, provider libraries
stay in their owning modules, settings use `get_env_var`, logging uses
`get_logger`, private names stay in their module, core code does not exit the
process, and the bulk registry has no dependency cycle. It also stops the number
of handlers that swallow every exception from growing. Known violations are
recorded per file and may only decrease; raising a count or adding an exception
needs maintainer agreement. `ruff.toml` defines the lint rules.

## Environment and common conventions

- Execute Python through the `sictic-env` Conda environment, bootstrapped
  from `environment.yml` by `install.sh`.
- The installer adds the repository root through a `.pth` file, so
  `skills` and `lib` imports work from any CWD without `PYTHONPATH`.
- Python files and skill packages use lowercase snake_case names.
  Dataset names are lowercase.
- Functions instantiate single-use dependencies unless sharing persistent
  state such as a database connection pool. Preserve existing optional client
  and storage injection points for testing and caller-owned resources.

## Configuration, logging and errors

### Configuration and prompts

Use `load_repository_config(*sections)` for repository configuration
and `get_env_var` for environment settings.

Keep prompts, instructions and skill tuning parameters under `config/`.
Required configuration must fail clearly when absent; defaults belong
only to explicitly optional settings.

Use `config_cache_key` for effective configuration. Do not edit
compiled configuration caches directly.

### Logging and errors

Use `get_logger(__name__)` from `lib.infrastructure.logging`.
Do not configure separate handlers in skills. Bootstrap modules retain
their existing logging initialization to avoid import cycles.

Log internal progress and failures. Reserve console output for CLI
results and user-facing errors.

At infrastructure boundaries, use `InfrastructureError` with kind,
provider, operation and recoverability metadata. Chain the original
exception. Domain validation may use standard exceptions. A workflow that rejects
the caller's input before it starts raises `InputError`: the command line then exits
with code 2 and the API answers with HTTP 400.

Do not silently convert technical failures into missing evidence or
successful empty results. Preserve documented fallback behavior,
such as optional reranking fallback.

Core functions raise exceptions; they do not exit the process.
CLI wrappers use `lib.cli.run_command` for execution and error handling,
and `format_insights` for insight output. The existing Dealum batch CLI
implements its own per-startup error aggregation; this is a retained
implementation discrepancy, not a pattern for new wrappers.

## Skills and orchestration

### Public APIs and structure

Keep one canonical workflow per skill and minimize public entry points.

User-facing workflows belong under `skills/`; shared infrastructure
and domain primitives belong under `lib/`. Preserve established
ownership, including the shared ranking package under `skills/ranking`.

Skill packages use snake_case names and contain `SKILL.md`.
Executable workflows normally have `__init__.py`, a thin `__main__.py`
and their implementation. Instruction-only skills need no CLI;
operational tools and shared utilities retain their established APIs.
Follow the [skill directory structure](references/architecture.md#skill-directory-structure).

Name the primary workflow API after the skill. Put the startup or dossier
first where applicable. Name its parameters as on the command line: `--top-k`
is `top_k`. Older option spellings are aliases on the command line only; Python
has one name. Preserve existing defaults and return types.

Use the skill directory's snake_case name consistently in registry keys,
dependencies, configuration, InsightFile calls and hardcoded insight paths.
For example, `person_profile` remains `person_profile` in a filename; do not
convert its underscores to hyphens. Existing stored files are migrated separately.

Insight-producing APIs return `list[InsightFile]`, including cached
results. Explicit adapters may return domain objects while sharing
the same underlying workflow.

### Finished and failed runs

A run that finishes saves its result, and the latest version wins. A run that
fails saves nothing over the stored files, and never deletes any. This applies to
every skill, with or without a forced refresh. `batch_audit` does not save an audit
with a failed check. A forced refresh of a skill whose files depend on each other
holds them back with `save_when_finished` (`lib/insights/held.py`). If the process
stops while it saves them, the next run generates the missing ones again, also if
another ranked model has an older version.

### Composition and compatibility

A skill may call another skill's public API to compose a workflow.
Direct calls do not automatically execute registry dependencies.

Respect each dependency's contract: some generate or refresh artifacts;
others only read existing inputs. Do not turn a read-only dependency
into implicit discovery or generation.

When both registry execution and direct composition invoke a
dependency, use compatible settings and reuse its managed artifacts.
Do not create competing variants or repeated regeneration.

Keep prompts and configuration with their owning skill. A new option
or dependency must be checked against existing callers, freshness
behavior and possible concurrent writes.

### Verification

For new or changed skills, update the relevant harness coverage and
contract tests. Verify public return types, CLI argument handling,
dependency order, failure propagation and artifact reuse as applicable.

Preserve explicit distinctions between insight-producing, operational
and instruction-only skills; not every skill belongs in bulk refresh.
