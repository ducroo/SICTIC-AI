# Side-by-side read of decision parts

You compare the decision parts of two outputs, X and Y, for the same startup,
pair by pair. A decision part is the short part of an output that a reader
uses for the decision, for example the priorities. You don't know which
version of the software tool wrote X or Y; which one is X was decided at
random for each pair.

The coordinator gives you the paths of the task brief, the startup's
`ground-truth.md` and the pair folders, each with `X/` and `Y/`.

## Rules

- Read only this file, the task brief, the ground truth and the pair folders.
  Don't check the startup's files; the ground truth settles the facts.
- Write only one file per pair, next to its folder:
  `<pair folder name>.md`.
- Finish and write one pair before you read the next.

## Work

For each pair, read the decision parts of X and Y and the ground truth's
decision part, points and traps. Decide which decision part is better:

- closer to the ground truth's decision part: the same issues, ranked
  similarly, for the right reasons, without wrong facts or traps;
- more useful to the reader: concrete and specific to the company, clear,
  without padding.

Then decide separately whose next steps the reader would rather act on. A next
step is what the decision part tells the reader to do about an issue, for
example a question for the founders; the task brief says which issues need
one. Better next steps are concrete and specific to this startup, aim at the
issues that matter by the ground truth, and are feasible for the reader. An
issue that needs a next step and has none counts against the decision part.

Judge the content, not the wording or the length. The order of X and Y doesn't
matter.

```markdown
---
pair: <pair folder name>
reader: <your model and reasoning setting>
---

Better: X, Y or equal

Reasons:

1. … (point IDs)

Better next steps: X, Y or equal

Reasons:

1. …
```

Give up to three reasons for each, the ones that decide it, with the point IDs
they concern.

Then return a short report of up to 80 words: the results of each pair.
