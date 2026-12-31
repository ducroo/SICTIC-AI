import argparse
import asyncio
import inspect
import shlex
from dataclasses import dataclass, replace
from typing import Any, Awaitable, Callable, Dict, List

from lib.infrastructure.errors import InputError
from lib.infrastructure.logging import get_logger
from skills.skill_registry import SKILL_REGISTRY
from skills.skill_spec import SkillInput, SkillSpec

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


def _parser(prog: str) -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog=prog, add_help=False)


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
    parser.add_argument("dossier")
    ns = parser.parse_args(args)
    from lib.datasets.ingestion import sync_datasets

    await sync_datasets([ns.dossier], raise_on_error=True)
    return f"Synced dataset: {ns.dossier}"


async def _dataset_chat(args: List[str]) -> str:
    parser = _parser("/dataset_chat")
    parser.add_argument("dossier")
    parser.add_argument("question", nargs=argparse.REMAINDER)
    ns = parser.parse_args(args)
    if not ns.question:
        raise HarnessUsageError("Error: Missing question.")
    from skills.dataset_chat.dataset_chat import dataset_chat

    question = " ".join(ns.question)
    return await dataset_chat(ns.dossier, question, f"Query: {question}") or ""


def _table_command(name: str, spec: SkillSpec) -> HarnessCommand:
    """Build a slash command from a skill's entry in the skill table."""
    inputs = spec.declared_inputs()

    async def handler(args: List[str]) -> str:
        parser = _parser(f"/{name}")
        for item in inputs:
            _add_argument(parser, item)
        values = vars(parser.parse_args(args))
        for item in inputs:
            if item.words and values[item.name] is not None:
                values[item.name] = " ".join(values[item.name]) if values[item.name] else None
            if item.also_positional and (words := values.pop(f"{item.name}_words")):
                if values[item.name] is not None:
                    raise HarnessUsageError(f"Use either {item.flags[0]} or names without the option, not both.\nUsage: {usage}")
                values[item.name] = " ".join(words)
        try:
            call = spec.bind(values)
        except ValueError as error:
            raise HarnessUsageError(f"{error}\nUsage: {usage}") from error
        try:
            result = call()
            if inspect.isawaitable(result):
                result = await result
        except InputError as error:
            raise HarnessUsageError(f"{error}\nUsage: {usage}") from error
        return spec.format(result)

    usage = " ".join([f"/{name}", *(item.usage for item in inputs)])
    return HarnessCommand(f"/{name}", usage, spec.description, handler)


def _add_argument(parser: argparse.ArgumentParser, item: SkillInput) -> None:
    options: Dict[str, Any] = {"default": item.default}
    if item.cli_type is bool:
        options["action"] = "store_true"
    elif item.cli_type == list[str]:
        options |= {"nargs": "*"} if item.by_position else {"action": "append"}
    else:
        options["type"] = item.cli_type
        if item.words:
            options["nargs"] = "+" if item.required else "*"
        elif item.by_position and not item.required:
            options["nargs"] = "?"
    if item.by_position:
        parser.add_argument(item.name, **options)
    else:
        parser.add_argument(*item.flags, dest=item.name, required=item.required, **options)
    if item.also_positional:
        parser.add_argument(f"{item.name}_words", nargs="*")


def build_registry() -> Dict[str, HarnessCommand]:
    commands = [
        HarnessCommand("/config", "/config", "Load config cache.", _config),
        HarnessCommand("/sync", "/sync <dossier>", "Sync a dossier's datasets into the RAG index.", _sync),
        HarnessCommand("/dataset_chat", "/dataset_chat <dossier> <question>", "Ask a question about a dossier's datasets.", _dataset_chat),
        *(
            _table_command(name, spec)
            for name, spec in SKILL_REGISTRY.items()
            if spec.inputs is not None and spec.harness
        ),
        replace(
            _table_command("captable_analysis", SKILL_REGISTRY["captable"]),
            description=SKILL_REGISTRY["captable_analysis"].description,
        ),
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
