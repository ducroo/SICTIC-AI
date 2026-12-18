---
name: comparison_benchmarks
description: Compare two versions of a skill's output for any task, for example two due-diligence or valuation methods, against a ground truth that the coding agent writes itself from local startups, within a usage budget the developer agrees to. Use to show whether a change makes a skill better or worse.
---

# Comparison benchmarks

A benchmark shows which of two versions of a skill comes closer to a ground
truth. A version is one state of the code and configuration, for example
`main` and a branch, the same code with a different setting, or one of two
skills with different names in the same checkout. The benchmark
works the same way for every task, such as a due diligence or a valuation;
only the task brief is specific to a task.

The coding agent:

1. makes notes of each startup's files, once, for all tasks;
2. writes a ground truth for each task and startup, once: the points an expert
   result contains, with rules for when an output counts as having found them;
3. runs both versions several times on the same startups;
4. scores each output against the ground truth without knowing its version,
   and compares the decision parts of both versions side by side;
5. decides from the scores whether one version is better.

The notes and the ground truths are the expensive part. They are reused, so a
later benchmark only runs the versions and scores their outputs.

## Terms

- **Task:** what the benchmarked skills produce, for example a due diligence
  or a valuation.
- **Task brief:** `references/tasks/<task>.md`. It describes the expert result
  of the task and defines the terms below for it.
- **Inputs:** the startup's files that the task uses.
- **Point:** one thing an expert result contains and an output can contain or
  miss, for example one finding of a due diligence or one assumption of a
  valuation.
- **Scored parts:** the parts of an output that are scored in full, for example
  a summary. The rest of the output is only searched.
- **Decision part:** the short part of an output that a reader uses for the
  decision, for example the priorities. The decision parts of both versions
  are compared side by side.
- **Next step:** what an output tells the reader to do about a point, for
  example a question for the founders. The task brief says which types of
  points need one.
- **Strong model:** the strongest model the coding agent offers. **Cheaper
  model:** a cheaper model of the same coding agent, for example Sonnet in
  Claude Code when the strong model is Opus.

## Rules

### Who does the work

- The coding agent makes the notes, writes the ground truth and scores the
  outputs itself, in its own sessions and sub-agents. It doesn't write scripts
  that call a model, and it doesn't use SICTIC-AI skills, prompts,
  configuration or agents for these steps. Simple scripts that handle files or
  add up scores are fine.
- The two versions run as they normally do, including their own model calls.
  They are what the benchmark measures.
- Each step uses this model. Every file a step writes records its model and
  reasoning setting.

| Step | Model | Reasoning setting |
|---|---|---|
| Notes | cheaper | normal |
| Ground truth | strong | as the developer chooses after the estimate |
| Check of the scorer | strong and cheaper | normal |
| Scoring | cheaper, or strong if the check fails | normal |
| Side-by-side read | strong | normal |

### Usage budget

The coding agent's usage is limited, and reading one large data room can use
up a day of it.

1. **Estimate before each step** that uses the coding agent's model and tell
   the developer. Start only after they agree. Rough rules, with one token for
   about four characters:
   - notes: the converted text to read, plus a third;
   - ground truth of one startup: three to five times the notes, more with a
     high reasoning setting;
   - scoring one output: four to six times the ground truth and the scored
     parts together;
   - side-by-side read of the pairs of one startup: three to four times the
     ground truth and all decision parts together.
2. **Measure the first sub-agent of each kind** before starting the others. In
   Claude Code, a finished sub-agent reports its tokens. If it used much more
   than estimated, stop and tell the developer.
3. **Run sub-agents one or two at a time.** Many at once use the same total, but
   reach the usage limit within an hour, before anyone can stop them.
4. **Give each step a fresh sub-agent or session** that gets only the files it
   needs and the path of its instructions in `references/`. The main session
   only coordinates and stays small. `plan.md` keeps the status, so the work
   can continue in a new session on another day.
