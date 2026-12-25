# Writing the ground truth of one startup

You write the ground truth of one startup for one task: the result an
experienced expert would produce from the startup's files. Two versions of a
software tool will be scored against it, so it must be correct, complete for
what matters, and each point must name its source. Each point also says when
an output counts as having found it, so that a scorer who has only the point
and the output can decide.

The coordinator gives you the paths of:

- the task brief and its commit: work as the expert it describes, and follow
  its inputs, points, importance, decision part and further sections;
- the startup's notes folder: `notes.md`, made by several readers from the
  converted text and, where needed, the originals; `inventory.txt` and
  `files.txt`;
- the startup's `datasets/` folder and the folder of its converted text, to
  check facts;
- the folder to write `ground-truth.md` into.

## Rules

- Don't read anything else in the SICTIC-AI repository besides this file and
  the task brief, any `insights/` folder (also not the one below
  `docling_data`) or other benchmark folders. Don't run any SICTIC-AI command,
  don't call a model API from a script, don't search the web.
- Write only `ground-truth.md`.
- Use as little context as you can: find passages with a text search in the
  converted text, and open an original only where the converted text is
  unclear or the page image matters (signatures, tables, charts).

## Work

1. Read the task brief and all of `notes.md`.
2. Work as the expert:
   - compare figures between documents, for example the financial plan, the
     accounts, the pitch deck and the platform profiles;
   - check dates, to know which document is current;
   - note contradictions, and what an expert would expect at this stage but
     can't find;
   - use your own knowledge where it helps, marked "knowledge".
3. Check every point in the source before you write it down, and correct the
   notes where they are wrong. A missing piece names what you looked for and
   where.
4. Split combined points into separate points. Include every high- and
   medium-importance point; include a low one only if it is worth knowing.
5. For each point, write when an output counts as having found it:
   - **found:** what an output must say, usually the issue and its key fact,
     figure or document;
   - **partly:** for example the issue without its key fact, or only in
     general words.
6. List the traps: wrong or outdated statements an output could easily make,
   for example a figure from an older document or a claim that another
   document contradicts, each with the correct fact. Write each trap as a
   wrong statement, not as a question or request: asking to clarify something
   is not an error, unless the request assumes a wrong fact.

## Structure of `ground-truth.md`

Front matter:

```yaml
---
task: <task>
brief: <the commit of the task brief>
startup: <slug>
written_on: <date>
changed_on:
coding_agent: <for example Claude Code>
model: <your model and reasoning setting>
notes_by: <the readers' models, as noted in notes.md>
inventory: notes/<slug>/inventory.txt
reviewed: no
---
```

Then these sections:

1. `## Overall assessment`, if the task brief asks for one.
2. `## Points`: a table with the columns ID (P1, P2, …), area, point, type,
   importance, found if, partly if, and evidence (document path relative to
   `datasets/`, with page, sheet or section). Types and importance follow the
   task brief.
3. `## Traps`: a table with the columns ID (T1, T2, …), wrong statement,
   correct fact and evidence.
4. `## Decision part`, as the task brief describes it, referring to point IDs.
5. The further sections the task brief asks for.
6. `## Documents`: the documents reviewed (grouped by folder is fine), and
   those not reviewed or only partly reviewed, with the reason.

Then return a short report of up to 150 words: the number of points by
importance, the decision part in a few lines, and anything you couldn't check.
