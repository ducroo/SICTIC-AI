from unittest.mock import patch

import pytest

from lib.people.model import Person
from lib.insights import InsightFile
from lib.storage import get_storage
from skills.investor_profile.investor_profile import investor_profile, read_investor_profiles


@pytest.mark.asyncio
async def test_unicode_investor_composition_preserves_identity_and_all_model_variants(mock_env):
    storage = get_storage()
    person = Person(full_name="Eloïse", linkedin_id="eloïse")
    content = "Full-name: Eloïse\nlinkedin-id: eloïse\nEmail-addresses: \n\nBiography"
    for model in ["gemma4-31b-nvfp4", "qwen3-8b"]:
        source = InsightFile("sictic-members", "person_profile", model, identifier=person.identifier, subdir=True)
        source.save(content)
    storage.write_text("storage/community/sictic-members/datasets/track-record/eloïse.md", "Investment history")
    with patch("lib.people.discovery.persons_in_dataset", return_value=[person]):
        result = await investor_profile()
        selected = read_investor_profiles("sictic-members", ["eloïse"])
    assert len(result) == 2
    assert all(profile.identifier == "eloïse" for profile in result)
    assert all(profile.filename.startswith("eloïse-") for profile in result)
    assert all("Investment history" in profile.content() for profile in result)
    assert "linkedin-id: eloïse" in selected["eloïse"]


@pytest.mark.parametrize("reference", ["eloïse", "https://linkedin.com/in/elo%C3%AFse/"])
def test_read_investor_profile_resolves_original_handle_and_preserves_manual_precedence(mock_env, reference):
    person = Person(full_name="Different display name", linkedin_id="eloïse")
    for model, body in [("manual", "Edited manual"), ("qwen3-8b", "Generated")]:
        InsightFile("sictic-members", "investor_profile", model, identifier="eloïse", subdir=True).save(body)
    with patch("lib.people.discovery.persons_in_dataset", return_value=[person]):
        assert read_investor_profiles("sictic-members", [reference]) == {reference: "Edited manual"}


@pytest.mark.asyncio
async def test_investor_rejects_source_profile_metadata_for_another_handle(mock_env):
    person = Person(linkedin_id="clément")
    source = InsightFile("sictic-members", "person_profile", "manual", identifier="clément", subdir=True)
    source.save("Full-name: Other\nlinkedin-id: clement\nEmail-addresses: \n\nOther person's biography")
    with patch("lib.people.discovery.persons_in_dataset", return_value=[person]):
        with pytest.raises(RuntimeError, match="identity conflict"):
            await investor_profile()
    assert not get_storage().exists(
        "storage/community/sictic-members/insights/investor_profile/clement-manual.md"
    )


@pytest.mark.asyncio
async def test_investor_profile_builds_every_model_variant(mock_env):
    storage = get_storage()
    person_dir = "storage/community/sictic-members/insights/person_profile"
    track_record_dir = "storage/community/sictic-members/datasets/track-record"
    output_dir = "storage/community/sictic-members/insights/investor_profile"

    storage.write_text(
        f"{person_dir}/urs-gubser-gemma4-31b-nvfp4.md",
        "# Person Profile\n\nGemma profile.",
    )
    storage.write_text(
        f"{person_dir}/urs-gubser-qwen3-8b.md",
        "# Person Profile\n\nQwen profile.",
    )
    storage.write_text(
        f"{track_record_dir}/urs-gubser.md",
        "# Track Record\n\nInvested in Example AG.",
    )
    storage.write_text(
        f"{person_dir}/not-a-member-gemma4-31b-nvfp4.md",
        "# Person Profile\n\nNot a member.",
    )

    with patch(
        "lib.people.discovery.persons_in_dataset",
        return_value=[Person(linkedin_id="urs-gubser")],
    ):
        result = await investor_profile()

    assert len(result) == 2
    assert all(insight.exists() for insight in result)
    assert storage.read_text(
        f"{output_dir}/urs-gubser-gemma4-31b-nvfp4.md"
    ) == (
        "# Person Profile\n\nGemma profile.\n\n"
        "## Investment Track Record and Preferences\n\n"
        "# Track Record\n\nInvested in Example AG.\n"
    )
    assert storage.read_text(
        f"{output_dir}/urs-gubser-qwen3-8b.md"
    ).startswith("# Person Profile\n\nQwen profile.")
    assert not storage.exists(
        f"{output_dir}/not-a-member-gemma4-31b-nvfp4.md"
    )


@pytest.mark.asyncio
async def test_investor_profile_adds_note_when_track_record_is_missing(mock_env):
    storage = get_storage()
    storage.write_text(
        "storage/community/sictic-members/insights/person_profile/jane-doe-gemma4-31b-nvfp4.md",
        "# Person Profile\n\nJane profile.",
    )

    with patch(
        "lib.people.discovery.persons_in_dataset",
        return_value=[Person(linkedin_id="jane-doe")],
    ):
        result = await investor_profile()

    output = storage.read_text(
        "storage/community/sictic-members/insights/investor_profile/jane-doe-gemma4-31b-nvfp4.md"
    )
    assert len(result) == 1
    assert output.endswith(
        "## Investment Track Record and Preferences\n\n"
        "No investment track record available, likely has not invested before.\n"
    )


@pytest.mark.asyncio
async def test_investor_profile_skips_filename_without_model(mock_env):
    storage = get_storage()
    storage.write_text(
        "storage/community/sictic-members/insights/person_profile/not-a-profile.md",
        "Invalid source.",
    )

    with patch(
        "lib.people.discovery.persons_in_dataset",
        return_value=[],
    ):
        result = await investor_profile()

    assert result == []


@pytest.mark.asyncio
async def test_investor_profile_filters_requested_people(mock_env):
    storage = get_storage()
    person_dir = "storage/community/sictic-members/insights/person_profile"
    output_dir = "storage/community/sictic-members/insights/investor_profile"
    storage.write_text(f"{person_dir}/jane-doe-qwen3-8b.md", "Jane profile.")
    storage.write_text(f"{person_dir}/john-doe-qwen3-8b.md", "John profile.")

    with patch(
        "lib.people.discovery.persons_in_dataset",
        return_value=[
            Person(full_name="Jane Doe", linkedin_id="jane-doe"),
            Person(full_name="John Doe", linkedin_id="john-doe"),
        ],
    ):
        result = await investor_profile(persons=["Jane Doe"])

    assert len(result) == 1
    assert storage.exists(f"{output_dir}/jane-doe-qwen3-8b.md")
    assert not storage.exists(f"{output_dir}/john-doe-qwen3-8b.md")
