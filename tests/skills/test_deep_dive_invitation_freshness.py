from copy import deepcopy
from importlib import import_module
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from lib.datasets.manifest import IngestionManifest
from lib.datasets.paths import dataset_location_for_domain
from lib.infrastructure.configuration import load_repository_config
from lib.insights import InsightFile
from lib.people import Person
from lib.storage import get_storage


@pytest.fixture
def invitation(monkeypatch, mock_env):
    module = import_module("skills.deep_dive_invitation.deep_dive_invitation")
    monkeypatch.setenv("RANKED_LLMS", "ollama/test_model:1b")
    monkeypatch.setattr(module, "llm_model", lambda: "ollama/test_model:1b")
    manifests = {}
    for dataset, domain in [("example-startup", "startups"), ("sictic-members", "community")]:
        location = dataset_location_for_domain(dataset, domain)
        get_storage().mkdir(location.raw_rel)
        manifest = IngestionManifest(get_storage(), location.parsed_rel)
        manifest.indexed_dataset_revision = "revision-one"
        manifest.save()
        manifests[dataset] = manifest

    config = deepcopy(load_repository_config("deep_dive_invitation"))
    monkeypatch.setattr(module, "load_repository_config", lambda *_: config)
    expert = InsightFile("example-startup", "expert_search", "manual")
    expert.save("| Rank | Full Name | Email Addresses | LinkedIn ID | Rationale |\n"
                "|---|---|---|---|---|\n")
    dependencies = [
        AsyncMock(return_value=SimpleNamespace(
            dataset_slug="example-startup", dealum_name="Example Startup",
            dealum_url="https://dealum.example/1", application_path=None,
        )),
        AsyncMock(return_value=[]),
        Mock(return_value=[]),
        AsyncMock(return_value=[expert]),
        AsyncMock(return_value={"additional_actions": [], "additional_information": []}),
    ]
    for name, dependency in zip(
        ["dealum_import", "startup_profile", "member_preferences", "expert_search",
         "generate_json"],
        dependencies,
    ):
        monkeypatch.setattr(module, name, dependency)
    return SimpleNamespace(
        run=module.deep_dive_invitation, config=config, manifests=manifests,
        dependencies=dependencies, expert=expert, generate=dependencies[-1], module=module,
    )


def assert_dependencies_not_called(invitation):
    for dependency in invitation.dependencies:
        dependency.assert_not_called()


def reset_dependencies(invitation):
    for dependency in invitation.dependencies:
        dependency.reset_mock()


@pytest.mark.asyncio
async def test_manual_returns_before_dependencies_even_without_indexed_revisions(invitation):
    manual = InsightFile("example-startup", "deep_dive_invitation", "manual")
    manual.save("Human-edited invitation")
    for manifest in invitation.manifests.values():
        manifest.indexed_dataset_revision = ""
        manifest.save()
    for dependency in invitation.dependencies:
        dependency.side_effect = AssertionError("No dependency should run")

    [result] = await invitation.run("Example Startup")

    assert result.path == manual.path
    assert result.content() == "Human-edited invitation"
    assert_dependencies_not_called(invitation)


