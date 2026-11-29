import pytest

from lib.insights import InsightFile
from lib.people.model import Person
from lib.people.profiles import (
    persons_by_profile_slug, read_person_profile, validate_profile_destination,
)
from lib.storage import get_storage


def test_filename_index_preserves_canonical_person_identity():
    person = Person(linkedin_id="eloïse")
    assert persons_by_profile_slug([person]) == {"eloise": person}


def test_filename_index_detects_different_ids_with_the_same_slug():
    with pytest.raises(ValueError, match="collision"):
        persons_by_profile_slug([Person(linkedin_id="clement"), Person(linkedin_id="clément")])


def test_filename_index_rejects_a_person_without_a_usable_slug():
    with pytest.raises(ValueError, match="Empty"):
        persons_by_profile_slug([Person(linkedin_id="김민수")])


def test_profile_reader_checks_original_id_not_only_slug(mock_env):
    profile = InsightFile("sictic-members", "person_profile", "manual", identifier="eloïse", subdir=True)
    profile.save("Full-name: Eloïse\nlinkedin-id: eloïse\nEmail-addresses: \n\nBody")
    assert read_person_profile(Person(linkedin_id="eloïse"), profile).endswith("Body")
    with pytest.raises(ValueError, match="identity conflict"):
        read_person_profile(Person(linkedin_id="eloise"), profile)


def test_destination_guard_checks_other_models_and_preserves_existing_content(mock_env):
    profile = InsightFile("sictic-members", "person_profile", "manual", identifier="clement", subdir=True)
    profile.save("Full-name: Clément\nlinkedin-id: clement\nEmail-addresses: \n\nManual body")
    destination = InsightFile("sictic-members", "person_profile", "qwen3:8b", identifier="clément", subdir=True)
    before = profile.content()
    with pytest.raises(ValueError, match="identity conflict"):
        validate_profile_destination(Person(linkedin_id="clément"), destination)
    assert profile.content() == before
    assert not get_storage().exists(destination.path)
