# Make your AI agent smarter at startup investing

![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)
![License MIT](https://img.shields.io/badge/license-MIT-green.svg)
![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)

SICTIC-AI works inside the AI agent you already use, such as Codex, Claude Code
or Cowork, OpenClaw, or Gemini. It gives your agent reusable **skills** for
startup analysis, due diligence, investor matching, and angel-network operations. The
important checks and workflows are codified up front, so your agent can apply
them consistently instead of inventing an approach on the spot.

To set it up, ask your agent to install this repository. It can inspect your
machine, install the required local services, configure the toolkit, and verify
the result. A ready-to-use installation prompt is provided below.

Once installed, ask your agent to try the [SpaceX demo](#try-the-spacex-demo).
It shows how to ask a question about a startup and trace the answer back to the
dossier evidence.

[Try the SpaceX demo](#try-the-spacex-demo) · [Install](#install-with-your-own-ai-agent) · [Configure](#configuration-paths) · [Browse skills](#user-facing-skills) · [Find your data](#where-is-my-data)

## Built from real angel-investing workflows

SICTIC is Switzerland's largest and most active angel investor network. It
brings together more than 500 investors, has hosted more than 1,000 startup
pitches, and its investor community has helped fund more than 300 Swiss
technology startups ([sictic.ch](https://www.sictic.ch)). SICTIC-AI turns that
practical experience into an open-source toolkit that is free to use and
contribute to.

It helps:

- **Startups:** Review funding materials before approaching investors.
- **Business angels:** Accelerate common due-diligence assessments.
- **Angel investor networks:** Support member engagement, startup selection,
  due diligence, and portfolio monitoring.
- **Contributors:** Improve how AI supports early-stage funding by extending
  shared, reviewable workflows.

Recent releases also add hybrid semantic and keyword retrieval, table-aware
spreadsheet ingestion, safer Qdrant lifecycle management, and dependency-aware
bulk refreshes.

## Contributing

Read [AGENTS.md](AGENTS.md) for working procedures and the
[standards skill](skills/standards_and_architecture/SKILL.md) for technical
contracts. Each skill's `SKILL.md` describes its own workflow; prompts and
assessment criteria live in `config/`. To compare two versions of a skill's
output, use the [comparison benchmarks](skills/comparison_benchmarks/SKILL.md).

By establishing shared standards for
early-stage investing, we aim to structurally strengthen the startup ecosystem
in Switzerland and Europe.

Join us with your experience, questions, and ideas! Critical thinking and practical investing experience are the differentiators; We already have the AI wizards in the team.

We develop skills in teams and meet regularly to challenge assumptions, compare
results, and improve the workflows. Help us turn strong investing practice into open, reusable skills.

## Try the SpaceX demo

It's August 2008. SpaceX has made three attempts to reach orbit with Falcon 1.
Using the [demo dossier](examples/spacex-demo/datasets/falcon-1-brief.md), see
what an investor could have concluded before the fourth attempt. The dossier
includes source summaries and three LinkedIn profiles with curated employment history from the era.

After [installing SICTIC-AI](#install-with-your-own-ai-agent), run these commands
from the repository root. If you chose a different `LOCAL_STORAGE_PATH`, set
`storage_root` to that path. The default local setup needs no API keys for this
walkthrough.

```bash
./launch.sh start

storage_root="$PWD/local_storage"
demo_dossier="$storage_root/storage/startups/spacex-demo"
if [ ! -e "$demo_dossier" ]; then
  mkdir -p "$(dirname "$demo_dossier")"
  cp -R examples/spacex-demo "$demo_dossier"
fi

conda run -n sictic-env python -m skills.harness /sync spacex-demo
conda run -n sictic-env python -m skills.harness /dataset_chat spacex-demo \
  "As of 8 August 2008, what had Falcon 1 demonstrated, what had NASA committed, and what would you verify before investing? Cite the dossier."
```

Look for an answer that distinguishes the three unsuccessful orbital attempts
from NASA's milestone-based agreement for Falcon 9 and Dragon. Try a follow-up
about who led early propulsion, avionics, and launch operations.

## Install with your own AI agent

Give your agent this prompt:

```text
Install SICTIC-AI using the default local setup. Open the "Install with your
AI agent" section of docs/installation-and-operations.md and follow the full
installer prompt there:
https://github.com/ducroo/SICTIC-AI/blob/main/docs/installation-and-operations.md#install-with-your-ai-agent

After setup, run the SpaceX demo in README.md to verify the installation.
```

See the [full installer prompt](docs/installation-and-operations.md#install-with-your-ai-agent)
for the detailed instructions.

## Manual setup

Install Git, Miniforge, and Ollama first. See the
[platform-specific instructions](docs/installation-and-operations.md#runtime-requirements).

```bash
git clone https://github.com/ducroo/SICTIC-AI.git
cd SICTIC-AI
./install.sh
./launch.sh start
./launch.sh status
```

Accept the default local model and storage settings. Choose `none` for
`INSTALLED_SKILLS_PATH` to run skills directly from the repository, or enter
your agent’s skills directory to make them discoverable there. Then
[try the SpaceX demo](#try-the-spacex-demo).

### Switching models

Text, vision, and embedding models are configured independently in `.env`.
You can switch one model and keep the others local. See
[model configuration and a hosted example](docs/installation-and-operations.md#switching-models).

## Configuration paths

The installer suggests sensible values for a new `.env`:

| Variable | What it controls | Example |
|---|---|---|
| `REPO_PATH` | Root of this Git repository and its source code | `/Users/you/SICTIC-AI` |
| `INSTALLED_SKILLS_PATH` | Optional directory receiving agent-discoverable copies of skills | `none` or `/Users/you/.claude/skills` |
| `LOCAL_STORAGE_PATH` | Local root containing the startup, community, and generated dossiers | `/Users/you/SICTIC-AI/local_storage` |
| `LOCAL_DATA_PATH` | Machine-local root under which `cache/` and `docling_data/` are stored | `/Users/you/SICTIC-AI` |

All skills operate on `LOCAL_STORAGE_PATH`. Optional Google Drive
synchronization is independent of the toolkit runtime and is not configured by
`install.sh`. Model and service variables are explained in `.env-template` and
in the [operations guide](docs/installation-and-operations.md).

## Credentials and side effects

The default setup runs the SpaceX walkthrough with local Ollama models and Qdrant.
You only need additional credentials for the integrations you use.

| Integration | Configure | Used for |
|---|---|---|
| Dealum | `DEALUM_API_KEY` and `DEALUM_DEALROOM_ID` | Importing applications and attachments, screening submissions, and preparing deep-dive invitations. |
| Apify | `APIFY_KEY` | LinkedIn web search and profile retrieval. |
| CompanyResearch | `COMPANYRESEARCH_API_KEY` | Requesting company research and collecting completed reports. |
| Hosted models | The endpoint and credentials for the model you configure | Text generation, vision, or embeddings, depending on which endpoint you switch. |
| Screening email | Authenticated Google Workspace CLI (`gws`) and `APPLICATION_FEEDBACK_RECIPIENTS` | Emailing new or changed screening decisions to internal screeners. An empty recipient list disables delivery. |

## Running a skill

Ask your AI agent, or use the command harness directly. The
[SpaceX demo](#try-the-spacex-demo) shows how to run a single command.

```bash
conda run -n sictic-env python -m skills.harness /help
conda run -n sictic-env --no-capture-output python -m skills.harness
```

Run `/help` in the interactive harness to see available commands. Some
administrative skills use their own `python -m skills.<name>` interface; their
`SKILL.md` files and the operations guide show the supported syntax.

## User-facing skills

| Skill | Audience | What it does |
|---|---|---|
| **Community and investor matching** | | |
| `expert_search` | Deal lead, OpsTeam, Other skills | Shortlists SICTIC members with relevant expertise for a startup. |
| `potential_investors` | Deal lead, OpsTeam | Shortlists potential investors for a startup. |
| `advocates` | OpsTeam | Shortlists SICTIC members to represent SICTIC at an event, on a panel or on a jury. |
| `suggested_startups` | Investors, OpsTeam | Ranks up to 30 named startups for selected investors based on stored startup profiles. |
| `member_preferences` | OpsTeam, Other skills | Attaches the configured default communication preferences to member records. |
| `deep_dive_invitation` | OpsTeam, Deal lead | Drafts an email asking founders to invite potential investors and industry experts to a deep-dive meeting. |
| **Startup screening and jury** | | |
| `submission_ready` | OpsTeam, Other skills | Checks application completeness and eligibility, then proposes a screening action. |
| `application_feedback` | OpsTeam | Turns the output of `submission_ready` into a draft email to the founders when the review raises concerns. |
| `pitch_deck_review` | Founders, OpsTeam, Jury | Reviews a pitch deck against SICTIC’s published jury and investment criteria. |
| `startup_sector` | OpsTeam, Deal lead, Other skills | Classifies a startup’s industry and core technology using the Dealum, Startupticker, Dealroom, or PitchBook taxonomy. |
| **Due diligence** | | |
| `dataset_chat` | Deal lead, Investors, OpsTeam, Other skills | Answers questions using evidence from a startup or community dossier. |
| `startup_profile` | Deal lead, Investors, OpsTeam, Other skills | Summarizes the startup’s technology, business model, challenges, and classification. |
| `persons_in_dataset` | Deal lead, Other skills | Builds a roster of people associated with a startup using its dossier and web search. |
| `person_profile` | Deal lead, Other skills | Builds a personal profile. |
| `team_profile` | Deal lead, Investors | Assesses the individual founders and the team. |
| `team_profile_revised` | Deal lead, Jury, Investors | Provides an alternative implementation of `team_profile` using structured checklists. |
| `startup_traction` | Deal lead, Jury, Investors | Summarizes and quantifies documented commercial traction. |
| `dataroom_review` | Founders, Deal lead, OpsTeam | Reviews an uploaded data room against SICTIC’s due-diligence document checklist. |
| `dd_checks` | Deal lead, Investors | Runs more than 100 standard due-diligence checks against a startup’s data room. |
| `dd_priorities` | Deal lead, Investors | Surfaces up to five priorities from the due-diligence checks, including risks that compound. |
| `sha_review` | Deal lead, Investors | Reviews a startup’s shareholders’ agreement. |
| `captable_build` | Deal lead, Other skills | Extracts and validates ownership and convertible-loan data for downstream analysis. |
| `captable` | Deal lead, Investors | Reports ownership, conversion scenarios, stamp duty, and potential red flags. |
| `cla_review` | Deal lead, Investors | Reviews a convertible-loan term sheet from the lender’s perspective. |
| **Data and operations** | | |
| `dealum_import` | OpsTeam, Admin, Other skills | Imports Dealum applications and attachments into startup dossiers. |
| `import_companyresearch` | Deal lead, OpsTeam | Requests Swiss company research and collects completed reports into the dossier. |
| `startup_website_import` | Deal lead, OpsTeam, Other skills | Captures a startup website and linked documents as dossier evidence. |
| `bulk_refresh` | OpsTeam, Admin | Runs many skills across many startups in one go. It’s the overnight workhorse. |
| `dossier_maintenance` | Admin | Diagnoses dossier and index issues, rebuilds indexes, and supports reviewed migrations. |
| `linkedin_maintenance` | Admin | Diagnoses missing profiles, imports retrieved profiles, retries failed requests, and supports reviewed migrations. |
| `llm_chat` | Admin | Checks the configured text-generation provider with a standalone prompt. |
| `recruiting` | Hiring team, OpsTeam | Assesses applicants against shared job criteria and produces individual reviews and a comparison. |

## Where is my data?

Each dossier has a `datasets/` folder for source files and an `insights/` folder
for reports and profiles. For example, put a pitch deck in
`storage/startups/example-startup/datasets/` under `LOCAL_STORAGE_PATH`.
Running `startup_profile` writes its report to that dossier’s `insights/` folder.

| Path | What’s there |
|---|---|
| `<LOCAL_STORAGE_PATH>/storage/startups/<startup>/` | Startup dossiers, including pitch decks, Dealum imports, LinkedIn profiles, and due-diligence reports. |
| `<LOCAL_STORAGE_PATH>/storage/community/<community>/` | Community dossiers such as `sictic-members`, including member source files, rosters, and profiles. |
| `<LOCAL_STORAGE_PATH>/storage/generated/<dossier>/` | Dossiers assembled from existing insights, plus their associated reports and operational records such as email delivery receipts. |
| `<LOCAL_DATA_PATH>/docling_data/` | Parsed documents and ingestion records used to build the search index. |
| `<LOCAL_DATA_PATH>/cache/` | Local runtime state, including the compiled configuration, scheduler state, and CompanyResearch requests. |
| `<REPO_PATH>/cache/` | LinkedIn request registry, scrape journals, and the verified alias index. With the default setup, `REPO_PATH` and `LOCAL_DATA_PATH` point to the same folder. [Which cache files to keep](skills/standards_and_architecture/references/architecture.md#what-to-keep-in-cache) |
| `<REPO_PATH>/qdrant_data/` | Search indexes when Qdrant is started with the repository launcher. |

**Keep source files, manual insights, and operational records.** Manual rosters
and reports may contain edits that regeneration cannot recover. Request
registries and delivery receipts help workflows resume work and avoid repeating
it.

**Rebuild search indexes through maintenance.** Use
`dossier_maintenance rebuild-index --dossiers <dossier>` to rebuild a dossier’s
search index while reusing valid parsed documents.
[Dossier maintenance commands](skills/dossier_maintenance/SKILL.md#operations-and-effects)

## Where to learn more

The guides in the `docs/` folder:

- [Installation and operations](docs/installation-and-operations.md): detailed
  installer modes, environment and model configuration, background services,
  command interfaces, retrieval, maintenance, and tests.
- [Cap table and loan analysis](docs/captable.md): how the cap table skills work,
  with a [plain-language guide to the checks](docs/captable-checks.md) and the
  [design rationale](docs/captable-design.md).
- [CLA term sheet review](docs/cla-review-design.md): the design of `cla_review`.
- [RAG backend requirements](docs/rag-backend-requirements.md) and the
  [Open WebUI and RAGFlow assessment](docs/open-webui-ragflow-assessment.md): a
  comparison from September 2026.

`docs/reviews/` holds dated reviews and pilots. They are records, not instructions.

## Optional Google Drive synchronization

Use the optional rclone helper to share your local application-storage tree
through Google Drive. It synchronizes Markdown as Google Docs and exports
Google Docs back to Markdown. Follow the [rclone guide](rclone-sync/README.md)
to configure the remote and review the dry run before the first sync.
