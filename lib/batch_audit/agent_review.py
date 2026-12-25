"""Checklist audits by an agent: the run state behind the agent's checklist tools.

This is the agent form of `batch_audit`. Instead of one model call per check,
an agent reads the startup's documents and records the result of each check
through tools. ChecklistReview holds the run state for one or more
checklists: it validates what the agent records, keeps the results of manual
audits, withdraws the skill's final step when a check changes after it, and
returns and saves the results in the batch_audit format. A skill subclasses
it with its final step, for example a proposed action. The SDK tools on it
are `checklist_tools` and `run_agent` in
`lib.infrastructure.ai_text_generation.agent_tools`.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, ClassVar

from lib.batch_audit.checklist import Checklist, ChecklistCheck
from lib.batch_audit.schema import AUDIT_SCHEMA_VERSION, validate_audit_document
from lib.datasets.data_room import DataRoom
from lib.infrastructure.ai_text_generation.json import validate_json_schema
from lib.infrastructure.logging import get_logger
from lib.insights import InsightFile

logger = get_logger(__name__)


def audit_insight(
    startup_slug: str,
    skill: str,
    checklist_title: str,
    model: str,
    config_key: str | None = None,
) -> InsightFile:
    """Return the audit of one checklist, with the identity that batch_audit uses.

    Args:
        startup_slug: Canonical slug of the startup's dataset.
        skill: Skill name of the audit, for example "submission_ready".
        checklist_title: Title of the checklist.
        model: Model of the audit, or "manual".
        config_key: Cache key of the audit.
    """
    return InsightFile(
        dataset=startup_slug,
        skill="batch_audit",
        model=model,
        identifier=f"{skill}-{checklist_title}",
        subdir=True,
        extension="json",
        config_key=config_key,
    )


def manual_audit(startup_slug: str, skill: str, checklist: Checklist) -> InsightFile | None:
    """Return the checklist's manual audit, or None.

    A manual audit counts only when it is a complete, valid audit with exactly
    the checklist's check numbers; otherwise it is ignored with a warning, as
    batch_audit ignores invalid stored audits.
    """
    insight = audit_insight(startup_slug, skill, checklist.title, "manual")
    if not insight.exists():
        return None
    try:
        document = validate_audit_document(json.loads(insight.content()), require_complete=True)
    except (ValueError, json.JSONDecodeError) as error:
        logger.warning("[%s] Ignoring invalid manual audit %s: %s", startup_slug, insight.path, error)
        return None
    numbers = [check["number"] for chapter in document["chapters"] for check in chapter["checks"]]
    expected = [check.number for chapter in checklist.chapters for check in chapter.checks]
    if numbers != expected:
        logger.warning(
            "[%s] Ignoring manual audit %s: its check numbers do not match the checklist",
            startup_slug, insight.path,
        )
        return None
    return insight


def manual_audit_digests(
    startup_slug: str,
    skill: str,
    checklists: Iterable[Checklist],
) -> dict[str, str]:
    """Return the SHA-256 digest of each manual audit of these checklists, by checklist title.

    Callers add it to the cache key of an agent's results, so that adding or
    changing a manual audit runs the agent again.
    """
    digests = {}
    for checklist in checklists:
        insight = audit_insight(startup_slug, skill, checklist.title, "manual")
        if insight.exists():
            digests[checklist.title] = sha256(insight.content().encode("utf-8")).hexdigest()
    return digests


@dataclass(kw_only=True)
class ChecklistReview:
    """State of one agent run over one or more checklists: the recorded results and the final step.

    A subclass names its audits with AUDIT_SKILL. A final step, for example
    the proposed action, is named by FINAL_TOOL and FINAL_NAME, and the
    subclass overrides final_submitted and withdraw_final. Without a final
    step, the run is complete when every check is recorded.
    """

    # Skill name in the audits, the same as in the pipeline's audits, for example "submission_ready".
    AUDIT_SKILL: ClassVar[str]
    # Tool that submits the final step, for example "submit_proposed_action"; empty without a final step.
    FINAL_TOOL: ClassVar[str] = ""
    # The final step in messages to the agent, for example "proposed action".
    FINAL_NAME: ClassVar[str] = ""
    # Result fields shown by recorded_checks between status and rationale, for example ("importance",).
    SUMMARY_FIELDS: ClassVar[tuple[str, ...]] = ()
    # Whether get_checklist takes a title, for runs over several checklists.
    TITLED_CHECKLISTS: ClassVar[bool] = False
    # What the follow-up asks the agent to do about checks it has not recorded.
    ASSESS_HINT: ClassVar[str] = "Assess and record them."
    # Answer of the checklist tools while no checklist is selected.
    NO_CHECKLISTS: ClassVar[str] = "No checklists selected yet."

    # Startup name used in the instructions.
    startup: str
    data_room: DataRoom
    # Result schema of one check.
    response_schema: dict[str, Any]
    checklists: list[Checklist] = field(default_factory=list)
    # Recorded result per check number, including those of manual audits.
    results: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Manual audit per checklist title; the agent cannot change its results.
    manual_audits: dict[str, InsightFile] = field(default_factory=dict)
    # Check numbers whose result comes from a manual audit.
    manual_checks: set[str] = field(default_factory=set)
    # Number of calls per tool name, for the log.
    tool_calls: Counter = field(default_factory=Counter)

    def final_submitted(self) -> bool:
        """Return whether the final step is submitted; always True without a final step."""
        return True

    def withdraw_final(self) -> None:
        """Withdraw the submitted final step, because a check result changed after it."""

    def load_manual_audits(self) -> None:
        """Record the results of the checklists' manual audits, which take precedence over the agent's."""
        for checklist in self.checklists:
            insight = manual_audit(self.data_room.startup_slug, self.AUDIT_SKILL, checklist)
            if insight is None:
                continue
            for chapter in json.loads(insight.content())["chapters"]:
                for check in chapter["checks"]:
                    self.results[check["number"]] = check["result"]
                    self.manual_checks.add(check["number"])
            self.manual_audits[checklist.title] = insight
            logger.info("[%s] Using the manual audit %s", self.data_room.startup_slug, insight.path)

    def expected_checks(self) -> dict[str, ChecklistCheck]:
        return {
            check.number: check
            for checklist in self.checklists
            for chapter in checklist.chapters
            for check in chapter.checks
        }

    def missing_checks(self) -> list[str]:
        return [number for number in self.expected_checks() if number not in self.results]

    def find_checklist(self, title: str) -> Checklist | None:
        """Return the checklist with this title, or the only checklist when the title is empty."""
        wanted = title.strip().casefold()
        if not wanted and len(self.checklists) == 1:
            return self.checklists[0]
        return next((c for c in self.checklists if c.title.casefold() == wanted), None)

    def get_checklist(self, title: str = "") -> str:
        """Return every check of one checklist with its number and description, marking recorded ones."""
        if not self.checklists:
            return self.NO_CHECKLISTS
        checklist = self.find_checklist(title)
        if checklist is None:
            titles = ", ".join(checklist.title for checklist in self.checklists)
            return f"Unknown checklist {title!r}. Use one of: {titles}."
        lines = [f"# {checklist.title}"]
        for chapter in checklist.chapters:
            lines.append(f"\n## {chapter.number} {chapter.title}")
            for check in chapter.checks:
                if check.number in self.manual_checks:
                    marker = " (recorded by a manual audit)"
                elif check.number in self.results:
                    marker = " (recorded)"
                else:
                    marker = ""
                lines.append(f"\n### {check.number} {check.name}{marker}\n\n{check.description}")
        return "\n".join(lines)

    def record_check(self, number: str, result_json: str) -> str:
        """Validate and record one result; a change after the final step withdraws it."""
        expected = self.expected_checks()
        if not expected:
            return self.NO_CHECKLISTS
        number = number.strip()
        if number not in expected:
            return f"Unknown check number {number!r}. Use the numbers from get_checklist."
        if number in self.manual_checks:
            return f"Check {number} has a result from a manual audit, which takes precedence; it was not changed."
        try:
            result = json.loads(result_json)
        except json.JSONDecodeError as error:
            return f"The result is not valid JSON: {error}. Record check {number} again."
        try:
            validate_json_schema(result, self.response_schema, label=f"Result of check {number}")
        except ValueError as error:
            return f"{error}. Record check {number} again."
        changed_after_final = (
            bool(self.FINAL_TOOL) and self.final_submitted() and self.results.get(number) != result
        )
        self.results[number] = result
        message = f"Recorded check {number}. {len(self.missing_checks())} checks are still open."
        if changed_after_final:
            self.withdraw_final()
            message += (
                f" The {self.FINAL_NAME} was submitted before this change and is withdrawn: "
                f"reconsider it and submit it again with {self.FINAL_TOOL}."
            )
        return message

    def recorded_checks(self) -> str:
        """Return a table of every check with its recorded status, summary fields and rationale."""
        if not self.results:
            return "No checks recorded yet."
        headers = [
            "No", "Check", "Status",
            *(name.replace("_", " ").capitalize() for name in self.SUMMARY_FIELDS),
            "Rationale",
        ]
        lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
        for number, check in self.expected_checks().items():
            result = self.results.get(number)
            if result is None:
                cells = [number, check.name, "not recorded", *[""] * (len(headers) - 3)]
            else:
                status = str(result.get("status"))
                if number in self.manual_checks:
                    status += " (manual)"
                cells = [
                    number, check.name, status,
                    *(str(result.get(name)) for name in self.SUMMARY_FIELDS),
                    " ".join(str(result.get("rationale", "")).split()),
                ]
            lines.append("| " + " | ".join(cells) + " |")
        return "\n".join(lines)

    def follow_up_message(self) -> str | None:
        """Return the message that asks the agent to finish, or None when it is complete."""
        missing = self.missing_checks()
        if missing:
            return f"These checks are not recorded yet: {', '.join(missing)}. {self.ASSESS_HINT}"
        if not self.final_submitted():
            return f"All checks are recorded. Submit the {self.FINAL_NAME} with {self.FINAL_TOOL}."
        return None

    def unfinished(self) -> str | None:
        """Return what the run left undone, or None when it is complete."""
        missing = self.missing_checks()
        if not self.checklists:
            return "no checklist selected"
        if not missing and self.final_submitted():
            return None
        parts = [f"{len(missing)} checks not recorded ({', '.join(missing[:20])})"]
        if self.FINAL_TOOL:
            parts.append(f"{self.FINAL_NAME} {'submitted' if self.final_submitted() else 'missing'}")
        return ", ".join(parts)

    def audit_documents(self, model: str) -> list[tuple[Checklist, dict[str, Any]]]:
        """Return each checklist without a manual audit with its results in the batch_audit format."""
        generated_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        documents = []
        for checklist in self.checklists:
            if checklist.title in self.manual_audits:
                continue
            document = {
                "schema_version": AUDIT_SCHEMA_VERSION,
                "skill": self.AUDIT_SKILL,
                "checklist_title": checklist.title,
                "dataset": self.data_room.startup_slug,
                "model": model,
                "generated_at": generated_at,
                "response_schema": self.response_schema,
                "chapters": [
                    {
                        "number": chapter.number,
                        "title": chapter.title,
                        "checks": [
                            {
                                "number": check.number,
                                "check": check.name,
                                "result": self.results[check.number],
                                "error": None,
                            }
                            for check in chapter.checks
                        ],
                    }
                    for chapter in checklist.chapters
                ],
            }
            documents.append((checklist, validate_audit_document(document, require_complete=True)))
        return documents

    def save_audits(self, model: str, config_key: str) -> list[InsightFile]:
        """Save the agent's audits and return the audit of each checklist, the manual one where there is one.

        The audits are validated before the first one is saved.
        """
        documents = dict((checklist.title, document) for checklist, document in self.audit_documents(model))
        audits = []
        for checklist in self.checklists:
            if checklist.title in self.manual_audits:
                audits.append(self.manual_audits[checklist.title])
                continue
            audit = audit_insight(
                self.data_room.startup_slug, self.AUDIT_SKILL, checklist.title, model, config_key,
            )
            audit.save(json.dumps(documents[checklist.title], ensure_ascii=False, indent=2) + "\n")
            audits.append(audit)
        return audits


async def run_checklist_review(
    review: ChecklistReview,
    run_review: Callable[[Any, dict[str, Any]], Awaitable[tuple[Any, bool]]],
    config: dict[str, Any],
    *,
    agent_name: str,
) -> None:
    """Run the agent and check that it finished; log its runtime, tokens and tool calls.

    Args:
        review: The run state that the tools read and change.
        run_review: The skill's run of the agent. It returns the token usage
            and whether a follow-up was needed.
        config: The configuration that run_review needs.
        agent_name: Name of the agent in messages, for example "screening agent".

    Raises:
        RuntimeError: The agent did not finish, even after one follow-up.
    """
    startup_slug = review.data_room.startup_slug
    started = time.monotonic()
    usage, follow_up = await run_review(review, config)
    runtime_seconds = round(time.monotonic() - started, 1)
    problem = review.unfinished()
    if problem:
        raise RuntimeError(
            f"[{startup_slug}] The {agent_name} did not finish: {problem}; it used "
            f"{usage.total_tokens} tokens in {runtime_seconds} s."
        )
    logger.info(
        "[%s] The %s finished in %s s with %s tokens; read %d of %d documents; "
        "follow-up needed: %s; tool calls: %s",
        startup_slug, agent_name, runtime_seconds, usage.total_tokens,
        len(review.data_room.documents_read), len(review.data_room.parsed_paths),
        follow_up, dict(review.tool_calls),
    )
