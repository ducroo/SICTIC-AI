# Submission-ready agent benchmark — 18 December 2026

## Question

Does the `agent` engine of `submission_ready` screen applications as well as
the `pipeline` engine? Both write the checklist report and the response that
`application_feedback` turns into the screener's email.

## Setup

- Method: [comparison_benchmarks](../../skills/comparison_benchmarks/SKILL.md)
  with the
  [application feedback task brief](../../skills/comparison_benchmarks/references/tasks/application-feedback.md).
- Three real applications from Dealum, called Startup 1 to 3 below. Startup
  names stay out of this repository. A fourth application was left out,
  because the document conversion crashed on one of its attachments.
- Model `gpt-6-luna` through OpenAI for both engines, two runs per engine and
  startup.
- The coding agent (Claude Code) wrote a ground truth for each startup from
  the original files, scored every output blind against it (Sonnet, after a
  check against Opus agreed) and compared the outputs of each pair side by
  side (Opus). A person has not reviewed the ground truths yet.
- Run on a local machine on 18 December 2026.

## Measures

The ground-truth points weigh 3 (high importance), 2 (medium) or 1 (low).

- **Coverage:** the weight of the points an output found, divided by the
  weight of all points. A partly found point counts half.
- **Focus:** the share of the output's statements that match a high- or
  medium-importance point.
- **Actionability:** of the found points that need a next step, the weight of
  those with a concrete next step.
- **Errors:** wrong statements, each counted once per output.
- **Same result in both runs:** the share of ground-truth points with the
  same result in both runs of an engine.

## Results

| | Coverage (runs 1, 2) | Focus | Actionability | Errors (runs 1, 2) | Same result in both runs |
|---|---|---|---|---|---|
| Startup 1, pipeline | 0.58, 0.50 | 0.53 | 0.96 | 2, 5 | 60% |
| Startup 1, agent | 0.76, 0.58 | 0.57 | 0.86 | 3, 3 | 70% |
| Startup 2, pipeline | 0.56, 0.62 | 0.39 | 1.00 | 1, 1 | 42% |
| Startup 2, agent | 0.64, 0.64 | 0.64 | 0.98 | 0, 1 | 100% |
| Startup 3, pipeline | 0.64, 0.60 | 0.45 | 0.80 | 0, 0 | 77% |
| Startup 3, agent | 0.62, 0.52 | 0.33 | 0.93 | 3, 1 | 77% |
| **All, pipeline** | mean 0.58 | 0.46 | 0.92 | 9 | |
| **All, agent** | mean 0.63 | 0.51 | 0.92 | 11 | |

- **Side-by-side read:** the agent's output was better in 4 of 6 pairs. For
  the next steps, the agent's was better in 3 pairs, the pipeline's in 2, and
  1 pair was equal.
- **Errors:** the scorers marked requests about blank past financials
  inconsistently. Without them, both engines have 7 errors.
- **Proposed action:** all 12 runs proposed the same action as the ground
  truths, to send the concerns to the startup.

| | OpenAI cost per run | Runtime per run |
|---|---|---|
| Pipeline | $0.014–0.028 | 78–108 s |
| Agent | $0.008–0.018 | 57–137 s |

## Conclusion

By the benchmark's rule, there is no clear difference in quality: the agent's
coverage is higher on every run only for Startup 2. The agent costs about half
as much, its results are at least as consistent between runs, and its tools
reach only the application's own documents. So the agent becomes the default
engine, and the pipeline stays as a fallback until the agent has run in
production for a few weeks.

## Limitations

- The ground truths are not reviewed by a person yet.
- Three startups with two runs each. All three applications lead to sending
  concerns, so the case of moving an application on is not tested.
- The scoring rules were sharpened during the check of the scorer.
