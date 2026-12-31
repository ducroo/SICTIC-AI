import os
from pathlib import Path

import pytest

from lib.people.linkedin import registry
from lib.storage import get_storage

ISOLATED = str(Path(__file__).resolve().parents[2] / ".pytest-storage")


def test_live_folders_do_not_reach_other_tests(monkeypatch, tmp_path):
    monkeypatch.setenv("SICTIC_LIVE_STORAGE", str(tmp_path))
    monkeypatch.setenv("SICTIC_LIVE_RUNTIME", str(tmp_path))
    assert os.environ["LOCAL_STORAGE_PATH"] == os.environ["LOCAL_DATA_PATH"] == ISOLATED
    assert os.environ["LLM_MODEL"] == "ollama/test_model:1b"


@pytest.mark.parametrize("missing", ["SICTIC_LIVE_STORAGE", "SICTIC_LIVE_RUNTIME"])
def test_live_environment_needs_both_folders(monkeypatch, tmp_path, request, missing):
    monkeypatch.setenv("SICTIC_LIVE_STORAGE", str(tmp_path))
    monkeypatch.setenv("SICTIC_LIVE_RUNTIME", str(tmp_path))
    monkeypatch.delenv(missing)
    with pytest.raises(pytest.skip.Exception):
        request.getfixturevalue("live_env")
    assert os.environ["LOCAL_STORAGE_PATH"] == ISOLATED


def test_live_environment_uses_named_folders_without_paid_sources(monkeypatch, tmp_path, request):
    storage, runtime = tmp_path / "storage-root", tmp_path / "runtime-root"
    storage.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("SICTIC_LIVE_STORAGE", str(storage))
    monkeypatch.setenv("SICTIC_LIVE_RUNTIME", str(runtime))
    # The same dictionary as in conftest.py, which pytest loads as a plugin.
    configured = request.config.pluginmanager.getplugin(str(Path(__file__).parents[1] / "conftest.py"))
    monkeypatch.setitem(configured.CONFIGURED_SERVICES, "LLM_MODEL", "provider/configured-model")
    request.getfixturevalue("live_env")

    get_storage().write_text("storage/startups/sampleco/datasets/note.md", "note")
    get_storage().write_text("cache/note.json", "{}")
    assert (storage / "storage/startups/sampleco/datasets/note.md").exists()
    assert (runtime / "cache/note.json").exists()
    assert os.environ["LLM_MODEL"] == "provider/configured-model"
    assert os.environ["APIFY_KEY"] == os.environ["DEALUM_API_KEY"] == ""
    assert registry.default_registry_path().is_relative_to(tmp_path)
