---
name: comparison_benchmarks
description: Compare two versions of a skill's output, for example two due-diligence implementations, against a ground truth that the coding agent writes itself from five local startups. Use to show whether a change makes a skill better or worse.
---

# Comparison benchmarks

A benchmark shows which of two versions of a skill comes closer to a ground
truth. A version is one state of the code and configuration, for example
`main` and a branch, or the same code with a different setting.

The coding agent:

1. writes a ground truth for each of five startups: the result an expert
   would produce from the startup's original files;
2. runs both versions several times on the same startups;
3. compares the outputs of both versions with the ground truth, part by part
   and overall, without knowing which output comes from which version.

## Rules

### Who does the work

- The coding agent writes the ground truth and judges the outputs itself, in
  its own session and with its own tools. It doesn't write scripts that call a
  model, and it doesn't use SICTIC-AI skills, prompts, configuration or agents
  for these two steps. Simple scripts for handling files are fine.
- The two versions run as they normally do, including their own model calls.
  They are what the benchmark measures.
- Use the strongest model and the highest reasoning setting the coding agent
  offers for the ground truth and the judging. Record both.

### Confidentiality

The data of the benchmark startups is confidential.

- Keep every benchmark file in the benchmark folder
  `$LOCAL_STORAGE_PATH/benchmarks/`. It is outside the repository and outside
  `storage/`, the folder that [rclone-sync](../../rclone-sync/README.md) can
  synchronize with Google Drive. The startups' own files are in `storage/`, so
  don't synchronize a storage that holds benchmark startups.
- Never write startup names, quotes, figures or single words from the
  startups' files into the repository, commits, pull requests, issues or
  comments. A summary for others calls the startups "Startup 1" to
  "Startup 5" and contains only scores and counts.
- The coding agent sends what it reads to its model provider. Use only a
  coding agent whose provider the developer may give this data to.
- Don't search the web for the startups or their people. It would send their
  names out, and the ground truth should use the same sources as the versions.

## Setup

1. The developer chooses five startups and puts each one's files into
   `$LOCAL_STORAGE_PATH/storage/startups/<slug>/datasets/data-room/`, as for any
   startup. `<slug>` is the startup's name in lowercase, with hyphens instead
   of spaces.
2. The developer lists the slugs in `$LOCAL_STORAGE_PATH/benchmarks/startups.txt`,
   one per line.
3. The coding agent needs read access to `$LOCAL_STORAGE_PATH`. In Claude Code,
   the developer adds it with `/add-dir`. If a read is blocked, ask the
   developer; don't get around it with other tools.
4. To find the storage folder, read only its line of `.env`, for example with
   `grep '^LOCAL_STORAGE_PATH=' .env`. Never show the whole `.env`: it holds
   API keys.
5. If the versions use a startup's Dealum data, import it now, so the ground
   truth sees the same files. Then convert the documents, which can take an
   hour for a large data room with scanned PDFs:

```bash
conda run -n sictic-env python -m skills.harness '/dealum_import "<name or Dealum code>"'
conda run -n sictic-env python -m skills.harness '/sync "<slug>"'
```

## Folders

All paths are relative to `$LOCAL_STORAGE_PATH/benchmarks/`:

| Path | Content |
|---|---|
| `startups.txt` | The five benchmark startups, one slug per line. |
| `ground-truth/<task>/<slug>/` | `ground-truth.md`, `notes.md` and `inventory.txt` of one startup. Reused by later benchmarks. |
| `<date>-<task>-<name>/` | One benchmark, for example `2026-12-14-due-diligence-agent-vs-pipeline/`. |
| ↳ `plan.md` | Versions, commands, outputs to judge, startups and number of runs. |
| ↳ `worktrees/<label>/` | One git worktree per version, removed at the end. |
| ↳ `backup/<slug>/insights/` | The startup's `insights/` folder before the benchmark. |
| ↳ `baseline/<slug>/insights/` | The same without the benchmarked outputs; every run starts from it. |
| ↳ `runs/<label>/<n>/<slug>/` | What run `<n>` of a version wrote, and its log. |
| ↳ `packs/<slug>/pair-<i>/X/`, `Y/` | The anonymous outputs for the judge. |
| ↳ `key.md` | Which version is X and which is Y in each pair. |
| ↳ `evaluations/<slug>-pair-<i>.md` | The judge's evaluation of one pair. |
| ↳ `result.md` | The result of the benchmark. |

