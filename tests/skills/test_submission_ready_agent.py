import json
import sys
from types import SimpleNamespace

import pytest

from lib.batch_audit.agent_review import audit_insight
from lib.batch_audit.checklist import parse_checklist
from lib.batch_audit.schema import validate_audit_document
from lib.datasets.data_room import DataRoom
from lib.datasets.manifest import IngestionManifest
from lib.datasets.paths import dataset_location_for_domain
from lib.datasets.source import parsed_filepath
from lib.infrastructure.ai_text_generation.agent_model import TokenUsage
from lib.infrastructure.configuration import load_repository_config
from lib.startups.dealum import DealumMatch
from lib.storage import get_storage
from skills.submission_ready import submission_ready as module
from skills.submission_ready.agent import SubmissionReview
from skills.submission_ready.submission_ready import (
    _process_candidate,
    _review_proposed_action,
    _specialize_proposed_action_schema,
    proposed_action,
    stated_concerns,
    submission_engine,
)

SETTINGS = {
    "max_read_characters": 60000,
    "max_search_results": 25,
    "search_excerpt_characters": 60,
    "document_preview_characters": 30,
}
APPLICATION_DAY = "2026-10-29"
FOLDER = f"dealum/{APPLICATION_DAY}/"


def make_startup(slug, documents):
    """Create a startup dossier with source files and their parsed Markdown."""
    storage = get_storage()
    location = dataset_location_for_domain(slug, "startups")
    storage.mkdir(location.raw_rel)
    for filename, parsed in documents.items():
        storage.write_text(f"{location.raw_rel}/{filename}", "source")
        storage.write_text(parsed_filepath(location.parsed_rel, filename), parsed)
    manifest = IngestionManifest(storage, location.parsed_rel)
    manifest.indexed_dataset_revision = "revision-1"
    manifest.save()
    return location


def valid_result(status="Pass"):
    return {
        "status": status,
        "rationale": "Stated in the application form.",
        "source_documents": ["Dealum Application — Team"],
        "proposed_next_steps_and_questions": ["No action"],
    }


def action(name="Move to Under review", concerns=()):
    return {
        "proposed_action": name,
        "rationale": "All checks pass.",
        "eligibility_concerns": [],
        "missing_or_inconsistent_information": list(concerns),
    }


def agent_config():
    config = load_repository_config("submission_ready")
    return {**config, "settings": {**config["settings"], "engine": "agent"}}


def _match(name="Example", step="Application"):
    application = {
        "id": 1, "name": name, "code": "CODE-1", "step": step,
        "createDate": f"{APPLICATION_DAY}T12:00:00Z",
    }
    return DealumMatch(
        requested_startup=name, matched_name=name, dataset_slug="example",
        dealum_id=1, dealum_url="https://example.test", application_code="CODE-1",
        application_date=None, step=step, match_method="normalized_name",
        selection_method="single_match", application=application,
    )


@pytest.fixture
def review(mock_env):
    make_startup("example", {
        f"{FOLDER}application.md.txt": "Founders: two, both based in Zurich.",
        f"{FOLDER}documents/deck.pdf": "<!-- sictic-page:1 -->\nExample builds sensors.\n",
        "dealum/2025-03-01/application.md.txt": "An earlier application.",
    })
    config = load_repository_config("submission_ready")
    return SubmissionReview(
        startup="Example",
        stage="Application",
        data_room=DataRoom.for_startup("example", SETTINGS, folder=FOLDER),
        checklists=[parse_checklist(config["checklist"])],
        response_schema=config["audit_response_schema"],
        action_schema=_specialize_proposed_action_schema(config["response_schema"], "Application"),
        review_action=_review_proposed_action,
    )


def record_all(review):
    for number in review.missing_checks():
        assert review.record_check(number, json.dumps(valid_result())).startswith("Recorded")


def test_the_agent_screens_by_default(mock_env):
    assert submission_engine(load_repository_config("submission_ready")) == "agent"
    with pytest.raises(ValueError, match="must be one of agent, pipeline"):
        submission_engine({"settings": {"engine": "chat"}})


