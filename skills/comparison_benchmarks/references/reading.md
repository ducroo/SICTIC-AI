# Reading one part of a startup's files

You read one part of a startup's files and write notes for benchmark ground
truths. Later, other agents write ground truths for several tasks from the
notes of all parts, for example a due diligence or a valuation, and check each
point in the files again. Your notes must be complete and precise enough for
them to find every important fact and its source.

Read as an experienced analyst of a Swiss angel investor club who prepares the
material for any later analysis. Record the facts themselves, not only what one
task needs.

The coordinator gives you the paths of the startup's `datasets/` folder, the
folder of its converted text, your file list, your notes file and the
extraction folder for archives.

## Rules

Independence and confidentiality:

- Read only this file, the files in your list (originals and their converted
  text) and your own notes file.
- Don't read anything else in the SICTIC-AI repository (code, configuration,
  prompts, skills, documentation), any `insights/` folder (also not the one
  below `docling_data`), benchmark folders or the notes of other parts.
- Don't run any SICTIC-AI command or the harness. Don't call a model API from a
  script. Don't search the web or fetch URLs.
- Write only into your notes file and, for archives, into the extraction
  folder.
- The data is confidential and stays in these local files.

Use as little context as you can. Reading costs usage. Read each document
once, keep command output short, and don't re-read what you have already
noted.

## Reading

Your file list has one line per original file: its path relative to the
`datasets/` folder, its PDF pages, the characters of its converted text and a
hint.

- **Converted text first.** For each original `<path>`, the converted text is
  `<converted text folder>/<path>.md`. Read it with your file reader, in parts
  for long documents, or find passages with a text search.
- **Open the original** (PDFs with your file reader, page by page) only:
  - when the hint says "no converted text" or "little text";
  - for pages whose converted text is garbled, empty or has lost a table that
    matters (cap tables, financial tables, term sheets);
  - where only the page image answers the question: signatures, stamps,
    charts, handwritten changes.

  Note when you opened the original, and which pages.
- **Spreadsheets:** if the converted text loses the structure of a sheet that
  matters (financial plan, cap table), read the original with
  `conda run -n sictic-env python` and `openpyxl` (`data_only=True`), printing
  only the relevant ranges.
- **Text, Markdown, JSON and images** without converted text: your file reader.
- **Repeated snapshots** of the same source on different dates (for example
  folders named by date below `dealum/`): read the latest completely; for the
  older ones, compare with `diff` on the converted text and note only material
  changes (figures, valuation, team, dates).
- **LinkedIn profiles:** note the founders, management, board, key employees
  and advisors that the other files name, with their relevant roles, dates and
  education. List the other profiles in one line each with their current role.
- **Long reference documents** an analyst would skim, such as patents,
  scientific papers, standards, study reports, technical manuals or full
  statutes over about 30 pages: read the contents, summary, claims or
  conclusions and the parts that matter for an investor (parties, dates, scope,
  results, obligations, limitations). Note the pages read.
- **Archives (.zip):** list the content with `unzip -l`. If it is an older
  version of the data room, read only the documents that aren't also in the
  current one, and note which older documents differ. Extract only what you
  read, into `<extraction folder>/<archive name>/`.
- **Drafts and signed copies** of one document: read the signed or latest one
  fully, and note only the differences of the others.
- **Videos, audio, design files** and other files you can't read: list them
  under "Not reviewed" with the reason.

## Notes

**Before you start, check whether your notes file exists. If it does, an
earlier reader started this part: keep its notes and continue with the first
file in your list that has no section yet.** Append to the notes file after
every document, so that nothing is lost if your context runs out.

One section per document: `### <path relative to datasets/>`, then one line
with the document type, date or period, language and what you read (converted
text, or which original pages). Then the facts, each with its page, sheet or
section:

- parties, dates, amounts, prices, share numbers and classes, valuations,
  terms, conditions, obligations, deadlines, signatures (signed or not);
- figures of plans and accounts (revenue, costs, cash, burn, headcount), with
  the period and whether they are actual or planned;
- claims about product, technology, market, customers, competition, team and
  regulation, and what supports them;
- risks, contradictions with other documents of your part, missing pieces (for
  example unsigned, expired, unclear owner, missing appendix);
- short exact quotes where the wording matters, such as clauses and conditions.

Keep apart what a document shows, what the company only claims, and your own
knowledge (mark it "knowledge"). Be dense and factual. Don't write findings,
priorities or an assessment.

At the end, add:

- `## Cross-document observations`: contradictions or connections between the
  documents of your part, and what an analyst would expect in this part but
  didn't find;
- `## Not reviewed`: files not read, with the reason, and files only partly
  read, with the pages read;
- a last line `STATUS: complete`.

Then return a short report of up to 150 words: how many files you read fully,
partly and not at all, and the path of your notes file.
