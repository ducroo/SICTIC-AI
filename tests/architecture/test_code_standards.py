"""Check the code against the rules of skills/standards_and_architecture.

Each rule has a baseline of known violations per file. A new violation fails
the test. So does a baseline that is too high, so that the known violations
can only decrease: lower or remove the entry when you fix one. Do not raise a
baseline to make a change pass; agree an exception with the maintainers first.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest

from skills.skill_registry import SKILL_REGISTRY

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGES = ("lib", "skills", "spike", "scripts")

PROVIDER_LIBRARIES = {
    "agents", "aiohttp", "anthropic", "apify_client", "httpx", "litellm",
    "openai", "qdrant_client", "requests",
}
# Modules that own the access to a provider or its library.
PROVIDER_MODULES = {
    "lib/datasets/embeddings.py",
    "lib/datasets/reranking.py",
    "lib/infrastructure/ai_text_generation/agent_model.py",
    "lib/infrastructure/ai_text_generation/agent_tools.py",
    "lib/infrastructure/ai_text_generation/generation.py",
    "lib/infrastructure/ai_text_generation/tokens.py",
    "lib/infrastructure/apify.py",
    "lib/infrastructure/companyresearch.py",
    "lib/infrastructure/dealum.py",
    "lib/infrastructure/qdrant.py",
    "lib/litellm_cleanup.py",
    # The web server of the review site.
    "spike/web.py",
}
# An agent skill wires its own tools with the Agents SDK in this file.
AGENT_WIRING_FILE = "agent_runner.py"

# Bootstrap modules that load before the shared configuration and logging.
ENVIRONMENT_MODULES = {
    "lib/infrastructure/configuration.py",
    "lib/infrastructure/logging.py",
    "lib/runtime_noise.py",
    "lib/storage.py",
}
LOGGING_MODULES = {
    "lib/infrastructure/configuration.py",
    "lib/infrastructure/logging.py",
    "lib/runtime_noise.py",
}

PROVIDER_BASELINE: dict[str, int] = {
    # Downloads the pages of a startup's website.
    "skills/startup_website_import/startup_website_import.py": 1,
}
ENVIRONMENT_BASELINE: dict[str, int] = {
    "spike/app_check.py": 3,
    "spike/auth.py": 1,
    "spike/email_report.py": 2,
    "spike/purge_auth_users.py": 1,
    "spike/runtime.py": 8,
    "spike/web.py": 4,
}
PRIVATE_IMPORT_BASELINE: dict[str, int] = {
    "scripts/benchmark_reasoning_field.py": 10,
}
SWALLOWED_EXCEPTION_BASELINE: dict[str, int] = {
    "lib/batch_audit/engine.py": 1,
    "lib/datasets/chat.py": 1,
    "lib/datasets/conversion.py": 2,
    "lib/datasets/indexing.py": 1,
    "lib/datasets/ingestion.py": 1,
    "lib/datasets/manifest.py": 1,
    "lib/datasets/reranking.py": 1,
    "lib/infrastructure/ai_text_generation/generation.py": 1,
    "lib/infrastructure/apify.py": 8,
    "lib/infrastructure/document_conversion/docling_stack/selective_ocr.py": 2,
    "lib/infrastructure/qdrant.py": 1,
    "lib/infrastructure/scheduler.py": 1,
    "lib/insights/manifest.py": 1,
    "lib/litellm_cleanup.py": 3,
    "lib/people/linkedin/store.py": 1,
    "lib/runtime_noise.py": 2,
    "lib/startups/dealum/manifest.py": 1,
    "scripts/benchmark_reasoning_field.py": 1,
    "skills/bulk_refresh/acquisition.py": 4,
    "skills/bulk_refresh/bulk_refresh.py": 2,
    "skills/bulk_refresh/datasets.py": 4,
    "skills/dataset_maintenance/migrations/qdrant_layout.py": 1,
    "skills/dd_checks/dd_checks.py": 1,
    "skills/dealum_import/__main__.py": 1,
    "skills/import_companyresearch/import_companyresearch.py": 1,
    "skills/investor_profile/investor_profile.py": 1,
    "skills/recruiting/recruiting.py": 1,
    "skills/startup_profile/__main__.py": 1,
    "skills/startup_website_import/startup_website_import.py": 2,
    "skills/submission_ready/submission_ready.py": 2,
    "skills/team_profile/team_profile.py": 1,
    "spike/app_check.py": 1,
    "spike/runtime.py": 2,
    "spike/web.py": 12,
}


@cache
def _modules() -> dict[str, ast.Module]:
    """Return the syntax tree of each production module by its repository path."""
    return {
        path.relative_to(REPO_ROOT).as_posix(): ast.parse(path.read_text(encoding="utf-8"))
        for package in PACKAGES
        for path in sorted((REPO_ROOT / package).rglob("*.py"))
    }


def _imports(tree: ast.Module) -> Iterator[tuple[int, str, str | None]]:
    """Yield (line, module, imported name) of each absolute import, also inside functions."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name, None
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                yield node.lineno, node.module or "", alias.name


