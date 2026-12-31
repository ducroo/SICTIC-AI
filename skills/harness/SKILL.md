---
name: harness
description: Run SICTIC-AI workflows through slash commands in an interactive terminal or one-shot CLI. Use for invoking supported skills and inspecting command help.
---

# Harness

Dispatch supported slash commands to their existing Python workflows.

## Operations and effects

`execute_command(line)` accepts command text or a list of already-parsed tokens
and returns formatted output text. It raises `HarnessUsageError` when a command
is unknown or has invalid input, and its base class `HarnessError` when a skill fails. `dispatch_command(line)` does the same for
interactive use, but returns the failure as readable text. Commands
are built from the [skill table](../standards_and_architecture/references/skill-interface.md#skill-table),
which declares each skill's inputs and side effects. Individual skills own business logic.

Interactive mode needs terminal stdin. One-shot mode runs one command and closes
model sessions. `/help` lists routes; `/exit` ends interactive use.
A failed one-shot command writes its message to stderr and exits with code 1.
Exit code 0 means the command finished; a skill can still document limitations in
its output.

## Usage

Interactive:

```bash
conda run -n sictic-env --no-capture-output python -m skills.harness
```

One-shot:

```bash
conda run -n sictic-env python -m skills.harness /help
conda run -n sictic-env python -m skills.harness /team_profile "Example Startup"
conda run -n sictic-env python -m skills.harness -- /advocates "Example Event" --description "Panel on startup financing"
conda run -n sictic-env python -m skills.harness '/advocates "Example Event" --description "Panel on startup financing"'
```

Ordinary shell quoting preserves multiword arguments. Put `--` before the slash
command when passing skill options separately, so the outer CLI does not consume
them. A whole quoted command remains supported; retain inner double quotes around
its multiword values. Interactive command text uses the same inner quoting.

Parameter names follow the shared [CLI naming rules](../standards_and_architecture/references/skill-interface.md#cli-and-harness);
`/help` shows the current names, and older spellings keep working. Positional selectors:
single-startup commands use `startup`, while `/submission_ready` takes `startups`.

Skills reuse a stored report while its sources and configuration are unchanged.
Add `--force-refresh` to generate it again, which makes new model calls. It
regenerates only the skill in the command, not its prerequisites, and keeps
manual files. `/help` shows which commands take it.

## References

- [Dispatcher and command registry](harness.py)
- [CLI and interactive handling](__main__.py)
- [CLI contracts](../standards_and_architecture/references/skill-interface.md#cli-and-harness)
