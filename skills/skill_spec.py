"""The entry of a skill in the central table, and the CLI built from it.

The table itself is `SKILL_REGISTRY` in `skills/skill_registry.py`.
"""

from __future__ import annotations

import importlib
import inspect
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

import typer

from lib.cli import format_insights, run_command
from lib.infrastructure.logging import get_logger


def _load(reference: str) -> Callable[..., Any]:
    """Import and return the function that "module:function" names."""
    module, function = reference.split(":")
    return getattr(importlib.import_module(module), function)


@dataclass(frozen=True, kw_only=True)
class SkillInput:
    """One input of a skill. Use a subclass, which sets how a value is read."""

    name: str
    help: str
    # Parameter of the workflow function, when it differs from the name.
    argument: str | None = None
    # One-letter option.
    short: str | None = None
    # Older option spellings that keep working, such as "--dataset".
    aliases: tuple[str, ...] = ()
    required: bool = False
    default: Any = None
    # Placeholder in the harness usage text.
    label: str | None = None
    # The harness takes the value by position. Default: when it is required.
    positional: bool | None = None
    # The caller must give a value although the workflow has a default.
    explicit: bool = False
    # The harness also takes the value as words by position, an older syntax.
    also_positional: bool = False
    # The harness joins several unquoted words into one value. Not for an option of a
    # skill with a value by position: the option would take that value as well.
    words: bool = False

    # Type that the command-line parsers accept, and the default placeholder.
    cli_type: ClassVar[Any] = str
    placeholder: ClassVar[str] = "text"

    @property
    def flags(self) -> list[str]:
        """Every option spelling, the canonical one first."""
        option = "--" + self.name.replace("_", "-")
        return [option, *([f"-{self.short}"] if self.short else []), *self.aliases]

    @property
    def parameter(self) -> str:
        return self.argument or self.name

    @property
    def by_position(self) -> bool:
        return self.required if self.positional is None else self.positional

    @property
    def usage(self) -> str:
        """How the harness usage text shows this input."""
        required = self.required or self.explicit
        if self.by_position:
            return f"<{self.name}>" if required else f"[{self.name}]"
        text = f"{self.flags[0]} {self.label or self.placeholder}"
        return text if required else f"[{text}]"

    def convert(self, value: Any) -> Any:
        """Turn a parsed command-line value into the workflow's argument.

        Raises:
            ValueError: The value is not valid for this input.
        """
        return value


@dataclass(frozen=True, kw_only=True)
class Text(SkillInput):
    # Allowed values, compared without case.
    choices: tuple[str, ...] = ()

    def convert(self, value: str | None) -> str | None:
        if value is None or not self.choices:
            return value
        if value.lower() not in self.choices:
            raise ValueError(f"{self.flags[0]} must be one of: {', '.join(self.choices)}.")
        return value.lower()


@dataclass(frozen=True, kw_only=True)
class TextFile(SkillInput):
    """The path of a UTF-8 text file; the workflow receives its contents."""

    placeholder: ClassVar[str] = "path"

    def convert(self, value: str | None) -> str | None:
        if value is None:
            return None
        if not Path(value).is_file():
            raise ValueError(f"{self.flags[0]} is not a file: {value}")
        return Path(value).read_text(encoding="utf-8")


@dataclass(frozen=True, kw_only=True)
class Parsed(SkillInput):
    """Text that a function, named as "module:function", turns into the argument."""

    parser: str

    def convert(self, value: Any) -> Any:
        return None if value is None else _load(self.parser)(value)


@dataclass(frozen=True, kw_only=True)
class ParsedList(Parsed):
    """A repeatable option whose values are parsed together."""

    cli_type: ClassVar[Any] = list[str]

    def convert(self, value: Any) -> Any:
        return _load(self.parser)(list(value)) if value else None


@dataclass(frozen=True, kw_only=True)
class Number(SkillInput):
    minimum: int | None = None

    cli_type: ClassVar[Any] = int
    placeholder: ClassVar[str] = "n"

    def convert(self, value: int) -> int:
        if self.minimum is not None and value < self.minimum:
            raise ValueError(f"{self.flags[0]} must be at least {self.minimum}.")
        return value


@dataclass(frozen=True, kw_only=True)
class Decimal(SkillInput):
    cli_type: ClassVar[Any] = float
    placeholder: ClassVar[str] = "n"


@dataclass(frozen=True, kw_only=True)
class Flag(SkillInput):
    default: Any = False
    cli_type: ClassVar[Any] = bool

    @property
    def usage(self) -> str:
        return f"[{self.flags[0]}]"


@dataclass(frozen=True, kw_only=True)
class TextList(SkillInput):
    """Repeated values, taken literally. The harness accepts several by position."""

    cli_type: ClassVar[Any] = list[str]

    @property
    def usage(self) -> str:
        return f"[{self.name} ...]" if self.by_position else super().usage

    def convert(self, value: list[str] | None) -> list[str] | None:
        return list(value) if value else None