def test_the_agent_sees_only_the_selected_application(review):
    assert list(review.data_room.parsed_paths) == [
        f"{FOLDER}application.md.txt",
        f"{FOLDER}documents/deck.pdf",
    ]
    assert "earlier" not in review.data_room.list_documents()


def test_get_checklist_lists_every_check_and_marks_recorded_ones(review):
    numbers = list(review.expected_checks())
    review.record_check(numbers[0], json.dumps(valid_result()))

    text = review.get_checklist()

    assert text.startswith("# Submission Readiness")
    assert f"### {numbers[0]} Founder application [ELIGIBILITY GATE] (recorded)" in text
    assert f"### {numbers[1]} Founder based in Switzerland [ELIGIBILITY GATE]\n" in text
    assert len(numbers) == 21


def test_record_check_validates_number_json_and_schema(review):
    number = next(iter(review.expected_checks()))

    assert review.record_check("9.9", "{}").startswith("Unknown check number")
    assert "not valid JSON" in review.record_check(number, "{")
    assert "Record check" in review.record_check(number, json.dumps({**valid_result(), "status": "Fine"}))
    assert review.results == {}
    assert review.record_check(number, json.dumps(valid_result())).startswith(f"Recorded check {number}.")


def test_proposed_action_needs_all_checks_an_allowed_action_and_a_concern(review):
    assert review.submit_proposed_action(json.dumps(action())).startswith("Record all checks first")
    record_all(review)

    # Only the actions of the current stage are allowed.
    assert "Submit the action again" in review.submit_proposed_action(json.dumps(action("Move to Jury")))
    # Sending concerns needs at least one concern.
    assert "at least one stated concern" in review.submit_proposed_action(
        json.dumps(action("Send concerns to startup", concerns=["  "]))
    )
    assert review.action is None

    message = review.submit_proposed_action(
        json.dumps(action("Send concerns to startup", concerns=[" Send the cap table. ", ""]))
    )

    assert message == "Proposed action saved."
    assert review.action["missing_or_inconsistent_information"] == ["Send the cap table."]


def test_follow_up_names_what_is_missing(review):
    first = next(iter(review.expected_checks()))
    assert first in review.follow_up_message()
    record_all(review)
    assert "submit_proposed_action" in review.follow_up_message()
    review.submit_proposed_action(json.dumps(action()))
    assert review.follow_up_message() is None


def test_changing_a_check_after_the_action_withdraws_the_action(review):
    record_all(review)
    review.submit_proposed_action(json.dumps(action()))
    number = next(iter(review.expected_checks()))

    message = review.record_check(number, json.dumps(valid_result("Unclear")))

    assert "submit it again with submit_proposed_action" in message
    assert review.action is None
    assert "submit_proposed_action" in review.follow_up_message()


def write_manual_audit():
    """Save a complete manual audit of the submission checklist for the example startup."""
    config = load_repository_config("submission_ready")
    checklist = parse_checklist(config["checklist"])
    author = SubmissionReview(
        startup="Example", stage="Application",
        data_room=DataRoom.for_startup("example", SETTINGS, folder=FOLDER),
        checklists=[checklist], response_schema=config["audit_response_schema"],
        action_schema={}, review_action=_review_proposed_action,
    )
    for number in author.expected_checks():
        author.record_check(number, json.dumps({**valid_result(), "rationale": "Checked by hand."}))
    [(_checklist, document)] = author.audit_documents("manual")
    get_storage().write_text(
        audit_insight("example", "submission_ready", checklist.title, "manual").path,
        json.dumps(document),
    )


def test_agent_tools_are_limited_to_the_application_and_review(review):
    from skills.submission_ready.agent_runner import build_agent

    agent = build_agent(review, "litellm/openai/test", agent_config())

    assert [tool.name for tool in agent.tools] == [
        "list_documents", "read_document", "search_text", "get_checklist",
        "record_check", "recorded_checks", "submit_proposed_action",
    ]
    assert "{{" not in agent.instructions
    assert f"`{FOLDER}`" in agent.instructions
    assert "Move to Under review" in agent.instructions
    assert "Move to Jury" not in agent.instructions.split("## Action schema")[1]


