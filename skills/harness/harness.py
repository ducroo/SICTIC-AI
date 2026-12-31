import argparse
import asyncio
import inspect
import shlex
from dataclasses import dataclass
from typing import Awaitable, Callable, Dict, List

from lib.cli import format_insights
from lib.insights import InsightFile
from lib.infrastructure.logging import get_logger
from skills.skill_registry import SKILL_REGISTRY

logger = get_logger(__name__)


Handler = Callable[[List[str]], Awaitable[str]]


class HarnessError(Exception):
    """A slash command that could not run or failed; the message is ready to show to the user."""


class HarnessUsageError(HarnessError):
    """A command that did not run, because it is unknown or its input is invalid."""


@dataclass(frozen=True)
class HarnessCommand:
    name: str
    usage: str
    description: str
    handler: Handler


def _format_result(result) -> str:
    if result is None:
        return ""
    if isinstance(result, tuple):
        parts = [str(item) for item in result if item is not None]
        return "\n\n".join(parts)
    if isinstance(result, dict):
        lines = []
        for key, value in result.items():
            lines.append(f"## {key}\n\n{value}")
        return "\n\n".join(lines)
    if isinstance(result, list):
        if all(isinstance(item, InsightFile) for item in result):
            return format_insights(result)
        rendered = []
        for item in result:
            if hasattr(item, "person_profile_markdown"):
                rendered.append(item.person_profile_markdown)
            else:
                rendered.append(str(item))
        return "\n\n".join(rendered)
    return str(result)


def _parser(prog: str) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog=prog, add_help=False)


def _parse_csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [item.strip() for item in value.split(",") if item.strip()]


async def _config(_: List[str]) -> str:
    from lib.infrastructure.configuration import (
        local_cache_paths,
        load_repository_config,
    )

    config = load_repository_config()
    _, cache_file = local_cache_paths()
    return f"Loaded {len(config)} config sections.\nRESULT_PATH: {cache_file}"


async def _sync(args: List[str]) -> str:
    parser = _parser("/sync")
    parser.add_argument("dataset")
    ns = parser.parse_args(args)
    from lib.datasets.ingestion import sync_datasets

    await sync_datasets([ns.dataset], raise_on_error=True)
    return f"Synced dataset: {ns.dataset}"


async def _dataset_chat(args: List[str]) -> str:
    parser = _parser("/dataset_chat")
    parser.add_argument("dataset")
    parser.add_argument("question", nargs=argparse.REMAINDER)
    ns = parser.parse_args(args)
    if not ns.question:
        raise HarnessUsageError("Error: Missing question.")
    from skills.dataset_chat.dataset_chat import dataset_chat

    question = " ".join(ns.question)
    return _format_result(
        await dataset_chat(ns.dataset, question, f"Query: {question}")
    )


async def _startup_profile(args: List[str]) -> str:
    parser = _parser("/startup_profile")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.startup_profile.startup_profile import startup_profile

    return _format_result(await startup_profile(ns.startup))


async def _startup_sector(args: List[str]) -> str:
    parser = _parser("/startup_sector")
    parser.add_argument("startup")
    parser.add_argument("--provider", default="dealum")
    ns = parser.parse_args(args)
    from skills.startup_sector import startup_sector

    return _format_result(await startup_sector(ns.startup, provider=ns.provider))


async def _startup_traction(args: List[str]) -> str:
    parser = _parser("/startup_traction")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.startup_traction.startup_traction import startup_traction

    return _format_result(await startup_traction(ns.startup))


async def _persons_in_dataset(args: List[str]) -> str:
    parser = _parser("/persons_in_dataset")
    parser.add_argument("dataset")
    ns = parser.parse_args(args)
    from skills.persons_in_dataset.persons_in_dataset import persons_in_dataset
    return _format_result(await persons_in_dataset(ns.dataset))


