import os

import pytest
from skills.person_profile.person_profile import person_profile_as_person_objects


@pytest.mark.asyncio
@pytest.mark.live
async def test_person_profile_integration(live_env):
    """Profile one person of a local dossier, with LinkedIn and data-room mentions.

    Set SICTIC_LIVE_PERSON_DOSSIER, SICTIC_LIVE_PERSON_NAME, SICTIC_LIVE_PERSON_LINKEDIN_ID
    and SICTIC_LIVE_PERSON_DOCUMENTS, a comma-separated list of document-name parts
    that must be among the person's mentions.
    """
    dossier = os.getenv("SICTIC_LIVE_PERSON_DOSSIER")
    if not dossier:
        pytest.skip("SICTIC_LIVE_PERSON_DOSSIER is not set")
    name = os.environ["SICTIC_LIVE_PERSON_NAME"]
    documents = os.environ["SICTIC_LIVE_PERSON_DOCUMENTS"].split(",")

    persons = await person_profile_as_person_objects(dossier=dossier, include=name)

    assert len(persons) == 1, "Should resolve to exactly one Person."
    p = persons[0]
    assert p.linkedin_id == os.environ["SICTIC_LIVE_PERSON_LINKEDIN_ID"]
    assert p.full_name == name

    assert bool(p.linkedin_profile) is True
    assert "firstName" in p.linkedin_profile
    assert "lastName" in p.linkedin_profile

    assert len(p.mentions) >= 20, "Should have discovered at least 20 mention chunks."
    mention_docs = {m.document_name for m in p.mentions}
    for part in documents:
        assert any(part.strip() in d for d in mention_docs), f"{part} not found. Found: {mention_docs}"