@pytest.fixture
def fake_run(review, monkeypatch):
    """Replace the agent run by one that records every check and an action."""
    runs = []

    async def run_review(state, config):
        runs.append(state)
        record_all(state)
        state.submit_proposed_action(json.dumps(action(
            "Send concerns to startup", concerns=["Confirm the AG incorporation date."],
        )))
        return TokenUsage(), False

    async def prepared(*_args, **_kwargs):
        return "example"

    monkeypatch.setattr(module, "_prepare_dataset", prepared)
    # The agent module imports the SDK wiring only for a run; replace it without the SDK.
    monkeypatch.setitem(
        sys.modules, "skills.submission_ready.agent_runner", SimpleNamespace(run_review=run_review),
    )
    return runs


async def screen(run_id="20261218T100000Z", stage="Application"):
    return await _process_candidate(
        _match(step=stage), stage, applications=[], adapter=None,
        refresh_dealum=True, run_id=run_id, check_config=agent_config(),
    )


@pytest.mark.asyncio
async def test_agent_saves_checklist_response_and_audit_in_the_pipeline_formats(fake_run):
    result = await screen()

    storage = get_storage()
    root = "storage/startups/example/insights/submission_ready/20261218T100000Z"
    assert result.checklist_path == f"{root}/checklist-test_model-1b.md"
    assert result.response_path == f"{root}/response-test_model-1b.md"
    assert result.status == "generated checklist and proposed action"
    checklist = storage.read_text(result.checklist_path)
    assert checklist.startswith("# Completeness and Eligibility Check for Example")
    assert "| No | Check | Status | Rationale | Source documents |" in checklist
    response = storage.read_text(result.response_path)
    assert proposed_action(response) == "Send concerns to startup"
    assert stated_concerns(response) == ([], ["Confirm the AG incorporation date."])
    [audit_name] = storage.list("storage/startups/example/insights/batch_audit", suffix=".json")
    assert audit_name.startswith("submission_ready-")
    audit = json.loads(storage.read_text(f"storage/startups/example/insights/batch_audit/{audit_name}"))
    validate_audit_document(audit, require_complete=True)
    assert audit["skill"] == "submission_ready"
    assert list(fake_run[0].data_room.parsed_paths) == [
        f"{FOLDER}application.md.txt",
        f"{FOLDER}documents/deck.pdf",
    ]


@pytest.mark.asyncio
async def test_agent_result_is_reused_until_the_stage_changes(fake_run):
    first = await screen()
    second = await screen(run_id="20261218T110000Z")

    assert len(fake_run) == 1
    assert second.status == "unchanged; reused existing analysis"
    assert second.response_path == first.response_path

    await screen(run_id="20261218T120000Z", stage="Under review")
    assert len(fake_run) == 2


@pytest.mark.asyncio
async def test_unfinished_agent_run_raises_and_saves_nothing(fake_run, monkeypatch):
    async def unfinished(state, _config):
        state.record_check(next(iter(state.expected_checks())), json.dumps(valid_result()))
        return TokenUsage(), True

    monkeypatch.setitem(
        sys.modules, "skills.submission_ready.agent_runner", SimpleNamespace(run_review=unfinished),
    )

    with pytest.raises(RuntimeError, match="20 checks not recorded"):
        await screen()
    assert not get_storage().exists("storage/startups/example/insights/submission_ready")
    assert not get_storage().exists("storage/startups/example/insights/batch_audit")


@pytest.mark.asyncio
async def test_a_new_manual_audit_runs_the_agent_again_and_takes_precedence(fake_run):
    await screen()
    write_manual_audit()

    result = await screen(run_id="20261218T110000Z")

    assert len(fake_run) == 2
    assert fake_run[1].manual_checks == set(fake_run[1].expected_checks())
    assert result.status == "generated checklist and proposed action"
    assert "Checked by hand." in get_storage().read_text(result.checklist_path)
    # The agent saved its own audit only in the first run; the manual audit stays beside it.
    audits = get_storage().list("storage/startups/example/insights/batch_audit", suffix=".json")
    assert sorted(name.rsplit("-", 1)[-1] for name in audits) == ["1b.json", "manual.json"]
