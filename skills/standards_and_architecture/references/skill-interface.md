# Skill table, options and bulk refresh

## Skill table

`SKILL_REGISTRY` in `skills/skill_registry.py` is the central table of skills;
every skill has an entry. Write each fact about a skill once, and add a property
only when code reads it. Prompts and settings stay in `config/`, instructions in
`SKILL.md`. `SkillSpec` in `skills/skill_spec.py` documents the properties.

- `func` and `render` name functions as text. Do not import workflows in the
  table: the harness and every CLI read it at start-up.
- `inputs` declares the workflow's parameters, under the same names. The harness command is built from
  them, and so is the direct CLI unless it needs subcommands, a batch mode or its
  own exit codes. Do not parse those inputs or repeat the summary elsewhere.
- `side_effects` states what the skill does outside the repository's storage and
  index beyond reading and model calls, such as sending email or ordering
  profiles. It is shown in the harness help and the CLI help.
- `harness=False` keeps a skill with inputs out of the harness and so out of the
  hosted review site.
- `bulk_refresh=False` keeps a skill out of every bulk refresh: `all` and stage
  defaults skip it, and naming it is an error.

Tests compare the entries with the skill directories and with the signatures and
defaults of the workflows, and fail when a parameter and its option have different
names. `/config`, `/sync` and `/dataset_chat` are written by
hand in `skills/harness/harness.py`; the options of `startup_website_import` are
declared in its own CLI.

## Forced refresh

A skill that saves a generated report and reuses it takes `force_refresh` in its
workflow and `--force-refresh` in its CLI and harness command. The option
generates the report again although the stored one is current:

- It covers the skill's own files, including its intermediates and `batch_audit`
  checklists. Do not pass it to prerequisite skills; they reuse their results.
- Manual files still win and are never changed.
- Skills that always generate, imports, skills that send email and maintenance
  tools do not take it.

`--fresh` remains an older option spelling for `captable_build` and `cla_review`.

## CLI and harness

Everything about one startup, community or other subject is its dossier. A dossier
contains datasets (source files, in `datasets/`) and insights (generated reports,
in `insights/`). Skills work on dossiers, so user-facing text says "dossier" unless
it means the source files.

Name user-facing parameters by subject: `startup` for startup-specific workflows
and `dossier` for workflows supporting any dossier. Use singular names for
one input and plural names for selectors accepting multiple inputs, even when
only one is supplied (`--startup` versus `--startups`). Use role prefixes only to
distinguish inputs, such as `--source-dossiers` and `--target-dossier` when both
are present.

These options mean the same in every skill:

| Option | Meaning |
|---|---|
| `--dossier`, `-d` | The dossier the skill works on (`--dossiers` for several) |
| `--startup`, `-s` | The startup the skill works on (`--startups` for several) |
| `--include`, `-i` | The people to select, comma-separated, or `all` |
| `--exclude`, `-x` | The people to leave out |
| `--top-k`, `-k` | The number of results of a ranking |
| `--force-refresh` | Generate a current report again |

Startup skills that accepted `--dataset`/`-d` keep them as older spellings. In
`bulk_refresh`, `--exclude` names dossiers. Where selecting everyone can cost
money, such as in `person_profile`, omitting `--include` is an error (`explicit`).

Use the same names for the same subject and cardinality across skills, direct
CLIs and the harness. Option names use lowercase hyphen-separated words without
redundant `-name` suffixes; positional labels follow the same subject/cardinality
rules. Existing positional syntax and list parsing remain supported. Older option
spellings remain compatibility aliases; document and prefer canonical names.
The workflow functions use the same names, see [Public APIs and structure](../SKILL.md#public-apis-and-structure). Shared
functions in `lib/` and script-internal helpers keep `dataset_name`.

Keep Typer entry points in `__main__.py`, built with `build_cli` where the
skill table declares the inputs. They parse and validate arguments, call the
public API and format results; business logic belongs in the implementation.

Use `lib.cli.run_command` and `format_insights` where applicable.
Programmatic callers import the public API rather than invoking a CLI.

Slash-command exposure belongs to `skills.harness`. Code that must detect failures
calls its `execute_command`, which raises `HarnessError`
(`HarnessUsageError` for invalid input); `dispatch_command` returns
failures as text for interactive use. One-shot commands exit with code 1 on failure.
Document supported commands in the skill's Usage section.
`/help` and `--help` show the inputs, defaults and older spellings, so `SKILL.md`
gives an example command and only what they do not say. They do not show
bulk-refresh prerequisites: name those and link the registry once.
Harness registration does not imply bulk_refresh registration.

## Bulk-refresh registry

Register batch workflows in the [skill table](#skill-table) with their
callable, supported domains and prerequisite skill keys.
The registry also owns `mandatory_stages` for default per-dataset selection.
`excluded_mandatory_stages` suppresses defaults at selected stages without
affecting explicit skill selection or prerequisite expansion.
Selected `prepares_sources` jobs run before insight jobs for the same dataset;
this ordering does not add required dependencies or propagate failure skips.
These acquisition jobs are not implicitly added to explicit skill selections.

Bulk callables must support invocation with the dataset as their
single positional argument. The scheduler awaits async callables and runs
synchronous callables in worker threads. A skill may resolve an optional input
through its documented shared evidence helpers, as website import does for URLs.
Other required inputs must not be hidden
behind invented defaults just to make a skill batch-compatible.

Dependencies must reference registered skills and form an acyclic
graph. Let bulk_refresh expand dependencies and schedule eligible work;
do not reproduce its dependency graph inside individual skills.

A failed prerequisite causes dependent work to be skipped while
unrelated work can continue. Cross-domain dependencies apply to
matching prerequisite nodes within the selected dataset scope;
they do not automatically select additional datasets.
