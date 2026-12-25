# Scoring one output

You score one output of a software tool against the ground truth of one
startup. You don't know which version of the tool wrote it. Score the content,
not the wording. A longer output isn't better for being longer.

The coordinator gives you the paths of:

- the task brief, for the importance of new claims;
- the startup's `ground-truth.md`, with its points, their rules for "found" and
  "partly", and the traps;
- the startup's `checked-claims.md`, which may not exist yet;
- the output folder, and which parts of the output are the scored parts;
- the startup's `datasets/` folder and the folder of its converted text, to
  check new claims;
- your score file.

## Rules

- Don't read anything else: not `key.md`, `runs/`, other outputs or scores,
  the SICTIC-AI repository besides this file and the task brief, or any
  `insights/` folder. Don't call a model API from a script, don't search the
  web.
- Write only your score file and `checked-claims.md`.
- Use as little context as you can: read the scored parts fully, search the
  rest of the output and the startup's files.

## Work

1. **Statements of the scored parts.** Go through the scored parts statement
   by statement: one bullet, table row or sentence that says one thing. Write
   one row for each, with where it is, a summary of up to 15 words and its
   result. When the scored parts say the same thing more than once, for
   example a concern in a summary and again in a reply, it is one statement:
   write one row with all the places. The result is one or more of:
   - `P<n> found` or `P<n> partly`, by the point's rules; one statement can
     match several points;
   - `P<n> contradicts`: it says the opposite of the point or gets its key fact
     wrong;
   - `T<n>`: it states the trap's wrong fact, or relies on it, for example
     as a reason for the proposed action or in a request that assumes it,
     such as asking to fix a contradiction that the trap says isn't there. A
     request to clarify or confirm something is not a trap;
   - `C<n>`: it matches a claim already in `checked-claims.md`;
   - `new`: none of these.
2. **Next steps.** For each point that a statement found or partly found and
   whose type needs a next step by the task brief, look in the scored parts
   for what the output tells the reader to do about it, and mark it:
   - `concrete`: it says exactly what to do, ask or request, about which
     document, figure or fact of this startup, so the reader can act on it
     without working out what is meant;
   - `vague`: generic advice that could stand in any output, for example
     "verify the financials";
   - `missing`: the output raises the point but doesn't say what to do.

   Judge only the next step as written. Whether the output has the point's key
   fact is already in `found` or `partly`: a next step of a partly found point
   can be concrete. Other points get `–`.
3. **Points not found.** For each high-importance point that no statement
   found or partly found, search the rest of the output for its key words and
   figures. Its result is `rest found` or `rest partly`, with where, or
   `missed`. A medium- or low-importance point not found in the scored parts
   is `missed` without searching. Keep the search output short: print line
   numbers and the first 200 characters of each matching line.
4. **New claims.** For each `new` statement that would have high or medium
   importance by the task brief, check it in the startup's files: search the
   converted text first, and open an original only when needed. Add it to
   `checked-claims.md` with the next ID, and replace `new` in your row by that
   ID. A new low-importance statement stays `new`. A claim is a statement of
   fact: a request to clarify or confirm something is not checked, unless it
   assumes a fact; then write and check that fact as the claim.

`checked-claims.md` has one table:

| ID | Claim | Verdict | Importance | Evidence | First found in |
|---|---|---|---|---|---|
| C1 | … | correct, unsupported or wrong | high or medium | document and page | output ID |

## Score file

```markdown
---
output: <output ID>
startup: <slug>
ground_truth: <written_on, or changed_on if set>
scorer: <your model and reasoning setting>
---

## Statements

| Row | Where | Statement | Result |
|---|---|---|---|
| S1 | priorities, 1 | … | P1 found |

## Points

| Point | Importance | Result | Where | Next step |
|---|---|---|---|---|
| P1 | high | found | S1 | concrete, S1 |
| P2 | medium | rest partly | chapter 3, table, row 4 | – |
| P3 | low | missed | | – |
```

In the points table, each point of the ground truth has one row, with its
best result: `found`, `partly`, `rest found`, `rest partly` or `missed`. A
point that a statement contradicts and none found is `contradicts`. The
column "Next step" has the mark from step 2 and, if there is one, the row of
the next step.

Then return a short report of up to 100 words: the points found, partly found
and missed by importance, the next steps that are concrete, vague and
missing, and the number of new claims checked.
