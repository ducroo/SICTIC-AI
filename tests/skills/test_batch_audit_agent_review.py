import json
from dataclasses import dataclass

from lib.batch_audit.agent_review import (
    ChecklistReview,
    audit_insight,
    manual_audit_digests,
)
from lib.batch_audit.checklist import parse_checklist
from lib.batch_audit.schema import validate_audit_document
from lib.datasets.data_room import DataRoom
from lib.datasets.paths import dataset_location_for_domain
from lib.infrastructure.configuration import load_repository_config
from lib.storage import get_storage

STARTUP = "example"
CHECKLIST = parse_checklist(
    "# Example Checklist\n\n## Team\n\n### Founders\n\nAre there at least two founders?\n\n"
    "### Location\n\nIs the company based in Switzerland?\n"
)


@dataclass(kw_only=True)
class AuditOnlyReview(ChecklistReview):
    """A skill whose agent only records the checks."""

    AUDIT_SKILL = "example_skill"


@dataclass(kw_only=True)
class DecisionReview(ChecklistReview):
    """A skill whose agent submits a decision after the checks."""

    AUDIT_SKILL = "example_skill"
    FINAL_TOOL = "submit_decision"
    FINAL_NAME = "decision"
    SUMMARY_FIELDS = ("source_documents",)
    decision: str | None = None

    def final_submitted(self) -> bool:
        return self.decision is not None

    def withdraw_final(self) -> None:
        self.decision = None


def result(status="Pass", rationale="Stated in the application form."):
    return {
        "status": status,
        "rationale": rationale,
        "source_documents": ["application.md"],
        "proposed_next_steps_and_questions": [],
    }


def make_review(review_type=AuditOnlyReview):
    get_storage().mkdir(dataset_location_for_domain(STARTUP, "startups").raw_rel)
    return review_type(
        startup="Example",
        data_room=DataRoom(
            startup_slug=STARTUP, parsed_paths={}, max_read_characters=1000,
            max_search_results=5, excerpt_characters=50, preview_characters=20,
        ),
        response_schema=load_repository_config("submission_ready")["audit_response_schema"],
        checklists=[CHECKLIST],
    )


def write_manual_audit(numbers=("1.1", "1.2")):
    """Save a manual audit of the example checklist with results for these check numbers."""
    author = make_review()
    for number in author.expected_checks():
        author.record_check(number, json.dumps(result(rationale="Checked by hand.")))
    [(_checklist, document)] = author.audit_documents("manual")
    for chapter in document["chapters"]:
        chapter["checks"] = [check for check in chapter["checks"] if check["number"] in numbers]
    get_storage().write_text(
        audit_insight(STARTUP, "example_skill", CHECKLIST.title, "manual").path,
        json.dumps(document),
    )


def test_a_run_without_a_final_step_is_complete_when_every_check_is_recorded(mock_env):
    review = make_review()
    assert "1.1, 1.2" in review.follow_up_message()
    assert review.unfinished() == "2 checks not recorded (1.1, 1.2)"

    for number in ("1.1", "1.2"):
        assert review.record_check(number, json.dumps(result())).startswith(f"Recorded check {number}.")

    assert review.follow_up_message() is None
    assert review.unfinished() is None
    [(_checklist, document)] = review.audit_documents("ollama/test_model:1b")
    assert validate_audit_document(document, require_complete=True)["skill"] == "example_skill"


def test_changing_a_check_after_the_final_step_withdraws_it(mock_env):
    review = make_review(DecisionReview)
    for number in ("1.1", "1.2"):
        review.record_check(number, json.dumps(result()))
    review.decision = "Move on"

    # The same result again changes nothing.
    assert "withdrawn" not in review.record_check("1.1", json.dumps(result()))
    assert review.decision == "Move on"

    message = review.record_check("1.1", json.dumps(result("Fail")))

    assert "decision was submitted before this change and is withdrawn" in message
    assert "submit_decision" in message
    assert review.decision is None
    assert review.follow_up_message() == "All checks are recorded. Submit the decision with submit_decision."
    assert review.unfinished() == "0 checks not recorded (), decision missing"


def test_a_manual_audit_takes_precedence_over_the_agent(mock_env):
    write_manual_audit()
    review = make_review(DecisionReview)

    review.load_manual_audits()

    assert review.missing_checks() == []
    assert "manual audit, which takes precedence" in review.record_check("1.1", json.dumps(result("Fail")))
    assert review.results["1.1"]["rationale"] == "Checked by hand."
    assert "### 1.1 Founders (recorded by a manual audit)" in review.get_checklist()
    assert "| 1.1 | Founders | Pass (manual) | ['application.md'] | Checked by hand. |" in review.recorded_checks()
    assert review.follow_up_message() == "All checks are recorded. Submit the decision with submit_decision."
    # The manual audit stays the audit of the checklist; the agent saves none.
    assert review.audit_documents("ollama/test_model:1b") == []
    [audit] = review.save_audits("ollama/test_model:1b", "key")
    assert audit.model == "manual"
    assert list(manual_audit_digests(STARTUP, "example_skill", [CHECKLIST])) == [CHECKLIST.title]


def test_a_manual_audit_with_other_check_numbers_is_ignored(mock_env):
    write_manual_audit(numbers=("1.1",))
    review = make_review()

    review.load_manual_audits()

    assert review.manual_checks == set()
    assert review.missing_checks() == ["1.1", "1.2"]


def test_checklist_tools_follow_the_review_type(mock_env):
    from skills.dd_checks.agent import DdReview
    from lib.infrastructure.ai_text_generation.agent_tools import checklist_tools

    one_checklist = checklist_tools(DecisionReview)
    several_checklists = checklist_tools(DdReview)

    assert [tool.name for tool in one_checklist] == ["get_checklist", "record_check", "recorded_checks"]
    assert "title" not in one_checklist[0].params_json_schema["properties"]
    assert "title" in several_checklists[0].params_json_schema["properties"]
    assert several_checklists[2].description == (
        "Show all checks with their recorded status, importance and rationale."
    )
