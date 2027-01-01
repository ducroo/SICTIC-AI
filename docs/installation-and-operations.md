# Installation and operations

This guide contains the detailed setup and operational material intentionally
kept out of the main README.

## Install with your AI agent

Start your agent and send it this prompt:

```text
Install SICTIC-AI for me using its default local setup.

Before running commands, ask me exactly one question:
“Which exact local folder should contain the SICTIC-AI repository?
For example: /Users/you/SICTIC-AI”

After the initial folder question, ask me again only if:
- the selected folder cannot be used safely;
- installing a system prerequisite requires my authorization;
- the operating system cannot support the default setup; or
- setup fails and there are multiple materially different ways to proceed.

Do not configure Google Drive synchronization, hosted model providers, API
keys, or other optional integrations. Mention them only after the local
installation succeeds.

After I answer, continue autonomously:

1. Check whether the operating system is macOS, Linux, or WSL2.
2. Check the tools needed to clone the repository:
   - on macOS, first check whether Homebrew is installed, then check Git;
     install either one if missing
   - on Ubuntu, Debian, or WSL2, check Git, curl, and wget; install any that are
     missing using apt
3. Clone https://github.com/ducroo/SICTIC-AI into the folder I selected. If
   that folder already contains the correct repository, reuse it after
   verifying its Git remote. Never overwrite an unrelated or modified folder.
4. Read docs/installation-and-operations.md and use its platform and
   installer instructions for the following steps.
5. Check for Miniforge/Conda and Ollama. Install either one if missing using the
   documented platform commands.
6. Run the installer without copying skills to an agent skills directory, using
   these defaults:
   - REPO_PATH: the selected repository folder
   - LOCAL_STORAGE_PATH: <REPO_PATH>/local_storage
   - LOCAL_DATA_PATH: <REPO_PATH>
   - accept the installer's default local models, URLs, and service settings
7. Start Ollama and Qdrant with ./launch.sh start and confirm that both services
   are running. Allow the launcher to pull configured Ollama models that are
   missing, but do not delete or reinstall models that are already present.
8. Run the test suite and the skill harness help command to verify the setup.
9. Report what was installed, the important paths, and one example command for
   running a user-facing skill.

Do not modify tracked repository source files as part of installation.
```

This prompt deliberately installs local models, so it does not require an API
account or send startup data to a hosted LLM provider.

## Runtime requirements

