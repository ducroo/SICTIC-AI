"""The entry of a skill in the central table, and the CLI built from it.

The table itself is `SKILL_REGISTRY` in `skills/skill_registry.py`.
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
    minimum: int | None = None

    cli_type: ClassVar[type] = int
    label: ClassVar[str] = "n"

    def convert(self, value: int) -> int:
        if self.minimum is not None and value < self.minimum:
            raise ValueError(f"{self.option} must be at least {self.minimum}.")
        return value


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


SkillCallable = Callable[..., object]


@dataclass(frozen=True)
class SkillSpec:
    # The workflow, or its "module:function" to import it only when it runs.
    func: SkillCallable | str
    domains: frozenset[str]
    depends_on: tuple[str, ...] = ()
    # "*" means every resolved stage; None means positively absent from Dealum.
    mandatory_stages: frozenset[str | None] = frozenset()
    prepares_sources: bool = False
    # Suppress wildcard defaults for these stages, never explicit selection.
    excluded_mandatory_stages: frozenset[str] = frozenset()
    # False keeps the skill out of every bulk refresh, also when it is named.
    bulk_refresh: bool = True
    summary: str = ""
    # None: the skill still declares its inputs in its CLI and in the harness.
    inputs: tuple[SkillInput, ...] | None = None

    def load(self) -> SkillCallable:
        """Return the workflow function, importing it when needed."""
        if not isinstance(self.func, str):
            return self.func
        module, function = self.func.split(":")
        return getattr(importlib.import_module(module), function)

    def declared_inputs(self) -> tuple[SkillInput, ...]:
        if self.inputs is None:
            raise ValueError("This skill does not declare its inputs in the skill table.")
        return self.inputs

    def arguments(self, values: dict[str, Any]) -> dict[str, Any]:
        """Turn parsed values, keyed by input name, into workflow arguments.

        Raises:
            ValueError: A value is not valid for its input.
        """
        return {item.parameter: item.convert(values[item.name]) for item in self.declared_inputs()}


def build_cli(name: str, spec: SkillSpec) -> typer.Typer:
    """Build the direct command line of a skill, with every input as an option."""
    app = typer.Typer(help=spec.summary)
    logger = get_logger(f"skills.{name}")
    inputs = spec.declared_inputs()

    def main(**values: Any) -> None:
        try:
            arguments = spec.arguments(values)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        result: Any = run_command(
            lambda: spec.load()(**arguments),
            logger=logger,
            error_prefix="Execution failed",
        )
        typer.echo(format_insights(result))

    # Typer reads the options from the signature.
    parameters = []
    for item in inputs:
        flags = [item.option] + ([f"-{item.short}"] if item.short else [])
        parameters.append(inspect.Parameter(
            item.name,
            inspect.Parameter.KEYWORD_ONLY,
            default=typer.Option(... if item.required else item.default, *flags, help=item.help),
            annotation=item.cli_type,
        ))
    setattr(main, "__signature__", inspect.Signature(parameters))
    main.__annotations__ = {item.name: item.cli_type for item in inputs}
    app.command()(main)
    return app