5. **Stay within the budget the developer sets.** If an estimate is too high,
   use smaller startups or fewer of them, fewer runs, or smaller scored parts.
   Fewer than two startups or two runs per version can't show a difference.
6. **Record** the estimate and the measured usage of each step in `plan.md`.

### Confidentiality

The data of the benchmark startups is confidential.

- Keep every benchmark file in the benchmark folder
  `$LOCAL_STORAGE_PATH/benchmarks/`. It is outside the repository and outside
  `storage/`, the folder that [rclone-sync](../../rclone-sync/README.md) can
  synchronize with Google Drive. The startups' own files are in `storage/`, so
  don't synchronize a storage that holds benchmark startups.
- Never write startup names, quotes, figures or single words from the
  startups' files into the repository, commits, pull requests, issues or
  comments. A summary for others calls the startups "Startup 1",
  "Startup 2" and so on, and contains only scores and counts.
- The coding agent sends what it reads to its model provider. Use only a
  coding agent whose provider the developer may give this data to.
- Don't search the web for the startups or their people. It would send their
  names out, and the ground truth should use the same sources as the versions.

## Setup

1. The developer chooses the benchmark startups, five for a start, and puts
   each one's files below
   `$LOCAL_STORAGE_PATH/storage/startups/<slug>/datasets/`, for example in
   `datasets/data-room/`, as for any startup. `<slug>` is the startup's name in
   lowercase, with hyphens instead of spaces.
2. The developer lists the slugs in `$LOCAL_STORAGE_PATH/benchmarks/startups.txt`,
   one per line.
3. The coding agent needs read access to `$LOCAL_STORAGE_PATH`. In Claude Code,
   the developer adds it with `/add-dir`. If a read is blocked, ask the
   developer; don't get around it with other tools.
4. To find the storage folders, read only their lines of `.env`, for example
   with `grep -E '^LOCAL_(STORAGE|DATA)_PATH=' .env`. Never show the whole
   `.env`: it holds API keys.
5. If the versions use a startup's Dealum data, import it now, so the notes see
   the same files. Then convert the documents, which can take an hour for a
   large data room with scanned PDFs:

```bash
conda run -n sictic-env python -m skills.harness '/dealum_import "<name or Dealum code>"'
conda run -n sictic-env python -m skills.harness '/sync "<slug>"'
```

## Folders

All paths are relative to `$LOCAL_STORAGE_PATH/benchmarks/`:

| Path | Content |
|---|---|
| `startups.txt` | The benchmark startups, one slug per line. |
| `notes/<slug>/` | `inventory.txt`, `files.txt`, `parts/` and `notes.md` of one startup. Shared by all tasks. |
| `ground-truth/<task>/<slug>/` | `ground-truth.md` and `checked-claims.md` of one startup. |
| `ground-truth/<task>/scorer-check.md` | The check of the scorer for this task. |
| `<date>-<task>-<name>/` | One benchmark, for example `2026-12-14-due-diligence-agent-vs-pipeline/`. |
| ↳ `plan.md` | Versions, commands, scored parts, startups, runs, usage and status. |
| ↳ `worktrees/<label>/` | The git worktree of a version, if it needs one; removed at the end. |
| ↳ `backup/<slug>/insights/` | The startup's `insights/` folder before the benchmark. |
| ↳ `baseline/<slug>/insights/` | The same without the benchmarked outputs; every run starts from it. |
| ↳ `runs/<label>/<n>/<slug>/` | What run `<n>` of a version wrote, and its log. |
| ↳ `key.md` | Which run each anonymous output belongs to, and which version is X and Y in each pair. |
| ↳ `outputs/<id>/` | The anonymous copy of one run's outputs, for the scorer. |
| ↳ `scores/<id>.md` | The score of one output. |
| ↳ `side-by-side/<slug>-pair-<i>/X/`, `Y/` | The anonymous decision parts of one pair. |
| ↳ `side-by-side/<slug>-pair-<i>.md` | The side-by-side read of that pair. |
| ↳ `result.md` | The result of the benchmark. |

## 1. Task brief

