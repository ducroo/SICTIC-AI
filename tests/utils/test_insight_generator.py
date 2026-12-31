import pytest

from lib.storage import get_storage
from lib.datasets.paths import dataset_location_for_domain
from skills.startup_traction.startup_traction import startup_traction


@pytest.mark.asyncio
async def test_startup_traction_saves_insufficient_context(mock_env, mocker):
    get_storage().mkdir(
        dataset_location_for_domain("sampleco", "startups").raw_rel
    )
    mocker.patch(
        "skills.startup_traction.startup_traction.InsightFile.find",
        return_value=None,
    )
    mocker.patch("skills.startup_traction.startup_traction.sync_datasets")
    save = mocker.patch("skills.startup_traction.startup_traction.InsightFile.save")
    mocker.patch(
        "skills.startup_traction.startup_traction.load_repository_config",
        return_value={
            "query": "Find traction.",
            "llm_instructions": "Use only context.",
        },
    )
    mocker.patch(
        "skills.startup_traction.startup_traction.dataset_chat",
        return_value="INSUFFICIENT_CONTEXT",
    )
    result = await startup_traction("sampleco")

    save.assert_called_once_with("INSUFFICIENT_CONTEXT")
    assert len(result) == 1