async def _person_profile(args: List[str]) -> str:
    parser = _parser("/person_profile")
    parser.add_argument("dataset")
    parser.add_argument("person", nargs=argparse.REMAINDER)
    ns = parser.parse_args(args)
    if not ns.person:
        raise HarnessUsageError("Error: Missing person.")
    from skills.person_profile.person_profile import person_profile

    return _format_result(await person_profile(ns.dataset, " ".join(ns.person)))


async def _team_profile(args: List[str]) -> str:
    parser = _parser("/team_profile")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.team_profile.team_profile import team_profile

    return _format_result(await team_profile(ns.startup))


async def _team_profile_revised(args: List[str]) -> str:
    parser = _parser("/team_profile_revised")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.team_profile_revised.team_profile_revised import team_profile_revised

    return _format_result(await team_profile_revised(ns.startup))


async def _investor_profile(args: List[str]) -> str:
    parser = _parser("/investor_profile")
    parser.add_argument("--dataset", "--source-dataset", "-d", dest="source_dataset", default="sictic-members")
    ns = parser.parse_args(args)
    from skills.investor_profile.investor_profile import investor_profile

    return _format_result(await investor_profile(source_dataset=ns.source_dataset))


async def _member_preferences(args: List[str]) -> str:
    parser = _parser("/member_preferences")
    parser.add_argument("--dataset", "-d", default="sictic-members")
    ns = parser.parse_args(args)
    from skills.member_preferences.member_preferences import (
        member_preferences,
        render_member_preferences,
    )

    return render_member_preferences(member_preferences(ns.dataset))


async def _deep_dive_invitation(args: List[str]) -> str:
    parser = _parser("/deep_dive_invitation")
    parser.add_argument("--startup", "-s", nargs="+", required=True)
    parser.add_argument("--founders", nargs="*", default=[])
    parser.add_argument("--investors", nargs="*", default=[])
    ns = parser.parse_args(args)
    from skills.deep_dive_invitation.deep_dive_invitation import (
        deep_dive_invitation,
        parse_people_csv,
    )

    return _format_result(await deep_dive_invitation(
        " ".join(ns.startup),
        founders=parse_people_csv(" ".join(ns.founders)),
        investors=parse_people_csv(" ".join(ns.investors)),
    ))


async def _recruiting(args: List[str]) -> str:
    parser = _parser("/recruiting")
    parser.add_argument("dataset")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--criteria")
    source.add_argument("--criteria-file")
    ns = parser.parse_args(args)
    from pathlib import Path
    from skills.recruiting import recruiting

    criteria = Path(ns.criteria_file).read_text(encoding="utf-8") if ns.criteria_file else ns.criteria
    return _format_result(await recruiting(ns.dataset, criteria))


async def _advocates(args: List[str]) -> str:
    parser = _parser("/advocates")
    parser.add_argument("event")
    parser.add_argument("--description", "-d", required=True)
    ns = parser.parse_args(args)
    from skills.advocates.advocates import advocates

    return _format_result(await advocates(ns.event, ns.description))


async def _suggested_startups(args: List[str]) -> str:
    parser = _parser("/suggested_startups")
    parser.add_argument("--startups", "-s")
    parser.add_argument("--investors", "--investor", "-i", dest="investor")
    parser.add_argument("--max-startups", "-m", type=int, default=16)
    ns = parser.parse_args(args)
    from skills.suggested_startups.suggested_startups import suggested_startups

    return _format_result(await suggested_startups(
        startups=_parse_csv(ns.startups),
        investors=_parse_csv(ns.investor),
        max_startups=ns.max_startups,
    ))


async def _dd_checks(args: List[str]) -> str:
    parser = _parser("/dd_checks")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.dd_checks.dd_checks import dd_checks

    return _format_result(await dd_checks(ns.startup))


async def _dd_priorities(args: List[str]) -> str:
    parser = _parser("/dd_priorities")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.dd_priorities.dd_priorities import dd_priorities

    return _format_result(await dd_priorities(ns.startup))


async def _pitch_deck_review(args: List[str]) -> str:
    parser = _parser("/pitch_deck_review")
    parser.add_argument("dataset")
    ns = parser.parse_args(args)
    from skills.pitch_deck_review.pitch_deck_review import pitch_deck_review

    return _format_result(await pitch_deck_review(ns.dataset))