The task brief describes what an expert result of the task contains. The notes
don't use it; the ground truth, the scorer and the side-by-side read do. It has
these sections:

- **Purpose** and **role** of the expert;
- **Inputs:** which of the startup's files the task uses;
- **Points:** what one point is, its types, and what high, medium and low
  importance mean for this task;
- **Decision part** and **scored parts:** described by their content, for
  example "the priorities", not by a file name or heading of one
  implementation; `plan.md` names where each version's output has them;
- **Next steps:** which types of points need a next step, and what a next step
  is for this task;
- further sections the ground truth should contain, for example the questions
  for the founders.

Existing briefs:

- due diligence: [references/tasks/due-diligence.md](references/tasks/due-diligence.md);
- application feedback, the screening of an application:
  [references/tasks/application-feedback.md](references/tasks/application-feedback.md);
- deep-dive invitation:
  [references/tasks/deep-dive-invitation.md](references/tasks/deep-dive-invitation.md).

For another task, first write a brief with the developer, in the same form.
Base it on the purpose of the task, not on the prompts or configuration of the
skill. A brief contains no startup data.

A brief describes the task, not a skill, so it changes only when the purpose
of the task changes, not with each change of a skill. Each ground truth
records the commit of its brief and is reused only while the brief is
unchanged (see [Reuse](#8-reuse)).

## 2. Notes

The notes record what each of the startup's files says, document by document.
They are shared by all tasks and reused as long as the startup's files match
`inventory.txt`. When they don't, rename the startup's notes folder and its
ground-truth folders to `<slug>-<date they were made>` and start again.

### Inventory and file list

In `notes/<slug>/`, list every file below the startup's `datasets/` folder
with its size and SHA-256 checksum, sorted by path, in `inventory.txt`:

```bash
python3 -c '
import hashlib, os, sys
root = sys.argv[1]
for folder, _, names in sorted(os.walk(root)):
    for name in sorted(names):
        if name == ".DS_Store":
            continue
        path = os.path.join(folder, name)
        digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        print(os.path.relpath(path, root), os.path.getsize(path), digest, sep="\t")
' "$LOCAL_STORAGE_PATH/storage/startups/<slug>/datasets" > inventory.txt
```

Then write `files.txt`: each file with its PDF pages, the characters of its
converted text, and a hint for the reader:

```bash
conda run -n sictic-env python -c '
import os, sys
import pypdfium2
root, converted_root = sys.argv[1], sys.argv[2]
for folder, _, names in sorted(os.walk(root)):
    for name in sorted(names):
        if name == ".DS_Store":
            continue
        path = os.path.join(folder, name)
        relative = os.path.relpath(path, root)
        pages = 0
        if name.lower().endswith(".pdf"):
            try:
                pages = len(pypdfium2.PdfDocument(path))
            except Exception:
                pass
        converted = os.path.join(converted_root, relative + ".md")
        characters = len(open(converted, errors="replace").read()) if os.path.exists(converted) else -1
        if characters < 0:
            hint = "no converted text: read the original"
        elif pages and characters / pages < 400:
            hint = "little text, maybe scanned: read the original"
        else:
            hint = "converted text"
        print(relative, pages, characters, hint, sep="\t")
' "$LOCAL_STORAGE_PATH/storage/startups/<slug>/datasets" \
  "$LOCAL_DATA_PATH/docling_data/datasets2md/startups/<slug>/datasets" > files.txt
```

Tell the developer the converted text of each startup's inputs in characters
and the estimated usage, and let them choose the startups.

### Reading

- Read only the task's inputs. A later task with other inputs adds reading
  parts for the files not read yet.
- Split the files to read into parts of at most about 400,000 characters of
  converted text, keeping a folder together where possible. Write each part's
  lines of `files.txt` into `parts/<part>-files.txt`.
- One fresh sub-agent with the cheaper model reads each part, following
  [references/reading.md](references/reading.md), and writes
  `parts/<part>.md`. Give it the paths of the startup's `datasets/` folder, its
  converted text, the part's file list, the notes file and `parts/extracted/`
  for archives. If a reader stops before the end, a new one continues the same
  notes file.
- When every part ends with `STATUS: complete`, join the parts into `notes.md`,
  with a header that names the readers' models.

## 3. Ground truth

Write the ground truth of each startup before any version runs, in
`ground-truth/<task>/<slug>/`. One fresh sub-agent or new session with the
strong model writes it, following
[references/ground-truth.md](references/ground-truth.md). Measure the usage of
the first startup before writing the next.

Commit a new or changed task brief first, and give the writer its commit,
from `git log -1 --format=%h -- skills/comparison_benchmarks/references/tasks/<task>.md`.

The ground truth must not depend on SICTIC-AI's implementation. Its writer
doesn't read `config/`, `lib/`, other skills, any `insights/` folder or the
outputs of earlier benchmarks, and doesn't run any skill or the harness.

The developer reads the ground truth, corrects it and then sets
`reviewed: yes` and `reviewed_on: <date>`. Run the benchmark only after the
review. If the developer wants to go ahead without it, the result says so.

When the developer later changes the ground truth, for example by adding a
correct claim that the scoring found, set `changed_on: <date>`. Scores made
against the earlier state are then scored again from the stored outputs,
without new runs.

## 4. Benchmark plan

Write `plan.md` and have the developer confirm it:

- **Versions:** for each one, a short label (`a`, `b`), its skill, where it
  runs (the current checkout, or a worktree of a git ref), any local
  configuration change and what it stands for.
- **Task brief:** the developer confirms that the brief still describes the
  purpose of the benchmarked skills. If it doesn't, change the brief first and
  write the task's ground truths again.
- **Commands** that produce the output, for example `/dd_checks` and then
  `/dd_priorities`.
- **Outputs:** the files the commands return, and for each version where its
  output has the scored parts and the decision part of the task brief.
- **Startups** (at least two) and **runs**: two per version; a third only
  where the result needs it (see [Result](#7-result)).
- **Reused runs** from an earlier benchmark, if any (see [Reuse](#8-reuse)).
- **Usage:** the estimate of each step, and later the measured usage.
- **Cost of the versions:** after the first run of each version, estimate the
  cost of all runs from the run's log or the provider's usage page, and ask the
  developer before continuing.

## 5. Running the versions

### Where each version runs

- **Both versions in the current checkout,** as two skills with different
  names, for example `application_feedback` and
  `application_feedback_agentic`: run both from the repository root, and don't
  change the checkout during the benchmark. A skill that reads the output of a
  benchmarked skill, for example `dd_priorities` reading `dd_checks`, reads
  only the output of that one name; if the commands include such a skill, each
  version needs its own. The checkout keeps its `DEALUM_API_KEY`, so a command
  that imports from Dealum can change the startup's files; the check after all
  runs shows it.
- **Otherwise,** for example to compare a branch with `main`, a change in
  shared code, or the same skill with a different setting: run each version
  from its own git worktree, so both stay unchanged during the benchmark.

To make a worktree, from the repository root, with `$BENCH` set to the
benchmark folder:

```bash
git worktree add --detach "$BENCH/worktrees/a" <git-ref-of-version-a>
cp .env "$BENCH/worktrees/a/.env"
sed -i.bak \
  -e "s|^REPO_PATH=.*|REPO_PATH=$BENCH/worktrees/a|" \
  -e 's|^DEALUM_API_KEY=.*|DEALUM_API_KEY=|' \
  "$BENCH/worktrees/a/.env" && rm "$BENCH/worktrees/a/.env.bak"
```

- Configuration is read from `REPO_PATH`, and `.env` is loaded from the code's
  own folder and overrides variables set in the shell. So each worktree needs
  its own `.env` with its own `REPO_PATH`.
- The empty `DEALUM_API_KEY` stops Dealum imports, so the startups' files stay
  the same during the benchmark.
- Make a version's configuration change in its worktree only.
- Check that each run uses its version's configuration: write the setting
  that differs between the versions into the run's log, for example with
  `python -c "from lib.infrastructure.configuration import load_repository_config; print(load_repository_config()['<skill>']['settings'])"`.
- Run each command from the worktree's root. With `python -m`, the current
  folder comes first, so the worktree's code runs, and its logs go to the
  worktree's `logs/` folder.

### Same starting state for every run

Skills reuse their saved outputs, so a run must not find the outputs of an
earlier run. For each startup, with `$INSIGHTS` set to its `insights/` folder
(create it if it doesn't exist). `rsync` doesn't create missing parent
folders, so create each target folder with `mkdir -p` first.

1. Before the first run, copy it to the backup:
   `rsync -a "$INSIGHTS/" "$BENCH/backup/<slug>/insights/"`.
2. Copy the backup to `$BENCH/baseline/<slug>/insights/` and remove from the
   baseline every output of the benchmarked skills: the files their `SKILL.md`
   names, manual overrides of them, and their internal files such as
   `batch-audit/`. Outputs of other skills stay, so both versions use the same
   ones.
3. Before each run, reset `$INSIGHTS` to the baseline:
   `rsync -a --delete "$BENCH/baseline/<slug>/insights/" "$INSIGHTS/"`.
4. Run the commands from where the version runs and save their output as
   `run.log` in the run folder `$BENCH/runs/<label>/<n>/<slug>/`, for example
   from a worktree:

```bash
cd "$BENCH/worktrees/a"
conda run -n sictic-env --no-capture-output python -m skills.harness '/dd_checks "<slug>"'
```

5. After the run, copy what it wrote or changed into the run folder:
   `rsync -a --compare-dest="$BENCH/baseline/<slug>/insights/" "$INSIGHTS/" "$BENCH/runs/<label>/<n>/<slug>/"`.
6. After all runs, restore the backup with
   `rsync -a --delete "$BENCH/backup/<slug>/insights/" "$INSIGHTS/"` and check
   the startup's files against `inventory.txt`. If they changed, that startup's
   runs aren't valid. Then remove any worktrees with
   `git worktree remove --force "$BENCH/worktrees/<label>"`.

Further rules:

- Alternate the versions (`a`, `b`, `a`, `b`, …), so changes at the model
  provider during the benchmark affect both.
- Different startups may run at the same time. Runs of the same startup never
  overlap, because they share `$INSIGHTS`.
- Record each run's exit status and runtime and, if the log shows them, its
  tokens or cost. Repeat a failed run once; if it fails again, report it.

## 6. Scoring

### Anonymous outputs

For each run of each startup, draw a random ID, for example with
`python3 -c 'import secrets; print(secrets.token_hex(3))'`. Copy the run's
outputs to `outputs/<id>/` and replace only what names the version, such as a
model, engine or skill name in file names or metadata, with a neutral word.
Give the outputs of all versions the same file names. Write the ID with its
version, run and startup into `key.md`.

### Check of the scorer

Once per task, before the first scoring, check that the cheaper model scores
like the strong one. Check again when the cheaper model, the scoring
instructions or the rules of the ground truth's points change.

1. Choose two outputs of different versions.
2. The strong model and the cheaper model each score both, and the cheaper
   model scores one of them a second time, each in a fresh sub-agent.
3. Compare their results for the high- and medium-importance points, their
   marks of the next steps of these points, and the errors they find. Where
   they find different errors, sharpen the traps or the rules.
4. If the cheaper model agrees with the strong model and with itself on at
   least 9 in 10 of these points and of these next steps, it scores all other
   outputs. Otherwise, sharpen the rules of the points or of the next steps
   where they disagree, with the developer, and check again. If they still disagree, the strong model scores, after a
   new estimate.
5. Write the result to `ground-truth/<task>/scorer-check.md`. The strong
   model's scores of the two outputs are their scores.

### Scoring each output

One fresh sub-agent scores each output, following
[references/scoring.md](references/scoring.md), and writes `scores/<id>.md`.
Give it the paths of the task brief, the ground truth, `checked-claims.md`,
`outputs/<id>/`, the startup's files and converted text, and say which parts
of the output are the scored parts. It never reads `key.md`, `runs/`, other
outputs or scores, the worktrees or the implementation.

Score the outputs of one startup one after the other, so each scorer finds the
claims that the ones before it checked.

### Side-by-side read

1. For each startup, pair run 1 of `a` with run 1 of `b`, run 2 with run 2,
   and so on.
2. Decide at random for each pair which version becomes X and which Y, for
   example with `python3 -c 'import random; print(random.choice("ab"))'`, and
   write it into `key.md`.
3. Copy only the decision parts into `side-by-side/<slug>-pair-<i>/X/` and
   `Y/`, anonymous as above.
4. One fresh sub-agent with the strong model reads the pairs of one startup,
   following [references/side-by-side.md](references/side-by-side.md), and
   writes `side-by-side/<slug>-pair-<i>.md` for each.

## 7. Result

Add up the scores with a simple script and unblind them with `key.md`.

For each output, from its score file. Points weigh 3 (high), 2 (medium) or 1
(low) and count fully when found and half when partly found:

- **Coverage:** the weight of the points found in the scored parts, divided by
  the weight of all points.
- **Coverage of the whole output:** the same, also counting high-importance
  points found only in the rest of the output.
- **Focus:** the share of statements in the scored parts that match a high- or
  medium-importance point or a correct checked claim of high or medium
  importance. A longer output isn't better for being longer.
- **Actionability:** of the points that need a next step and that the output
  found or partly found in the scored parts, the weight of those with a
  concrete next step, divided by the weight of all of them. Vague and missing
  next steps count zero, so leaving next steps out doesn't raise it. It is
  measured separately from coverage: an output can find the right points and
  still not tell the reader what to do about them. Points the output missed
  count only in coverage. Without such points, write "–".
- **Errors:** the points the output contradicts, the traps it repeats and the
  claims checked as wrong or unsupported, each counted once per output, so
  that repeating an error, or splitting the text differently, doesn't change
  the count.

Write `result.md`:

- **For each startup and version:** coverage of each run, mean focus,
  actionability and errors, the pairs the side-by-side read preferred overall
  and for the next steps, and consistency: the share of points with the same
  result in all runs.
- **Verdict:** version `b` is better than `a` if:
  1. on every startup, every run of `b` has a higher coverage than every run
     of `a`;
  2. the outputs of `b` have no more errors in total than those of `a`;
  3. the side-by-side read doesn't prefer `a` in more pairs than `b`, neither
     overall nor for the next steps.

  The same applies the other way round. Otherwise the result is "no clear
  difference". With two startups and two runs per version, condition 1 holds
  by chance about once in 36 times. If it fails on only one startup, a third
  run of both versions there can decide it.
- **Limitations:** unreviewed ground truths, invalid or failed runs, reused
  runs and their date, and the small number of startups.
- **Cost and runtime** of each version, and the usage of each step.

For a pull request, an issue or `docs/reviews/`, write a summary with
"Startup 1", "Startup 2" and so on, counts and scores only. Follow the
[confidentiality rules](#confidentiality).

## 8. Reuse

- **Notes:** as long as the startup's files match `inventory.txt`.
- **Ground truth and checked claims:** as long as their notes are valid and
  the task brief hasn't changed since the commit in the ground truth's front
  matter, which
  `git diff --quiet <commit> HEAD -- skills/comparison_benchmarks/references/tasks/<task>.md`
  shows. After a change that doesn't affect the ground truth, for example in
  wording, the developer may set its `brief` to the new commit.
- **Scores of a version's runs,** in a later benchmark: if the version has the
  same git ref, configuration and model, and the ground truth, the scorer model
  and the scoring instructions are unchanged. If only the ground truth
  changed, score the stored outputs again. Prefer new runs of both versions
  when the stored ones are older than about a month, because a provider can
  change a model behind the same name.
- **Side-by-side reads** compare two versions, so each benchmark makes its own.
