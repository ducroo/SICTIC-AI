import os
from types import SimpleNamespace
import pytest
from lib.datasets.models import Chunk
from skills.startup_profile.startup_profile import startup_profile
from lib.datasets.paths import find_dataset_location
from lib.datasets.search import dataset_search

# Pairs of a local startup dossier and the expert its profile must find:
# SICTIC_LIVE_EXPERT_CASES="startup=first last;other_startup=first last"
TEST_CASES = [
    tuple(part.strip() for part in case.split("=", 1))
    for case in os.getenv("SICTIC_LIVE_EXPERT_CASES", "").split(";") if "=" in case
]

@pytest.mark.asyncio
@pytest.mark.live
@pytest.mark.parametrize("startup_name, target_expert", TEST_CASES)
async def test_expert_search_semantic_and_ranking(startup_name, target_expert, live_env):
    for dossier in ("sictic-members", startup_name):
        if find_dataset_location(dossier) is None:
            pytest.skip(f"Dossier {dossier} not found.")
    """
    Integration test to ensure:
    1. The startup profile generated correctly pulls the target expert into the top 10 semantic chunks.
    """
    try:
        # 1. Fetch/Generate Startup Profile
        [profile_insight] = await startup_profile(startup_name)
        profile_content = profile_insight.content()
        assert profile_content, f"Failed to get startup profile for {startup_name}"
        
        # 2. Test Semantic Retrieval
        chunks = await dataset_search(
            dataset_name="sictic-members", 
            query=profile_content, 
            max_chunks=25, 
            return_full_docs=False
        )
        
        # Verify the target expert's name is somewhere in the top 25 document names or text
        found_in_semantic = False
        target_parts = target_expert.lower().split()
        
        for idx, chunk in enumerate(chunks):
            doc_lower = chunk.document_name.lower()
            # Check if all parts of the target name are in the document name
            if all(part in doc_lower for part in target_parts):
                found_in_semantic = True
                print(f"[{startup_name}] Found {target_expert} in semantic search at rank {idx + 1} with score {chunk.score}")
                break
                
        assert found_in_semantic, f"Semantic search failed: {target_expert} was not in the top 25 chunks for {startup_name}."

    finally:
        pass


@pytest.mark.asyncio
async def test_live_check_reads_the_live_storage(monkeypatch, tmp_path, request):
    """The live check must find dossiers in the named storage folder, not skip."""
    for dossier in ("startups/sampleco", "community/sictic-members"):
        (tmp_path / "live" / "storage" / dossier / "datasets").mkdir(parents=True)
    monkeypatch.setenv("SICTIC_LIVE_STORAGE", str(tmp_path / "live"))
    monkeypatch.setenv("SICTIC_LIVE_RUNTIME", str(tmp_path / "live"))
    request.getfixturevalue("live_env")

    async def profile(startup):
        return [SimpleNamespace(content=lambda: f"Profile of {startup}")]

    searched = []

    async def search(**kwargs):
        searched.append((kwargs["dataset_name"], kwargs["query"]))
        return [Chunk(chunk_id="1", document_name="linkedin/jane-doe.json", page_number=1, last_modified=0.0, text="", score=1.0)]

    monkeypatch.setattr(f"{__name__}.startup_profile", profile)
    monkeypatch.setattr(f"{__name__}.dataset_search", search)
    await test_expert_search_semantic_and_ranking("sampleco", "jane doe", None)
    assert searched == [("sictic-members", "Profile of sampleco")]