def _assert_baseline(violations: list[tuple[str, int]], baseline: dict[str, int], rule: str) -> None:
    """Compare (path, line) violations with the baseline of violations per file."""
    counts = Counter(path for path, _line in violations)
    messages = []
    for path in sorted(counts.keys() | baseline.keys()):
        found, known = counts[path], baseline.get(path, 0)
        lines = ", ".join(str(line) for where, line in violations if where == path)
        if found > known:
            messages.append(f"{path}: {found} violations, {known} known (lines {lines})")
        elif found < known:
            messages.append(f"{path}: only {found} of {known} known violations left; lower the baseline")
    assert not messages, rule + "\n" + "\n".join(messages)


def test_lib_does_not_depend_on_skills():
    violations = [
        f"{path}:{line} imports {module}"
        for path, tree in _modules().items() if path.startswith("lib/")
        for line, module, _name in _imports(tree)
        if module.split(".")[0] in {"skills", "spike", "scripts"}
    ]
    assert not violations, "lib/ is the shared layer below skills/:\n" + "\n".join(violations)


def test_provider_libraries_stay_in_their_modules():
    violations = []
    for path, tree in _modules().items():
        if path in PROVIDER_MODULES:
            continue
        lines = {
            (line, library)
            for line, module, _name in _imports(tree)
            if (library := module.split(".")[0]) in PROVIDER_LIBRARIES
            and not (library == "agents" and path.startswith("skills/") and path.endswith(f"/{AGENT_WIRING_FILE}"))
        }
        violations.extend((path, line) for line, _library in sorted(lines))
    _assert_baseline(violations, PROVIDER_BASELINE, "Use the shared services for models and providers.")


def _reads_environment(node: ast.AST) -> bool:
    if isinstance(node, ast.Call):
        return ast.unparse(node.func) in {"os.getenv", "os.environ.get"}
    return (
        isinstance(node, ast.Subscript)
        and isinstance(node.ctx, ast.Load)
        and ast.unparse(node.value) == "os.environ"
    )


def test_settings_are_read_through_the_shared_configuration():
    violations = [
        (path, node.lineno)
        for path, tree in _modules().items()
        if path not in ENVIRONMENT_MODULES and not path.startswith("scripts/")
        for node in ast.walk(tree)
        if _reads_environment(node)
    ]
    _assert_baseline(violations, ENVIRONMENT_BASELINE, "Read settings with get_env_var.")


def test_logging_goes_through_the_shared_logger():
    violations = [
        f"{path}:{line}"
        for path, tree in _modules().items() if path not in LOGGING_MODULES
        for line, module, _name in _imports(tree)
        if module.split(".")[0] == "logging"
    ]
    assert not violations, "Use get_logger from lib.infrastructure.logging:\n" + "\n".join(violations)


def test_private_functions_stay_in_their_module():
    violations = [
        (path, line)
        for path, tree in _modules().items()
        for line, module, name in _imports(tree)
        if module.split(".")[0] in PACKAGES
        and name is not None and name.startswith("_") and not name.startswith("__")
    ]
    _assert_baseline(violations, PRIVATE_IMPORT_BASELINE, "Import only public names from another module.")


def _swallows_every_exception(handler: ast.ExceptHandler) -> bool:
    """Return whether the handler catches every exception and never raises."""
    types = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    catches_all = any(
        kind is None or (isinstance(kind, ast.Name) and kind.id in {"Exception", "BaseException"})
        for kind in types
    )
    return catches_all and not any(isinstance(node, ast.Raise) for node in ast.walk(handler))


def test_handlers_that_swallow_every_exception_do_not_increase():
    violations = [
        (path, node.lineno)
        for path, tree in _modules().items()
        for node in ast.walk(tree)
        if isinstance(node, ast.ExceptHandler) and _swallows_every_exception(node)
    ]
    _assert_baseline(
        violations, SWALLOWED_EXCEPTION_BASELINE,
        "Catch the specific exception, or raise again; do not hide technical failures.",
    )


def test_core_code_does_not_exit_the_process():
    violations = [
        f"{path}:{node.lineno}"
        for path, tree in _modules().items()
        if path.startswith(("lib/", "skills/")) and not path.endswith("/__main__.py")
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and ast.unparse(node.func) in {"sys.exit", "exit", "quit", "os._exit"}
    ]
    assert not violations, "Raise an exception; only command-line wrappers exit:\n" + "\n".join(violations)


def test_skill_registry_has_no_dependency_cycle():
    finished: set[str] = set()

    def visit(name: str, path: tuple[str, ...]) -> None:
        assert name not in path, "Dependency cycle: " + " -> ".join((*path, name))
        if name in finished:
            return
        for dependency in SKILL_REGISTRY[name].depends_on:
            visit(dependency, (*path, name))
        finished.add(name)

    for name in SKILL_REGISTRY:
        visit(name, ())


@pytest.mark.parametrize(("found", "known", "passes"), [(1, 1, True), (2, 1, False), (0, 1, False)])
def test_baseline_rejects_new_and_outdated_entries(found, known, passes):
    violations = [("lib/example.py", line) for line in range(found)]
    if passes:
        _assert_baseline(violations, {"lib/example.py": known}, "Rule")
    else:
        with pytest.raises(AssertionError, match="lib/example.py"):
            _assert_baseline(violations, {"lib/example.py": known}, "Rule")