async def _dataroom_review(args: List[str]) -> str:
    parser = _parser("/dataroom_review")
    parser.add_argument("dataset")
    ns = parser.parse_args(args)
    from skills.dataroom_review.dataroom_review import dataroom_review

    return _format_result(await dataroom_review(ns.dataset))


async def _sha_review(args: List[str]) -> str:
    parser = _parser("/sha_review")
    parser.add_argument("dataset", metavar="startup")
    ns = parser.parse_args(args)
    from skills.sha_review.sha_review import sha_review

    return _format_result(await sha_review(ns.dataset))


async def _captable_build(args: List[str]) -> str:
    parser = _parser("/captable_build")
    parser.add_argument("dataset", metavar="startup")
    parser.add_argument("--fresh", action="store_true")
    ns = parser.parse_args(args)
    from skills.captable_build.captable_build import captable_build

    return _format_result(await captable_build(ns.dataset, fresh=ns.fresh))


async def _captable(args: List[str]) -> str:
    parser = _parser("/captable")
    parser.add_argument("dataset", metavar="startup")
    parser.add_argument("--pre-money", dest="pre_money", type=float)
    parser.add_argument("--investment", type=float)
    parser.add_argument("--fx-rate", dest="fx_rates", action="append")
    parser.add_argument("--currency")
    ns = parser.parse_args(args)
    from skills.captable.captable import (
        captable,
        parse_fx_rates,
    )

    result = await captable(
        ns.dataset,
        pre_money=ns.pre_money,
        investment=ns.investment,
        fx_rates=parse_fx_rates(ns.fx_rates),
        currency=ns.currency,
    )
    return _format_result(result)


async def _submission_ready(args: List[str]) -> str:
    parser = _parser("/submission_ready")
    parser.add_argument("startups", nargs="*")
    ns = parser.parse_args(args)
    from skills.submission_ready.submission_ready import submission_ready

    result = await submission_ready(ns.startups or None)
    return _format_result(result)


async def _cla_review(args: List[str]) -> str:
    parser = _parser("/cla_review")
    parser.add_argument("dataset", metavar="startup")
    parser.add_argument("--document")
    parser.add_argument("--ticket", type=float)
    parser.add_argument("--fresh", action="store_true")
    ns = parser.parse_args(args)
    from skills.cla_review.cla_review import cla_review

    return _format_result(
        await cla_review(
            ns.dataset, document=ns.document, ticket=ns.ticket, fresh=ns.fresh,
        )
    )


async def _dealum_import(args: List[str]) -> str:
    parser = _parser("/dealum_import")
    parser.add_argument("startup")
    ns = parser.parse_args(args)
    from skills.dealum_import.dealum_import import dealum_import

    result = await dealum_import(ns.startup)
    if not result.application_found:
        return f"No Dealum application found for {ns.startup}."
    return (
        f"Imported {result.dataset_slug}: changed={result.changed}, "
        f"downloaded={result.downloaded_files}, skipped={result.skipped_files}, "
        f"step={result.step}\n"
        f"APPLICATION_PATH: {result.application_path}\n"
        f"MANIFEST_PATH: {result.manifest_path}"
    )


async def _import_companyresearch(args: List[str]) -> str:
    from dataclasses import asdict
    import json
    from skills.import_companyresearch import import_companyresearch

    parser = _parser("/import_companyresearch")
    parser.add_argument("startup", nargs="?")
    parser.add_argument("--uid")
    parser.add_argument("--company-name")
    ns = parser.parse_args(args)
    results = await import_companyresearch(ns.startup, uid=ns.uid, company_name=ns.company_name)
    return json.dumps([asdict(result) for result in results], ensure_ascii=False, indent=2)


