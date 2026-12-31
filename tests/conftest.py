import os
import asyncio
import inspect
import json
import pytest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_STARTUP_ALIASES = {
    "aliasco-ai": "aliasco",
    "dottedco": "dottedco-ai",
    "legalform-ag": "legalform",
}

# Application logs remain available to pytest capture, but must not be written
# into the operational sictic-ai.log file.
os.environ["SICTIC_TESTING"] = "1"

# Import once so configuration loads any local .env before tests force safe values.
import lib.infrastructure.configuration  # noqa: E402,F401

# Models and services. Live tests that use live_env get the configured values back.
TEST_SERVICES = {
    "LLM_MODEL": "ollama/test_model:1b",
    "LLM_BASE_URL": "http://localhost:11434",
    "LLM_API_KEY": "",
    "EMBEDDING_MODEL": "ollama/test-embedding:8b",
    "EMBEDDING_BASE_URL": "http://localhost:11434",
    "EMBEDDING_API_KEY": "",
    "RERANK_MODEL": "",
    "RERANK_BASE_URL": "",
    "RERANK_API_KEY": "",
    "VLM_MODEL": "ollama/test-vlm:1b",
    "VLM_BASE_URL": "http://localhost:11434",
    "VLM_API_KEY": "",
    "OLLAMA_HOST": "http://localhost:11434",
    "QDRANT_HOST": "http://localhost:6333",
    "OLLAMA_CONTEXT_LENGTH": "4096",
    "OLLAMA_CONTEXT_LENGTH_MAX": "8192",
    "OLLAMA_NUM_PARALLEL": "10",
    "OLLAMA_MAX_LOADED_MODELS": "2",
}
CONFIGURED_SERVICES = {name: os.environ.get(name) for name in TEST_SERVICES}

os.environ.update(TEST_SERVICES)
os.environ["REPO_PATH"] = str(REPO_ROOT)
os.environ["INSTALLED_SKILLS_PATH"] = str(REPO_ROOT / "skills")
os.environ["LOCAL_STORAGE_PATH"] = str(REPO_ROOT / ".pytest-storage")
os.environ["LOCAL_DATA_PATH"] = str(REPO_ROOT / ".pytest-storage")
os.environ["APIFY_KEY"] = "test-apify-key"
os.environ["DEALUM_API_KEY"] = ""
os.environ["DEALUM_DEALROOM_ID"] = ""


def pytest_collection_modifyitems(config, items):
    if os.environ.get("SICTIC_RUN_LIVE_SMOKE") == "1":
        return
    skip_live = pytest.mark.skip(reason="live smoke tests require SICTIC_RUN_LIVE_SMOKE=1")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


def pytest_configure(config):
    config.addinivalue_line("markers", "asyncio: run async test functions with asyncio.run")
    config.addinivalue_line("markers", "live: opt-in tests that require live local services or Google-backed storage")


def pytest_pyfunc_call(pyfuncitem):
    if "asyncio" not in pyfuncitem.keywords:
        return None
    testfunction = pyfuncitem.obj
    if not inspect.iscoroutinefunction(testfunction):
        return None
    funcargs = {
        name: pyfuncitem.funcargs[name]
        for name in pyfuncitem._fixtureinfo.argnames
    }
    asyncio.run(testfunction(**funcargs))
    return True


@pytest.fixture
def live_env(monkeypatch, tmp_path):
    """Give one live test real dossiers and the configured models and services.

    The storage folders must be named explicitly, so that no test run reaches real
    dossiers by accident. The test can write there like the skills it runs.
    LinkedIn requests go to a temporary registry, and the Dealum and Apify keys are
    empty, so a live test never imports applications or starts a paid scrape.
    """
    storage = os.environ.get("SICTIC_LIVE_STORAGE", "").strip()
    runtime = os.environ.get("SICTIC_LIVE_RUNTIME", "").strip()
    if not storage or not runtime:
        pytest.skip("Set SICTIC_LIVE_STORAGE and SICTIC_LIVE_RUNTIME to the storage folders to test against")
    for folder in (storage, runtime):
        assert os.path.isdir(folder), f"Live test folder {folder} does not exist"

    from lib.storage import reset_storage_singleton

    for name, value in CONFIGURED_SERVICES.items():
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)
    monkeypatch.setenv("LOCAL_STORAGE_PATH", storage)
    monkeypatch.setenv("LOCAL_DATA_PATH", runtime)
    monkeypatch.setenv("APIFY_KEY", "")
    monkeypatch.setenv("DEALUM_API_KEY", "")
    monkeypatch.setattr(
        "lib.people.linkedin.registry.default_registry_path",
        lambda: tmp_path / "cache" / "linkedin_missing_profiles.json",
    )
    reset_storage_singleton()
    yield
    reset_storage_singleton()