SICTIC-AI supports macOS, Linux, and WSL2. Install Git and Conda for your
platform. The macOS commands below assume [Homebrew](https://brew.sh/) is
installed. You can run the toolkit directly or use it with a coding agent
such as OpenClaw, Claude Code, Codex, or Gemini.

### Install Miniforge

On macOS:

```bash
brew install --cask miniforge
conda init zsh                 # or bash
exec $SHELL
```

On Ubuntu, Debian, or WSL2:

```bash
sudo apt update && sudo apt install -y git curl wget
wget "https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-$(uname)-$(uname -m).sh"
bash Miniforge3-*.sh
conda init bash
exec $SHELL
```

Install Ollama if you plan to use the local `ollama/...` models provided as the
defaults in `.env-template`:

```bash
# macOS
brew install ollama

# Linux or WSL2
curl -fsSL https://ollama.com/install.sh | sh
```

Qdrant does not require a separate installation. `./launch.sh start` downloads
the matching binary into `qdrant/` and uses `qdrant_data/` for its local data.

## Run the installer

```bash
./install.sh
```

The installer creates or updates the `sictic-env` Conda environment, registers
the repository on its Python import path, optionally copies skills into an
agent's skills directory, and configures `.env`.

Use repository-only mode if you do not want copied skills. At the installed
skills prompt, enter `none` or accept `[none]`. You can still invoke every skill
through the repository's Python commands.

Useful options:

```bash
./install.sh --target /absolute/path/to/agent/skills
./install.sh --rebuild-env
./install.sh --skip-env
./install.sh --non-interactive
```

Each installed skill includes the source repository and skill-document locations.
Follow repository references from the source documents. Before editing repository
code, read the source repository's `AGENTS.md`; installation does not copy those
working instructions into the agent's general configuration directory.

### Update the toolkit

After every update of the toolkit, run the installer again. If your agent uses
copied skills, pass their directory as the target:

```bash
git switch main
git pull --ff-only origin main
./install.sh --target /absolute/path/to/agent/skills
```

The copies hold the skills' code as well as their `SKILL.md` files, and `git pull`
doesn't update them. An agent with old copies follows outdated instructions, and its
skills may fail to start. The installer backs up the old copies first. It leaves
copies of skills that the toolkit no longer has in place; remove those yourself. If
your agent keeps a list of allowed skills, add new ones there.

## Environment configuration

The main path variables are documented in the README. Other important groups
are:

- `LLM_*`: primary text-generation model, endpoint, and API key.
- `VLM_*`: image and chart interpretation model, endpoint, and API key.
- `EMBEDDING_*`: semantic-search embedding model, endpoint, and API key.
- `QDRANT_HOST`: Qdrant service URL.
- `OLLAMA_HOST`: local Ollama service URL.
- `RANKED_LLMS`: preferred model order when reusing existing insights.
- `RERANK_*`: optional cross-encoder that rescores retrieved chunks, its
  endpoint, and API key. Blank `RERANK_MODEL` disables reranking.
- `RETRIEVAL_*`: how wide retrieval runs and how much of an answer one document
  may occupy. See [Retrieval](#retrieval).
- `LOG_LEVEL`: verbosity of the application log `logs/sictic-ai.log`, INFO by
  default. The file rotates at 10 MB and five backups are kept.

The complete set and its local defaults are in `.env-template`. Optional Google
Drive synchronization is configured independently under `rclone-sync/`; it is
not part of the application environment or installer.

### Switching models

The bundled local models make the default installation widely accessible, but
more capable models are available if your hardware or budget permits. Local
options include the [Gemma 4](https://ollama.com/library/gemma4) and
[Qwen 3.6](https://ollama.com/library/qwen3.6) families through Ollama; cloud
options include `gpt-6-luna` through the OpenAI API. Larger local models
generally require substantially more memory and disk space.

The example below switches text generation to OpenAI while retaining the local
vision and embedding models. Other local models and cloud providers follow a
similar route: select the model and configure its endpoint and API key when
required.

To use `gpt-6-luna`:

1. Create an account at [platform.openai.com](https://platform.openai.com/),
   configure billing, and create an
   [API key](https://platform.openai.com/api-keys).
2. Replace these values in `.env`:

```dotenv
LLM_MODEL=openai/gpt-6-luna
LLM_BASE_URL=
LLM_API_KEY=your-api-key
```

Treat the API key like a password: never commit or share your `.env` file. The
model name and API-key workflow are documented in the
[official OpenAI model documentation](https://developers.openai.com/api/docs/models/gpt-6-luna)
and [API quickstart](https://platform.openai.com/docs/quickstart).

## Background services

```bash
./launch.sh start
./launch.sh status
./launch.sh stop
```

The launcher starts Qdrant and, when an `ollama/...` model is configured,
Ollama. It also pulls missing models referenced by `LLM_MODEL`, `VLM_MODEL`, and
`EMBEDDING_MODEL`.

Qdrant startup is serialized with a lock tied to the repository's
`qdrant_data/` directory. The launcher waits for the configured `QDRANT_HOST`
to become ready before reporting success and preserves previous output in
`logs/qdrant.log`. `./launch.sh status qdrant` distinguishes a ready service,
a process that is still starting, a stale PID, and an externally managed
service. It refuses to start a second local Qdrant process when an existing
process or storage lock is detected.

The readiness wait defaults to 600 seconds and polls every two seconds. Large
installations can override these values for a single launch:

```bash
QDRANT_START_TIMEOUT=1800 QDRANT_START_INTERVAL=5 ./launch.sh start qdrant
```

If the timeout expires while Qdrant is still running, the launcher leaves the
process, PID, and storage lock intact for inspection rather than risking a
second start.

## Command interfaces

Use the harness for stable user-facing slash commands:

```bash
conda run -n sictic-env python -m skills.harness /startup_profile SpaceX
conda run -n sictic-env python -m skills.harness /dd_checks SpaceX
conda run -n sictic-env python -m skills.harness /dataset_chat SpaceX "What are the main risks?"

# Cap table / CLA pipeline (typer CLIs, see docs/captable.md):
conda run -n sictic-env python -m skills.captable_build build --startup spacex
conda run -n sictic-env python -m skills.captable run --startup spacex
```

Start the interactive harness with `--no-capture-output` so Conda keeps stdin
open:

```bash
conda run -n sictic-env --no-capture-output python -m skills.harness
```

Administrative skills with their own command-line options are invoked directly:

```bash
conda run -n sictic-env python -m skills.bulk_refresh --dossiers spacex --skills startup_profile
conda run -n sictic-env python -m skills.dealum_import "Example Startup"
conda run -n sictic-env python -m skills.dossier_maintenance diagnose
```

Consult each skill's `SKILL.md` for its current arguments and examples.
Ordinary shell quoting handles multiword values. When passing skill options
separately, put `--` before the slash command. Whole-command quoting also remains
supported, for example:

```bash
conda run -n sictic-env python -m skills.harness /team_profile "Example Startup"
conda run -n sictic-env python -m skills.harness -- /advocates "Example Event" --description "Startup financing panel"
conda run -n sictic-env python -m skills.harness '/advocates "Example Event" --description "Startup financing panel"'
```

The harness reports ordinary workflow failures as error text; its process exit
code alone is not a business-success guarantee. Use direct skill CLIs when
automation needs their documented exit behavior.

## Google Drive synchronization with rclone

All skills read and write the local filesystem below `LOCAL_STORAGE_PATH`.
Google Drive synchronization is an optional external operation and never runs
inside a skill or through the installer.

Install rclone, create and authenticate a Google Drive remote with
`rclone config`, then run:

```bash
./rclone-sync/configure.sh
./rclone-sync/rclone-sync.sh bootstrap-dry-run
./rclone-sync/rclone-sync.sh bootstrap
```

The guided configuration stores machine-specific paths in the gitignored
`rclone-sync/config.env`. The sync helper keeps its durable bisync listings
under `rclone-sync/state/`, immutable run logs under `rclone-sync/logs/`, and a
continuous operational log under `logs/rclone.log`.

Routine commands are:

```bash
./rclone-sync/rclone-sync.sh dry-run
./rclone-sync/rclone-sync.sh sync
```

The helper imports Markdown as native Google Docs and exports native Google
Docs as Markdown. It also uses access-marker, delete-limit, non-overlap, and
conflict-copy safeguards. Read `rclone-sync/README.md` before bootstrap; rclone
bisync is stateful, and an incorrect resync direction can overwrite the wrong
version.

## Retrieval

Search over a data room runs in three stages.

**1. Hybrid retrieval.** Every question is matched twice against the same Qdrant
collection: once as a dense embedding, and once as BM25 keyword terms. Qdrant
fuses the two rankings with reciprocal rank fusion. The dense side handles
paraphrases, and the BM25 side handles the exact strings that matter in a data
room and that a small local embedding model tends to blur, such as
`Inventionsabtretungserklärung`, `Art. 332 OR`, or a specific patent number.
BM25 needs no extra model or service: Qdrant computes the inverse document
frequency itself, so only term frequencies are stored alongside each chunk.

**2. Optional reranking.** When `RERANK_MODEL` is set, a cross-encoder rescores
the retrieved candidates by reading the question and the chunk together. This is
off by default. A local reranker keeps confidential documents on the machine,
for example a self-hosted [Infinity](https://github.com/michaelfeil/infinity)
server:

```bash
RERANK_MODEL="infinity/BAAI/bge-reranker-v2-m3"
RERANK_BASE_URL=http://localhost:7997
```

If the reranker is unreachable or fails, retrieval keeps the fusion order and
logs a warning, so search never breaks because of it.

**3. Diversification.** Retrieval runs wider than the requested chunk count
(`RETRIEVAL_CANDIDATE_MULTIPLIER`) and then caps how much of the answer a single
document may occupy (`RETRIEVAL_MAX_DOCUMENT_SHARE`). This stops one long
document, such as a 200-page shareholder agreement, from filling the whole
context and hiding the cap table. Chunks above the cap are demoted rather than
dropped, so the requested number of chunks is still returned.

### Oversized PDF pages

Before Docling conversion, pages whose longest side exceeds 1,440 PDF points
are proportionally scaled in a temporary PDF. This bounds OCR images while
preserving vector content, text, page rotation and the visible crop. Original
source files are unchanged; ordinary pages are not scaled. The temporary copy
is removed after conversion, including on failure. Scaling is logged, and
Pillow's image-size protections remain enabled.

### Tables and spreadsheets

A table that does not fit in one chunk loses its header on the first cut, and
every chunk after that is a block of cells no model can attribute to a column.
Chunking is therefore table-aware. A table larger than one chunk is normally split
on row boundaries, with its detected header repeated. A single row that exceeds
the available chunk budget is split into smaller pieces. Because each
chunk re-spends part of its budget on that header, tables use a larger chunk
size than prose. This applies wherever tables come from: worksheets, CSV
exports, and tables embedded in PDFs and Word documents.

Tables small enough to survive intact are left alone, inside the prose that
surrounds them, since the sentence before a short table is usually what explains
it.

Where a table carries a GitHub-style separator row, that row identifies the
header and is trusted. Otherwise the header is inferred, because workbooks
routinely stack title and grouping rows above the row that actually names the
columns. A header is recognised by how much more label-like it is than the rows
beneath it, not by an absolute score: a sheet that is simply a column of labelled
values has no header at all, and must not have one of its value rows promoted
into every chunk.

Workbooks are not converted by Docling. They are read directly with `openpyxl`
(or `xlrd` for legacy `.xls`), which keeps hidden rows, hidden columns, hidden
sheets and formula error cells out of the index, and writes one Markdown table
per visible worksheet. Values are rendered the way a reader would write them, so
a share price becomes `15.15` rather than `15.151515151515152`, a
percent-formatted cell becomes `24.69%` rather than `0.24685415429152754`, and a
date becomes `2026-01-19`. Chunks from a workbook are cited by sheet name
instead of a page number.

### Upgrading an existing index

Check the current index with dossier maintenance. The adapter can reconcile
legacy layouts during initialization, so diagnostics are not guaranteed to be
free of initialization side effects. A rebuild uses the configured
embedding model:

```bash
conda run -n sictic-env python -m skills.dossier_maintenance rebuild-index --dossier example
```

This resets the selected dossier's tenant and its indexing checkpoints, then runs
normal synchronization. The reset preserves parsed Markdown. Synchronization can
still reparse changed sources, missing output or changed parser configuration.
Use `--no-sync` to stop after the reset. It does not intentionally delete other
tenants in the shared collection.

## Dossier maintenance

```bash
python -m skills.dossier_maintenance diagnose
python -m skills.dossier_maintenance prune
python -m skills.dossier_maintenance prune --apply
python -m skills.dossier_maintenance migrate-startup-dossiers
python -m skills.dossier_maintenance rebuild-index --dossier example
```

Pruning is a dry run unless `--apply` is supplied. Deletion and generated-dossier
reconciliation have different defaults and scopes; consult the
[dossier maintenance operations table](../skills/dossier_maintenance/SKILL.md#operations-and-effects)
before using them. See [Retrieval](#retrieval) for rebuild behavior.

## Tests

```bash
conda run -n sictic-env python -m pytest -q
```

The default suite uses isolated local storage and mocked external services.
Opt-in live tests require their external services and dossiers:

```bash
SICTIC_RUN_LIVE_SMOKE=1 conda run -n sictic-env python -m pytest -q -m live
```

Live tests that need dossiers are skipped unless `SICTIC_LIVE_STORAGE` and
`SICTIC_LIVE_RUNTIME` name the storage folders to use, in the layout of
`LOCAL_STORAGE_PATH` and `LOCAL_DATA_PATH`. They use the models and services from
`.env`. The expert search test takes its cases from `SICTIC_LIVE_EXPERT_CASES`,
and the person profile test takes its case from the `SICTIC_LIVE_PERSON_*` variables.

These two tests run the real skills in those folders. They can synchronize parsed
documents and the search index, and save or replace generated profiles. They do not
change manual files, import from Dealum or scrape LinkedIn. Point them at a copy to
keep the real dossiers untouched; the search index in `QDRANT_HOST` is still shared.

### Qdrant legacy migration

For an explicit inventory and reviewed application, use
`python -m skills.dossier_maintenance migrate --only qdrant_layout`, then
`python -m skills.dossier_maintenance migrate --apply --plan PATH`.
See the [inventory, backup and recovery workflow](../skills/dossier_maintenance/references/migrations.md).

The adapter retains compatibility with the old collection-per-dataset layout.
When it finds exact legacy collections belonging to known dossiers, it prepares
the shared collection, resets their indexing metadata and removes those legacy
collections. Synchronize the affected dossiers to rebuild their indexes.
A warning identifies this work when it actually occurs; the calendar alone must
not fail the test suite or disable migration for an older installation.

Before removing this compatibility path, verify every maintained installation
(including the Mac mini and cloud hosts) uses the shared collections, has no
remaining known legacy collections, and has successfully rebuilt its indexes.
Then remove the migration code and update its regression coverage together.
Until that operational audit is complete, retain the migration and its tests.