def _table_command(name: str) -> HarnessCommand:
    """Expose a skill whose inputs are in the skill table as a slash command.

    Required inputs are given by position, the others as options.
    """
    spec = SKILL_REGISTRY[name]
    required = [item for item in spec.declared_inputs() if item.required]
    optional = [item for item in spec.declared_inputs() if not item.required]
    usage = " ".join([
        f"/{name}",
        *(f"<{item.name}>" for item in required),
        *(f"[{item.option} {item.label}]" for item in optional),
    ])

    async def handler(args: List[str]) -> str:
        parser = _parser(f"/{name}")
        for item in required:
            parser.add_argument(item.name, type=item.cli_type)
        for item in optional:
            parser.add_argument(item.option, dest=item.name, type=item.cli_type, default=item.default)
        values = vars(parser.parse_args(args))
        try:
            arguments = spec.arguments(values)
        except ValueError as error:
            raise HarnessUsageError(f"{error}\nUsage: {usage}") from error
        result = spec.load()(**arguments)
        return _format_result(await result if inspect.isawaitable(result) else result)

    return HarnessCommand(f"/{name}", usage, spec.summary, handler)


def build_registry() -> Dict[str, HarnessCommand]:
    commands = [
        HarnessCommand("/config", "/config", "Load config cache.", _config),
        HarnessCommand("/sync", "/sync <dataset>", "Sync one dataset into the RAG index.", _sync),
        HarnessCommand("/dataset_chat", "/dataset_chat <dataset> <question>", "Ask a dataset question.", _dataset_chat),
        HarnessCommand("/startup_profile", "/startup_profile <startup>", "Generate a startup profile.", _startup_profile),
        HarnessCommand("/startup_sector", "/startup_sector <startup> [--provider dealum]", "Classify with one provider taxonomy.", _startup_sector),
        HarnessCommand("/startup_traction", "/startup_traction <startup>", "Summarize commercial traction.", _startup_traction),
        HarnessCommand("/persons_in_dataset", "/persons_in_dataset <dataset>", "Discover the editable person roster.", _persons_in_dataset),
        HarnessCommand("/person_profile", "/person_profile <dataset> <person>", "Generate a person profile.", _person_profile),
        HarnessCommand("/team_profile", "/team_profile <startup>", "Generate a team profile.", _team_profile),
        HarnessCommand("/team_profile_revised", "/team_profile_revised <startup>", "Assess team checklists and synthesize each category.", _team_profile_revised),
        HarnessCommand("/investor_profile", "/investor_profile [--dataset dataset]", "Build investor profiles.", _investor_profile),
        _table_command("expert_search"),
        _table_command("potential_investors"),
        HarnessCommand(
            "/member_preferences",
            "/member_preferences [--dataset sictic-members]",
            "Return member communication preferences.",
            _member_preferences,
        ),
        HarnessCommand(
            "/deep_dive_invitation",
            "/deep_dive_invitation --startup name [--founders contacts] [--investors contacts]",
            "Create a review-only deep-dive invitation draft.",
            _deep_dive_invitation,
        ),
        HarnessCommand("/recruiting", '/recruiting <dataset> [--criteria-file <path>]', "Assess recruitment applicants.", _recruiting),
        HarnessCommand("/advocates", '/advocates <event> --description "..."', "Rank event advocates.", _advocates),
        HarnessCommand("/suggested_startups", "/suggested_startups --startups a,b --investors x,y", "Suggest startups for investors.", _suggested_startups),
        HarnessCommand(
            "/submission_ready",
            "/submission_ready [startups ...]",
            "Check in-scope application completeness and eligibility.",
            _submission_ready,
        ),
        HarnessCommand("/dd_checks", "/dd_checks <startup>", "Run due-diligence checks.", _dd_checks),
        HarnessCommand("/dd_priorities", "/dd_priorities <startup>", "Prioritize an existing DD checks report.", _dd_priorities),
        HarnessCommand("/pitch_deck_review", "/pitch_deck_review <dataset>", "Review a pitch deck against the published SICTIC criteria.", _pitch_deck_review),
        HarnessCommand("/dataroom_review", "/dataroom_review <dataset>", "Review a data-room dossier against SICTIC due-diligence document topics.", _dataroom_review),
        HarnessCommand("/sha_review", "/sha_review <startup>", "Review a startup Shareholders' Agreement.", _sha_review),
        HarnessCommand("/captable_build", "/captable_build <startup> [--fresh]", "Build consolidated cap-table/CLA JSON.", _captable_build),
        HarnessCommand("/captable", "/captable <startup> [--pre-money x] [--investment y] [--fx-rate CUR=RATE ...]", "Capitalization data, scenarios and commentary as Markdown.", _captable),
        HarnessCommand("/captable_analysis", "/captable_analysis <startup>", "Compatibility alias for /captable.", _captable),
        HarnessCommand("/cla_review", "/cla_review <startup> [--document f] [--ticket n] [--fresh]", "Review one CLA term sheet from the lender's side.", _cla_review),
        HarnessCommand("/dealum_import", "/dealum_import <startup>", "Import startup data from Dealum.", _dealum_import),
        HarnessCommand("/import_companyresearch", "/import_companyresearch [startup] [--uid UID] [--company-name NAME]", "Import CompanyResearch or collect pending reports.", _import_companyresearch),
    ]
    return {cmd.name: cmd for cmd in commands}