@dataclass(frozen=True, kw_only=True)
class NameList(SkillInput):
    """Comma-separated names.

    A blank value is an error, because omitting the names often selects everyone:
    an empty shell variable must not start that work.
    """

    # Treat a blank value as omitted instead.
    allow_blank: bool = False
    # "all" selects everyone; the workflow receives None.
    allow_all: bool = False

    placeholder: ClassVar[str] = "x,y"

    def convert(self, value: str | None) -> list[str] | None:
        if value is None or (self.allow_blank and not value.strip()):
            return None
        names = _split_names(self, [value])
        if self.allow_all and "all" in [name.casefold() for name in names]:
            if len(names) > 1:
                raise ValueError(f"{self.flags[0]} takes either 'all' or names.")
            return None
        return names


@dataclass(frozen=True, kw_only=True)
class RepeatedNameList(SkillInput):
    """Comma-separated names in an option that can also be repeated. Blank is an error."""

    cli_type: ClassVar[Any] = list[str]
    placeholder: ClassVar[str] = "x,y"

    def convert(self, value: list[str] | None) -> list[str] | None:
        return _split_names(self, value) if value else None


def _split_names(item: SkillInput, values: list[str]) -> list[str]:
    names = [name.strip() for value in values for name in value.split(",") if name.strip()]
    if not names:
        raise ValueError(f"{item.flags[0]} needs at least one name.")
    return names


SkillCallable = Callable[..., Any]


@dataclass(frozen=True)
class SkillSpec:
    # The workflow as "module:function", imported only when it runs. None: the
    # skill has no single workflow, such as a tool with subcommands.
    func: SkillCallable | str | None = None
    domains: frozenset[str] = frozenset()
    depends_on: tuple[str, ...] = ()
    # "*" means every resolved stage; None means positively absent from Dealum.
    mandatory_stages: frozenset[str | None] = frozenset()
    prepares_sources: bool = False
    # Suppress wildcard defaults for these stages, never explicit selection.
    excluded_mandatory_stages: frozenset[str] = frozenset()
    # False keeps the skill out of every bulk refresh, also when it is named.
    bulk_refresh: bool = True
    summary: str = ""
    # What the skill does outside the repository's own storage and index, beyond
    # reading and model calls: email it sends, or work it orders elsewhere.
    side_effects: str = ""
    # None: the skill declares its inputs in its own CLI only.
    inputs: tuple[SkillInput, ...] | None = None
    # False keeps a skill with inputs out of the harness.
    harness: bool = True
    # "module:function" that turns a result other than insight files into text.
    render: str | None = None

    @property
    def description(self) -> str:
        """The summary for people and agents, with the side effects."""
        return f"{self.summary} Side effects: {self.side_effects}" if self.side_effects else self.summary

    def load(self) -> SkillCallable:
        """Return the workflow function, importing it when needed."""
        if self.func is None:
            raise ValueError("This skill has no workflow function in the skill table.")
        return _load(self.func) if isinstance(self.func, str) else self.func

    def declared_inputs(self) -> tuple[SkillInput, ...]:
        if self.inputs is None:
            raise ValueError("This skill does not declare its inputs in the skill table.")
        return self.inputs

    def bind(self, values: dict[str, Any]) -> Callable[[], Any]:
        """Convert parsed values, keyed by input name, and return the call to make.

        Raises:
            ValueError: A value is not valid for its input.
        """
        positional = []
        named: dict[str, Any] = {}
        given: dict[str, SkillInput] = {}
        for item in self.declared_inputs():
            if item.explicit and values[item.name] is None:
                raise ValueError(f"{item.flags[0]} is required. {item.help}")
            value = item.convert(values[item.name])
            if item.required:
                positional.append(value)
                continue
            if value is not None:
                # Two inputs can be alternatives for the same argument.
                if item.parameter in given:
                    raise ValueError(f"Use either {given[item.parameter].flags[0]} or {item.flags[0]}.")
                given[item.parameter] = item
            if item.parameter not in named or value is not None:
                named[item.parameter] = value
        return lambda: self.load()(*positional, **named)

    def format(self, result: Any) -> str:
        """Turn the workflow's result into command-line output."""
        return _load(self.render)(result) if self.render else format_insights(result)


def build_cli(name: str, spec: SkillSpec, *, command: str | None = None) -> typer.Typer:
    """Build the direct command line of a skill, with every input as an option.

    With command, the options belong to that subcommand.
    """
    app = typer.Typer(help=spec.description)
    logger = get_logger(f"skills.{name}")
    inputs = spec.declared_inputs()

    def main(**values: Any) -> None:
        try:
            call = spec.bind(values)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        output = spec.format(run_command(call, logger=logger, error_prefix="Execution failed"))
        typer.echo(output or "No results were produced.")

    # Typer reads the options from the signature.
    parameters = []
    for item in inputs:
        parameters.append(inspect.Parameter(
            item.name,
            inspect.Parameter.KEYWORD_ONLY,
            default=typer.Option(... if item.required else item.default, *item.flags, help=item.help),
            annotation=item.cli_type,
        ))
    setattr(main, "__signature__", inspect.Signature(parameters))
    main.__annotations__ = {item.name: item.cli_type for item in inputs}
    app.command(command, help=spec.description)(main)
    if command:
        # A callback keeps the subcommand's name on the command line.
        app.callback()(lambda: None)
    return app