## 1. Task brief

The task brief says what an expert result of the benchmarked task contains:
its purpose, the expert's role, the areas to cover, what one finding is and how
important it is. The ground truth and the judge both work from it.

- The due diligence uses [references/due-diligence.md](references/due-diligence.md).
- For another task, first write a brief with the developer, in the same form,
  and add it to `references/`. Base it on the purpose of the task, not on the
  prompts or configuration of the skill. A brief contains no startup data.

## 2. Ground truth

Write the ground truth of each startup before any version runs. If a ground
truth for this task and startup exists, reuse it as long as the startup's files
still match its `inventory.txt`. When they don't, rename the old folder to
`<slug>-<date it was written>` and write a new one.

### Independence

The ground truth must not depend on SICTIC-AI's implementation. While writing
it:

- Don't read `config/`, `lib/`, other skills, any `insights/` folder or the
  outputs of earlier benchmarks.
- Don't run any skill or the harness.
- Work in a fresh context that knows only this skill, the task brief and the
  startup's files, for example a new session.

### Inventory

First list every file below the startup's `datasets/` folder with its size and
SHA-256 checksum, sorted by path, in `inventory.txt`:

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

### Reading

- Read every file in the inventory, in the original:
  - PDFs page by page with the coding agent's own file reader, so scanned pages
    and figures are seen too;
  - every sheet of a spreadsheet, with a general library such as `openpyxl`;
  - Word documents, presentations, text files and images.
- The converted text below `$LOCAL_DATA_PATH/docling_data/` may help to find
  passages. Check every finding in the original file.
- List files that can't be read, such as videos, as not reviewed.
- Write notes per document into `notes.md` while reading: what it says that
  matters, with page, sheet or section. Then the work survives context limits.
- Read a large data room folder by folder. The reading can be split among
  sub-agents of the coding agent, each writing notes. Re-read the original for
  every finding before writing it down.

### Expert work

- Work as the expert of the task brief, with the coding agent's own knowledge.
  Mark knowledge from outside the documents as such.
- Compare figures between documents, for example the plan, the accounts and
  the pitch deck.
- Check dates, to know which document is current.
- Note contradictions, and what an expert would expect at this stage but can't
  find.

### Structure of `ground-truth.md`

Front matter:

```yaml
task: <task brief, e.g. due-diligence>
startup: <slug>
written_on: <date>
coding_agent: <e.g. Claude Code>
model: <model and reasoning setting>
inventory: inventory.txt
reviewed: no
```

Then these sections:

1. **Overall assessment**, as the task brief describes it.
2. **Findings:** a table with the columns ID (F1, F2, …), area, finding, type,
   importance and evidence. Types and importance follow the task brief.
3. **Priorities:** ranked, each referring to finding IDs.
4. **Questions for the founders**, if the task brief asks for them.
5. **Documents:** the documents reviewed, and those not reviewed with the
   reason.

### Review

The developer reads the ground truth, corrects it and then sets
`reviewed: yes` and `reviewed_on: <date>`. Run the benchmark only after the
review. If the developer wants to go ahead without it, the result says so.

## 3. Benchmark plan

Write `plan.md` and have the developer confirm it:

- **Versions:** for each one, a short label (`a`, `b`), the git ref, any local
  configuration change and what it stands for.
- **Commands** that produce the output, for example `/dd_checks` and then
  `/dd_priorities`.
- **Outputs to judge:** the files the commands return, such as the report and
  the priorities. Internal files such as chapter audits aren't judged.
- **Startups** from `startups.txt`, and **runs** per version: 3 unless the
  developer chooses otherwise.
- **Cost:** after the first run of each version, estimate the cost of all runs
  from the run's log or the provider's usage page, and ask the developer before
  continuing.

## 4. Running the versions

### One worktree per version

Each version runs from its own git worktree, so both stay unchanged during the
benchmark. From the repository root, with `$BENCH` set to the benchmark folder:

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
4. Run the commands from the version's worktree and save their output as
   `run.log` in the run folder `$BENCH/runs/<label>/<n>/<slug>/`:

```bash
cd "$BENCH/worktrees/a"
conda run -n sictic-env --no-capture-output python -m skills.harness '/dd_checks "<slug>"'
```

