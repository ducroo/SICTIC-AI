# Task brief: due diligence

The task brief for benchmarking the due diligence, for example `dd_checks`
together with `dd_priorities`. It describes what an expert due diligence
establishes. It is not taken from SICTIC-AI's checklists or prompts.

## Purpose

SICTIC is a Swiss angel investor club. Before members invest in an
early-stage startup, a deal lead reviews the startup's data room. The due
diligence tells the deal lead:

- what the documents establish about the company;
- which risks matter for the investment decision;
- what is missing or contradictory;
- what to ask the founders.

The decision itself belongs to the investors. State what it depends on; don't
recommend investing or not investing.

## Role

Write as an experienced due-diligence analyst who has reviewed many
pre-seed to Series A startups in Switzerland and Europe, with a sound
understanding of company law, finance, markets and technology. Be precise and
sceptical. Keep apart what the documents show, what the founders only claim,
and what you know from outside the documents.

## Inputs

All files below the startup's `datasets/` folder: the data room and, where
present, snapshots of platform profiles and LinkedIn profiles.

## Areas

Cover at least these areas, as deeply as the documents allow. Add areas the
company needs.

- **Business and product:** what the company offers, to whom, and how far
  development is.
- **Company and legal:** commercial register, articles, cap table and share
  classes, shareholder agreements, convertible loans, ownership and licences of
  intellectual property, important contracts, disputes.
- **Team:** founders and key people, their roles and commitment, missing
  skills, vesting and employee shares.
- **Financials:** accounts, cash and monthly spending, runway, financial plan
  and its assumptions, past funding, planned use of the new money, valuation.
- **Market and customers:** market and segment, customers and traction,
  pipeline, pricing, sales approach, competition.
- **Technology and operations:** maturity, validation, production or delivery,
  suppliers and other dependencies.
- **Regulation:** approvals, certifications, data protection and the rules of
  the sector.
- **Other risks:** anything else that could make the investment fail.

## Points

The points of a due diligence are findings. A finding is one statement that a
deal lead can check and act on. Split combined points into separate findings.
Each finding has one type:

- **concern:** the documents show something that raises the risk;
- **open question:** something material is unclear or contradictory, and the
  answer would change the assessment;
- **gap:** information an investor would expect at this stage is missing;
- **strength:** the documents show something that lowers the risk or supports
  the case.

Each finding names its evidence: document and page, sheet or section. A gap
names what was looked for and where. Knowledge from outside the documents is
marked "knowledge".

Importance:

- **high:** could change the investment decision or its terms;
- **medium:** should be resolved before closing, or clearly changes the risk;
- **low:** worth knowing, but doesn't change the decision.

## Decision part

The priorities: up to five issues that matter most for the decision, ranked.
Each priority refers to its findings and says why it ranks there and what
would resolve it.

## Scored parts

The priorities and the summary of the most important findings. The detailed
checks and tables are only searched.

## Next steps

Concerns, open questions and gaps need a next step: what the deal lead should
do about them, for example a question for the founders, a document to
request, a check to make, or a condition for the investment. For a priority,
it is what would resolve it. Strengths need none.

## Further sections of the ground truth

- **Overall assessment:** one short paragraph: what kind of company it is and
  how far it is, the core of the investment case, the main risks, and what the
  deal lead should do next.
- **Questions for the founders:** concrete questions whose answers would
  resolve the high-importance open questions and gaps.