@pytest.fixture
def mock_env(monkeypatch, tmp_path, request):
    """
    Sets up a safe, isolated environment for tests.
    It overrides REPO_PATH and INSTALLED_SKILLS_PATH to point to temporary directories
    so that no real files are ever affected during unit testing.
    """
    # Create mock directories
    repository_dir_mock = tmp_path / "repository_dir_mock"
    repository_dir_mock.mkdir()
    
    workspace_mock = tmp_path / "workspace_mock"
    workspace_mock.mkdir()
    
    # Override environment variables
    monkeypatch.setenv("LOCAL_STORAGE_PATH", str(repository_dir_mock))
    monkeypatch.setenv("LOCAL_DATA_PATH", str(repository_dir_mock))
    monkeypatch.setenv("REPO_PATH", str(Path(__file__).resolve().parents[1]))
    monkeypatch.setenv("INSTALLED_SKILLS_PATH", str(workspace_mock))
    monkeypatch.setenv("LLM_MODEL", "ollama/test_model:1b")
    monkeypatch.setenv("LLM_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("LLM_API_KEY", "")
    monkeypatch.setenv("EMBEDDING_MODEL", "ollama/test-embedding:8b")
    monkeypatch.setenv("EMBEDDING_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("EMBEDDING_API_KEY", "")
    monkeypatch.setenv("VLM_MODEL", "ollama/test-vlm:1b")
    monkeypatch.setenv("VLM_BASE_URL", "http://localhost:11434")
    monkeypatch.setenv("VLM_API_KEY", "")
    monkeypatch.setenv("OLLAMA_HOST", "http://localhost:11434")
    monkeypatch.setenv("QDRANT_HOST", "http://localhost:6333")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH", "4096")
    monkeypatch.setenv("OLLAMA_CONTEXT_LENGTH_MAX", "8192")
    monkeypatch.setenv("OLLAMA_NUM_PARALLEL", "10")
    monkeypatch.setenv("DEALUM_API_KEY", "")
    monkeypatch.setenv("DEALUM_DEALROOM_ID", "")

    from lib.storage import reset_storage_singleton
    reset_storage_singleton()

    # Use invented aliases instead of config/startup_aliases.json. The loader caches
    # its first result, so load them once from a temporary repository folder.
    from lib.startups.identity import startup_aliases
    alias_repository = tmp_path / "alias_repository"
    (alias_repository / "config").mkdir(parents=True)
    (alias_repository / "config" / "startup_aliases.json").write_text(json.dumps(TEST_STARTUP_ALIASES))
    request.addfinalizer(startup_aliases.cache_clear)
    startup_aliases.cache_clear()
    with monkeypatch.context() as patched:
        patched.setenv("REPO_PATH", str(alias_repository))
        startup_aliases()

    # Bulk collection must never inspect or mutate operational actor requests.
    monkeypatch.setattr(
        "lib.people.linkedin.registry.default_registry_path",
        lambda: repository_dir_mock / "cache" / "linkedin_missing_profiles.json",
    )

    # Most person-oriented tests operate on the canonical community dataset.
    # Create its dataset folder so name-based discovery has a real dataset to find.
    from lib.storage import get_storage
    from lib.datasets.paths import dataset_location_for_domain

    community = dataset_location_for_domain("sictic-members", "community")
    get_storage().mkdir(community.raw_rel)
    
    return {
        "repository_dir": repository_dir_mock,
        "workspace_dir": workspace_mock,
        "tmp_path": tmp_path
    }
