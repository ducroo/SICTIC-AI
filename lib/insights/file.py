from __future__ import annotations

from pathlib import PurePosixPath
import re

from lib.insights.held import held_content, hold
from lib.insights.locking import write_if_changed
from lib.insights.context import INSUFFICIENT_CONTEXT
from lib.insights.manifest import (
    dataset_revisions,
    load_insight_manifest,
    save_insight_entry,
)
from lib.insights.naming import insight_model_slug, strip_model_tag
from lib.insights.paths import (
    insight_base,
    insight_directory,
    insight_filename,
    insight_manifest_path,
    model_slug,
)
from lib.insights.selection import (
    InsightSelection,
    fallback_sort_key,
    find,
    is_reusable,
    ranked_models,
    stored_versions,
)
from lib.infrastructure.logging import get_logger
from lib.storage import get_storage

logger = get_logger(__name__)


class InsightFile:
    """Facade for insight paths, content, selection, and freshness."""

    def __init__(
        self,
        dataset: str,
        skill: str,
        model: str,
        identifier: str | None = None,
        subdir: bool = False,
        source_datasets: list[str] | None = None,
        config_key: str | None = None,
        *,
        run_id: str | None = None,
        extension: str = "md",
        _path_override: str | None = None,
    ):
        self.dataset = dataset
        self.skill = skill
        self.model = model
        self.identifier = identifier
        self.subdir = subdir
        self.run_id = run_id
        self.source_datasets = source_datasets or [dataset]
        self.config_key = config_key or ""
        normalized_extension = extension.removeprefix(".").lower()
        if not re.fullmatch(r"[a-z0-9]+", normalized_extension):
            raise ValueError(f"Invalid insight extension: {extension!r}")
        self.extension = normalized_extension
        self._path_override = _path_override
        # Instance-local: true after a successful save, never restored from disk.
        self.refreshed: bool = False

    @property
    def directory(self) -> str:
        if self._path_override:
            return str(PurePosixPath(self._path_override).parent)
        return insight_directory(
            self.dataset,
            self.skill,
            subdir=self.subdir,
            run_id=self.run_id,
        )

    @property
    def filename(self) -> str:
        if self._path_override:
            return PurePosixPath(self._path_override).name
        return insight_filename(
            self.dataset,
            self.skill,
            self.model,
            identifier=self.identifier,
            subdir=self.subdir,
            extension=self.extension,
        )

    @property
    def path(self) -> str:
        return self._path_override or f"{self.directory}/{self.filename}"

    @property
    def dataset_relative_path(self) -> str:
        dataset_root = PurePosixPath(
            insight_directory(
                self.dataset,
                self.skill,
                subdir=False,
            )
        ).parent
        return str(PurePosixPath(self.path).relative_to(dataset_root))

    @property
    def _base_name(self) -> str:
        return insight_base(
            self.dataset,
            self.skill,
            identifier=self.identifier,
            subdir=self.subdir,
        )

    @property
    def _manifest_path(self) -> str:
        return insight_manifest_path(self.dataset)

    def exists(self) -> bool:
        return held_content(self.path) is not None or get_storage().exists(self.path)

    def content(self) -> str:
        held = held_content(self.path)
        return get_storage().read_text(self.path) if held is None else held

    def has_insufficient_context(self) -> bool:
        """Return whether this insight records an insufficient-context result."""
        return self.content().strip() == INSUFFICIENT_CONTEXT

    def find(self, *, selection: InsightSelection) -> InsightFile | None:
        return find(self, selection=selection)

    @classmethod
    def find_all(
        cls,
        *,
        skill: str,
        datasets: list[str] | None,
        selection: InsightSelection,
    ) -> list[InsightFile]:
        """Return one selected file for every stored logical insight."""
        if selection == "reusable":
            raise NotImplementedError(
                "InsightFile.find_all(selection='reusable') is not "
                "supported: the expected source_datasets and config_key "
                "are not known for each discovered insight. Construct each "
                "expected InsightFile and call find(selection='reusable') "
                "instead."
            )
        if selection != "any":
            raise ValueError(f"Unsupported insight selection: {selection!r}")

        from lib.insights.discovery import discover_insights

        candidates = discover_insights(skill, datasets=datasets)
        groups = {}
        for candidate in candidates:
            candidate_name = (
                candidate.filename[len(candidate.skill) + 1 :]
                if not candidate.subdir
                else candidate.filename
            )
            identifier = strip_model_tag(candidate_name)
            candidate_model = insight_model_slug(candidate.filename)
            if not identifier or candidate_model is None:
                logger.warning(
                    "Cannot select insight candidate with an unrecognized "
                    "model tag: %s",
                    candidate.path,
                )
                continue
            key = (
                candidate.dataset,
                candidate.skill,
                candidate.parent,
                identifier,
                candidate.extension,
            )
            groups.setdefault(key, []).append(
                (candidate, candidate_model, identifier)
            )

        selected = []
        for key in sorted(groups):
            group = groups[key]
            resolved = next(
                (item for item in group if item[1] == "manual"),
                None,
            )
            selected_model = "manual"
            if resolved is None:
                for configured_model, configured_slug in ranked_models():
                    resolved = next(
                        (
                            item
                            for item in group
                            if item[1] == configured_slug
                        ),
                        None,
                    )
                    if resolved is not None:
                        selected_model = configured_model
                        break
            if resolved is None:
                resolved = max(
                    group,
                    key=lambda item: fallback_sort_key(item[0].filename),
                )
                selected_model = resolved[1]

            candidate, _candidate_model, identifier = resolved

            selected.append(
                cls(
                    dataset=candidate.dataset,
                    skill=candidate.skill,
                    model=selected_model,
                    identifier=identifier,
                    subdir=candidate.subdir,
                    extension=candidate.extension,
                    _path_override=candidate.path,
                )
            )

        logger.info(
            "Found %s stored versions for %s logical insights; selected %s.",
            len(candidates),
            len(groups),
            len(selected),
        )
        return selected

    def stored_versions(self) -> list[InsightFile]:
        """Return the stored files of this insight that a save could replace or hide."""
        return stored_versions(self)

    def is_reusable(self) -> bool:
        return is_reusable(self)

    def save(self, content: str) -> None:
        if hold(self, content):
            return
        storage = get_storage()
        if model_slug(self.model) == "manual":
            write_if_changed(storage, self.path, content)
            self.refreshed = True
            return

        revisions = self._dataset_revisions()
        if revisions is None:
            write_if_changed(storage, self.path, content)
            logger.warning(
                "Saved %s without freshness metadata because at least one "
                "source dataset has no indexed revision.",
                self.path,
            )
            self.refreshed = True
            return

        write_if_changed(storage, self.path, content)
        save_insight_entry(
            storage,
            manifest_path=self._manifest_path,
            insight_path=self.path,
            model=model_slug(self.model),
            revisions=revisions,
            config_key=self.config_key,
        )
        self.refreshed = True

    def _candidate(self, model: str) -> InsightFile:
        return InsightFile(
            dataset=self.dataset,
            skill=self.skill,
            model=model,
            identifier=self.identifier,
            subdir=self.subdir,
            run_id=self.run_id,
            source_datasets=self.source_datasets,
            config_key=self.config_key,
            extension=self.extension,
        )

    def _candidate_from_filename(self, filename: str) -> InsightFile:
        prefix = f"{self._base_name}-"
        candidate_model = PurePosixPath(filename).stem[len(prefix) :]
        return InsightFile(
            dataset=self.dataset,
            skill=self.skill,
            model=candidate_model,
            identifier=self.identifier,
            subdir=self.subdir,
            run_id=self.run_id,
            source_datasets=self.source_datasets,
            config_key=self.config_key,
            extension=self.extension,
            _path_override=f"{self.directory}/{filename}",
        )

    def _dataset_revisions(self, *, missing: list[str] | None = None) -> dict[str, str] | None:
        return dataset_revisions(get_storage(), self.source_datasets, missing=missing)

    def _load_manifest(self) -> dict:
        return load_insight_manifest(get_storage(), self._manifest_path)