@pytest.mark.asyncio
async def test_fresh_generated_returns_before_all_dependencies(invitation):
    [first] = await invitation.run("Example Startup")
    assert first.is_reusable()
    assert first.source_datasets == ["example-startup", "sictic-members"]
    reset_dependencies(invitation)
    # Dependency reports are deliberately no longer part of invitation freshness.
    invitation.expert.save("Edited expert report")
    for dependency in invitation.dependencies:
        dependency.side_effect = AssertionError("Cache hit must not run dependencies")

    [result] = await invitation.run("Example Startup")

    assert result.path == first.path
    assert result.content() == first.content()
    assert_dependencies_not_called(invitation)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    "example-startup", "sictic-members", "missing-revision", "template",
    "settings", "format-version", "founders", "investors", "review-prompt", "review-schema",
])
async def test_stale_generated_runs_dependencies(invitation, change):
    [first] = await invitation.run("Example Startup")
    reset_dependencies(invitation)
    kwargs = {}
    if change in invitation.manifests:
        invitation.manifests[change].indexed_dataset_revision = "revision-two"
        invitation.manifests[change].save()
    elif change == "missing-revision":
        invitation.manifests["sictic-members"].indexed_dataset_revision = ""
        invitation.manifests["sictic-members"].save()
    elif change == "template":
        invitation.config["email_template"] += "\nUpdated invitation wording.\n"
    elif change == "settings":
        invitation.config["settings"]["max_experts"] = 9
    elif change == "format-version":
        invitation.config["settings"]["output_format_version"] += 1
    elif change == "review-prompt":
        invitation.config["review_prompt"] += "\nUpdated review instructions."
    elif change == "review-schema":
        invitation.config["review_schema"]["description"] = "Updated review schema."
    else:
        kwargs[change] = [Person(full_name="New Contact", email_addresses=["new@example.com"])]

    [result] = await invitation.run("Example Startup", **kwargs)

    assert result.path == first.path
    for dependency in invitation.dependencies:
        dependency.assert_called_once()
    if change == "template":
        assert "Updated invitation wording." in result.content()


@pytest.mark.asyncio
async def test_locally_known_alias_returns_before_import(invitation, monkeypatch):
    identity = import_module("lib.startups.identity")
    monkeypatch.setattr(identity, "startup_aliases", lambda: {"old-name": "example-startup"})
    manual = InsightFile("example-startup", "deep_dive_invitation", "manual")
    manual.save("Manual invitation")

    [result] = await invitation.run("Old Name")

    assert result.path == manual.path
    assert_dependencies_not_called(invitation)


@pytest.mark.asyncio
async def test_application_code_checks_resolved_dataset_before_other_dependencies(invitation):
    [first] = await invitation.run("Example Startup")
    reset_dependencies(invitation)

    [result] = await invitation.run("ABCD-1234")

    assert result.path == first.path
    invitation.dependencies[0].assert_awaited_once_with("ABCD-1234")
    for dependency in invitation.dependencies[1:]:
        dependency.assert_not_called()


@pytest.mark.asyncio
async def test_application_code_saves_under_resolved_slug_on_cache_miss(invitation):
    [result] = await invitation.run("ABCD-1234")

    assert result.dataset == "example-startup"
    assert result.source_datasets == ["example-startup", "sictic-members"]
    assert result.is_reusable()
    invitation.dependencies[1].assert_awaited_once_with("example-startup")


@pytest.mark.asyncio
async def test_cc_changes_keep_ranking_request_identical_and_filter_before_limit(invitation):
    interested = Person(
        full_name="Interested Member", linkedin_id="interested-member",
        email_addresses=["member@gmail.com", "member@investor.sictic.ch"],
    )
    available = Person(
        full_name="Available Expert", linkedin_id="available-expert",
        email_addresses=["expert@investor.sictic.ch"],
    )
    opted_out = Person(
        full_name="Opted Out", linkedin_id="opted-out",
        email_addresses=["out@investor.sictic.ch"],
        adhoc_data={"member_preferences": {"deep_dive_invitation": "none"}},
    )
    invitation.dependencies[2].return_value = [interested, available, opted_out]
    invitation.config["settings"]["max_experts"] = 1
    invitation.expert.save(
        "| Rank | Full Name | Email Addresses | LinkedIn ID | Rationale |\n"
        "|---|---|---|---|---|\n"
        "| 1 | Interested Member | member@investor.sictic.ch | interested-member | Fit |\n"
        "| 2 | Opted Out | out@investor.sictic.ch | opted-out | Fit |\n"
        "| 3 | Available Expert | expert@investor.sictic.ch | available-expert | Fit |\n"
    )

    [first] = await invitation.run("Example Startup", investors=[Person(
        full_name="Interested Member", email_addresses=["member@gmail.com"],
    )])
    first_content = first.content()
    assert "Cc:  \nmember@gmail.com,  \n" in first_content
    assert "Bcc:  \nexpert@investor.sictic.ch,  \n" in first_content
    assert "member@investor.sictic.ch" not in first_content
    assert "out@investor.sictic.ch" not in first_content
    assert "Interested investors with an email in Cc: 1" in first_content
    invitation.dependencies[3].assert_awaited_once_with(
        "example-startup", exclude=["opted-out"], top_k=16,
    )
    first_request = invitation.dependencies[3].await_args

    [second] = await invitation.run("Example Startup")

    assert invitation.dependencies[3].await_count == 2
    assert invitation.dependencies[3].await_args == first_request
    assert "Bcc:  \nmember@investor.sictic.ch,  \n" in second.content()