5. After the run, copy what it wrote or changed into the run folder:
   `rsync -a --compare-dest="$BENCH/baseline/<slug>/insights/" "$INSIGHTS/" "$BENCH/runs/<label>/<n>/<slug>/"`.
6. After all runs, restore the backup with
   `rsync -a --delete "$BENCH/backup/<slug>/insights/" "$INSIGHTS/"` and check
   the startup's files against `inventory.txt`. If they changed, that startup's
   runs aren't valid. Then remove the worktrees with
   `git worktree remove --force "$BENCH/worktrees/<label>"`.

Further rules:

- Alternate the versions (`a`, `b`, `a`, `b`, …), so changes at the model
  provider during the benchmark affect both.
- Different startups may run at the same time. Runs of the same startup never
  overlap, because they share `$INSIGHTS`.
- Record each run's exit status and runtime and, if the log shows them, its
  tokens or cost. Repeat a failed run once; if it fails again, report it.

## 5. Blind evaluation

### Packs

- For each startup, pair run 1 of `a` with run 1 of `b`, run 2 with run 2, and
  so on.
- Decide at random for each pair which version becomes X and which Y, for
  example with `python3 -c 'import random; print(random.choice("ab"))'`. Write
  the assignment into `key.md`.
- Copy the outputs to judge into `packs/<slug>/pair-<i>/X/` and `Y/`. Give the
  files in X and Y the same names, and replace only what names the version,
  such as a model or engine name, with a neutral word. Leave the content as it
  is.

### The judge

The judge works in a fresh context that hasn't seen the runs, for example a
sub-agent of the coding agent or a new session. It gets the task brief, the
ground truth, read access to the startup's files and one pack. It never reads
`key.md`, `runs/`, the worktrees or the implementation.

The judge:

- judges content, not wording; a longer output isn't better for being longer;
- checks claims in the startup's files when the ground truth doesn't settle
  them;
- doesn't let the order of X and Y influence it.

### Evaluation of one pair

The judge writes `evaluations/<slug>-pair-<i>.md` with these sections:

1. **Part by part:** for each finding and priority of the ground truth, one
   row with:
   - how X and Y cover it: *matches*, *partly*, *missed* or *contradicts*;
   - which comes closer: X, Y or equal;
   - where in the outputs this is.
2. **Claims not in the ground truth:** the important ones, each checked in the
   startup's files and rated *correct addition* (a possible gap in the ground
   truth), *unsupported* or *wrong*.
3. **Criteria:** for X and Y each a score from 1 to 5 for how close the output
   comes to the ground truth, which is closer, and why:
   - **Coverage:** the findings it covers, weighted by importance;
   - **Accuracy and grounding:** no wrong facts, wrong citations or invented
     figures, and uncertainty where the evidence is unclear;
   - **Judgement and prioritisation:** the same issues on top, with the same
     severity and conclusions;
   - **Specificity and usefulness:** as concrete and specific to the company as
     the ground truth, readable and without padding.

   Scores: 5 as good as the ground truth; 4 small differences that wouldn't
   change the decision; 3 some important points missed or wrong; 2 many
   important points missed or wrong; 1 far from the ground truth.
4. **Overall:** X closer, Y closer or equal, with the three differences that
   decide it, by finding ID.

## 6. Result

Unblind the evaluations with `key.md` and write `result.md`:

- **For each startup:**
  - pairs where `a` was closer, `b` was closer, or they were equal;
  - each version's mean score per criterion;
  - each version's consistency: the share of ground-truth findings rated the
    same in all of its runs, and whether its top priorities name the same
    findings. Different judges per pair add some variation of their own.
- **Over all startups:** the same numbers, added up.
- **Verdict:** a version is better if it was closer in at least two thirds of
  the pairs that weren't equal and its mean accuracy score isn't lower.
  Otherwise the result is "no clear difference". Say whether the difference
  between the versions is larger than the differences between runs of the
  same version.
- **Limitations:** unreviewed ground truths, invalid or failed runs, and that
  five startups are a small sample.
- **Cost and runtime** of each version.

For a pull request, an issue or `docs/reviews/`, write a summary with
"Startup 1" to "Startup 5", counts and scores only. Follow the
[confidentiality rules](#confidentiality).