def help_text(registry: Dict[str, HarnessCommand] | None = None) -> str:
    registry = registry or build_registry()
    lines = ["Available commands:", ""]
    lines.append("/help")
    lines.append("/exit")
    for command in registry.values():
        lines.append(f"{command.usage} - {command.description}")
    return "\n".join(lines)


async def execute_command(line: str | list[str], registry: Dict[str, HarnessCommand] | None = None) -> str:
    """Run command text or shell-parsed tokens without reparsing tokens.

    Raises:
        HarnessUsageError: The command is unknown or its input is invalid.
        HarnessError: The command failed.
    """
    registry = registry or build_registry()
    if isinstance(line, list):
        parts = list(line)
        stripped = parts[0] if len(parts) == 1 else ""
    else:
        stripped = line.strip()
        try:
            # Only double quotes group text; apostrophes in natural-language
            # queries (e.g. "What's ...") must not open a quote.
            lexer = shlex.shlex(stripped, posix=True)
            lexer.quotes = '"'
            lexer.whitespace_split = True
            lexer.commenters = ""
            parts = list(lexer)
        except ValueError as e:
            raise HarnessUsageError(f"Parse error: {e}") from e
    if not parts:
        return ""
    if stripped in {"/help", "help"}:
        return help_text(registry)
    if stripped in {"/exit", "exit", "quit"}:
        return "__EXIT__"
    if not parts[0].startswith("/"):
        raise HarnessUsageError("Use slash commands. Type /help for available commands.")

    command_name, args = parts[0], parts[1:]
    command = registry.get(command_name)
    if not command:
        raise HarnessUsageError(f"Unknown command: {command_name}\nType /help for available commands.")

    try:
        return await command.handler(args)
    except SystemExit as e:
        raise HarnessUsageError(
            f"Invalid arguments for {command_name}. Exit code: {e.code}\nUsage: {command.usage}"
        ) from e
    except HarnessUsageError:
        raise
    except Exception as e:
        logger.error(f"Harness command failed ({command_name}): {e}")
        raise HarnessError(f"Error: {e}") from e


async def dispatch_command(line: str | list[str], registry: Dict[str, HarnessCommand] | None = None) -> str:
    """Run a command like execute_command, but return a failure as readable text.

    For interactive use. Callers that must detect failures use execute_command.
    """
    try:
        return await execute_command(line, registry)
    except HarnessError as error:
        return str(error)


async def run_repl() -> None:
    try:
        registry = build_registry()
        print("SICTIC-AI harness. Type /help for commands, /exit to quit.")
        while True:
            try:
                line = input("> ")
            except (EOFError, KeyboardInterrupt):
                print()
                return
            output = await dispatch_command(line, registry)
            if output == "__EXIT__":
                return
            if output:
                print(output)
    finally:
        from lib.litellm_cleanup import close_litellm_sessions

        await close_litellm_sessions()


def run() -> None:
    asyncio.run(run_repl())