@pytest.mark.asyncio
@pytest.mark.parametrize("with_findings", [False, True])
async def test_review_adds_ops_notices_without_changing_draft(invitation, with_findings):
    location = dataset_location_for_domain("example-startup", "startups")
    application_dir = f"{location.raw_rel}/dealum/2026-11-29"
    get_storage().mkdir(application_dir)
    application_path = f"{application_dir}/application.md"
    get_storage().write_text(
        f"{application_dir}/application.raw.json",
        json.dumps({"contact": {
            "firstName": "Paul", "lastName": "Example", "email": "paul@example-water.example",
        }}),
    )
    invitation.dependencies[0].return_value.application_path = application_path
    profile = InsightFile("example-startup", "startup_profile", "manual")
    profile.save("Example Water develops water-monitoring technology.")
    invitation.dependencies[1].return_value = [profile]
    invitation.expert.save(
        invitation.expert.content() + "\nNo ranked experts available in this fixture.\n"
    )
    action = "Verify the Friends and Family entry before sending."
    evidence = "Friends and Family uses founder Paul Example's email paul@example-water.example."
    information = "No additional experts are selected for Bcc."
    if with_findings:
        invitation.generate.return_value = {
            "additional_actions": [{"message": action, "evidence": evidence}],
            "additional_information": [{
                "message": information, "evidence": "The draft has an empty Bcc field.",
            }],
        }

    [result] = await invitation.run(
        "Example Startup",
        founders=[Person(full_name="Paul Example")],
        investors=[Person(full_name="Friends and Family", email_addresses=["paul@example-water.example"])],
    )

    invitation.generate.assert_awaited_once()
    call = invitation.generate.call_args
    review_input = json.loads(call.args[0].split("Review input (JSON):\n", 1)[1])
    assert call.args[1] == invitation.config["review_schema"]
    assert review_input["supplied_contacts"]["founders"][0]["email_addresses"] == []
    assert review_input["dealum_contact"]["email_addresses"] == ["paul@example-water.example"]
    assert review_input["reconciled_contacts"][0]["selected_email"] == "paul@example-water.example"
    assert review_input["startup_profiles"] == [profile.content()]
    assert review_input["expert_ranking"] == invitation.expert.content()
    assert review_input["selected_bcc_experts"] == []
    draft = review_input["draft_insight"]
    content = result.content()
    # The review can only add notices, including for the founder/investor overlap.
    assert content.split("## Recipient reconciliation", 1)[1] == draft.split(
        "## Recipient reconciliation", 1,
    )[1]
    actions = content.split("## Action required before sending\n\n", 1)[1].split(
        "## Informational", 1,
    )[0]
    assert "To:  \npaul@example-water.example,  \n" in content
    assert "Cc:  \npaul@example-water.example,  \n" in content
    assert "Interested investor Friends and Family was not matched" in content
    if with_findings:
        assert f"- {action} Evidence: {evidence}" in actions
        assert "- None." not in actions
        assert information in content.split("## Informational", 1)[1]
    else:
        assert content == draft
        assert "- None." in actions
    assert result.refreshed


