"""The single definition of a skill, shared by its CLI, the harness and bulk refresh.

A skill describes itself once in `skills/<name>/definition.py`. That module must
stay cheap to import: it names the workflow in `run` instead of importing it.
"""

from __future__ import annotations

import importlib
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, ClassVar

import typer

from lib.cli import format_insights, run_command
from lib.infrastructure.logging import get_logger


@dataclass(frozen=True, kw_only=True)
class SkillInput:
    """One input of a skill. Use a subclass, which sets how a value is read."""

    name: str
    help: str
    # Parameter of the workflow function, when it differs from the name.
    argument: str | None = None
    # One-letter option of the direct CLI.
    short: str | None = None
    required: bool = False
    default: Any = None

    # Type that the command-line parsers accept, and its label in the usage text.
    cli_type: ClassVar[type] = str
    label: ClassVar[str] = "text"

    @property
    def option(self) -> str:
        return "--" + self.name.replace("_", "-")

    @property
    def parameter(self) -> str:
        return self.argument or self.name

    def convert(self, value: Any) -> Any:
        """Turn a parsed command-line value into the workflow's argument.

        Raises:
            ValueError: The value is not valid for this input.
        """
        return value


@dataclass(frozen=True, kw_only=True)
class Text(SkillInput):
    pass


@dataclass(frozen=True, kw_only=True)
class Number(SkillInput):
    cli_type: ClassVar[type] = int
    label: ClassVar[str] = "n"


@dataclass(frozen=True, kw_only=True)
class NameList(SkillInput):
    """Comma-separated names. An empty value counts as not given."""

    label: ClassVar[str] = "a,b"

    def convert(self, value: str | None) -> list[str] | None:
        if value is None or not value.strip():
            return None
        names = [name.strip() for name in value.split(",") if name.strip()]
        if not names:
            raise ValueError(f"{self.option} needs at least one name.")
        return names


@dataclass(frozen=True, kw_only=True)
class SkillDefinition:
    name: str
    summary: str
    # The workflow as "module:function".
    run: str
    inputs: tuple[SkillInput, ...]
    # Bulk refresh: supported dataset domains and prerequisite skills.
    domains: frozenset[str] = frozenset()
    depends_on: tuple[str, ...] = ()

    def load(self) -> Callable[..., Any]:
        """Import and return the workflow function."""
        module, function = self.run.split(":")
        return getattr(importlib.import_module(module), function)

    def arguments(self, values: dict[str, Any]) -> dict[str, Any]:
        """Turn parsed values, keyed by input name, into workflow arguments.

        Raises:
            ValueError: A value is not valid for its input.
        """
        return {item.parameter: item.convert(values[item.name]) for item in self.inputs}

    @property
    def usage(self) -> str:
        """Harness syntax: required inputs by position, the others as options."""
        parts = [f"/{self.name}"]
        parts += [f"<{item.name}>" for item in self.inputs if item.required]
        parts += [f"[{item.option} {item.label}]" for item in self.inputs if not item.required]
        return " ".join(parts)


def build_cli(definition: SkillDefinition) -> typer.Typer:
    """Build the direct command line of a skill, with every input as an option."""
    app = typer.Typer(help=definition.summary)
    logger = get_logger(f"skills.{definition.name}")

    def main(**values: Any) -> None:
        try:
            arguments = definition.arguments(values)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        result = run_command(
            lambda: definition.load()(**arguments),
            logger=logger,
            error_prefix="Execution failed",
        )
        typer.echo(format_insights(result))

    # Typer reads the options from the signature.
    parameters = []
    for item in definition.inputs:
        flags = [item.option] + ([f"-{item.short}"] if item.short else [])
        parameters.append(inspect.Parameter(
            item.name,
            inspect.Parameter.KEYWORD_ONLY,
            default=typer.Option(... if item.required else item.default, *flags, help=item.help),
            annotation=item.cli_type,
        ))
    setattr(main, "__signature__", inspect.Signature(parameters))
    main.__annotations__ = {item.name: item.cli_type for item in definition.inputs}
    app.command()(main)
    return app