def test_review_omits_duplicate_messages_and_keeps_findings_in_single_bullets(invitation):
    review = invitation.module._review_additions(
        {
            "additional_actions": [
                {"message": "  Existing   notice. ", "evidence": "Already recorded."},
                {"message": "Verify\nthis contact.", "evidence": "Same\nemail as founder."},
            ],
            "additional_information": [
                {"message": "VERIFY THIS CONTACT.", "evidence": "Repeated finding."},
                {"message": "Additional information.", "evidence": "Supplied evidence."},
            ],
        },
        existing_notices=["Existing notice."],
    )
    assert review.accepted
    assert review.output == {
        "additional_actions": [{
            "message": "Verify this contact.", "evidence": "Same email as founder.",
        }],
        "additional_information": [{
            "message": "Additional information.", "evidence": "Supplied evidence.",
        }],
    }


@pytest.mark.asyncio
async def test_review_uses_shared_schema_retries_and_notice_reviewer(invitation, monkeypatch):
    from lib.infrastructure.ai_text_generation import generate_json

    generation = import_module("lib.infrastructure.ai_text_generation.generation")
    existing_notice = (
        "Interested investor Friends and Family was not matched in "
        "sictic-members. Verify the recipient."
    )
    request = AsyncMock(side_effect=[
        # Missing evidence must be rejected by the shared schema validator.
        json.dumps({
            "additional_actions": [{"message": "Verify this contact."}],
            "additional_information": [],
        }),
        json.dumps({
            "reasoning": "Compare the proposed notices with those already in the draft.",
            "additional_actions": [
                {"message": existing_notice.upper(), "evidence": "Already recorded."},
                {"message": "Verify\nthis contact.", "evidence": "Supplied\ncontact details."},
            ],
            "additional_information": [{
                "message": "VERIFY THIS CONTACT.", "evidence": "Repeated finding.",
            }],
        }),
    ])
    monkeypatch.setattr(generation, "_request_text_waiting_out_rate_limits", request)
    monkeypatch.setattr(invitation.module, "generate_json", generate_json)

    [result] = await invitation.run("Example Startup", investors=[Person(
        full_name="Friends and Family", email_addresses=["paul@example-water.example"],
    )])

    assert request.await_count == 2
    content = result.content()
    assert content.count(existing_notice) == 1
    assert content.count("Verify this contact.") == 1
    assert "Evidence: Supplied contact details." in content
    assert "VERIFY THIS CONTACT." not in content


@pytest.mark.asyncio
@pytest.mark.parametrize("existing_draft", [False, True])
async def test_review_failure_does_not_save_or_replace_invitation(invitation, existing_draft):
    if existing_draft:
        [previous] = await invitation.run("Example Startup")
        previous_content = previous.content()
        invitation.config["review_prompt"] += "\nUpdated review."
    invitation.generate.side_effect = RuntimeError("Review generation failed")

    with pytest.raises(RuntimeError, match="Review generation failed"):
        await invitation.run("Example Startup")

    stored = InsightFile("example-startup", "deep_dive_invitation", "ollama/test_model:1b")
    if existing_draft:
        assert stored.content() == previous_content
    else:
        assert not stored.exists()


@pytest.mark.asyncio
async def test_old_configuration_draft_is_reviewed_on_next_run(invitation):
    from lib.infrastructure.configuration import config_cache_key

    old_config = {
        key: value for key, value in invitation.config.items()
        if key not in {"review_prompt", "review_schema"}
    }
    old = InsightFile(
        "example-startup", "deep_dive_invitation", "ollama/test_model:1b",
        source_datasets=["example-startup", "sictic-members"],
        config_key=config_cache_key(old_config, [], []),
    )
    old.save("Older invitation without an LLM review.")

    [result] = await invitation.run("Example Startup")

    invitation.generate.assert_awaited_once()
    assert result.path == old.path
    assert result.content() != "Older invitation without an LLM review."
