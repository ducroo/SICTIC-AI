from __future__ import annotations

import pytest

from lib.infrastructure.document_conversion import DocumentConversion, converter
from lib.infrastructure.errors import (
    InfrastructureError,
    InfrastructureErrorKind,
)
from lib.storage import LocalStorage
from lib.datasets import conversion, indexing, source
from lib.datasets.manifest import (
    CHUNKER_VERSION,
    PARSER_VERSION,
    IngestionManifest,
    content_hash,
)

@pytest.mark.asyncio
async def test_conversion_schedules_smallest_sources_first(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_bytes(f"{raw_rel}/large.pdf", b"large source")
    storage.write_bytes(f"{raw_rel}/small.pdf", b"x")
    storage.write_bytes(f"{raw_rel}/medium.pdf", b"mid")
    mocker.patch.object(conversion, "get_storage", return_value=storage)

    observed = []

    async def convert(path):
        observed.append(path.name)
        return DocumentConversion(markdown=path.name)

    mocker.patch.object(conversion, "convert_document", side_effect=convert)

    await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert observed == ["small.pdf", "medium.pdf", "large.pdf"]


def test_indexed_dataset_revision_is_stable_and_persisted(tmp_path):
    storage = LocalStorage(tmp_path)
    manifest = IngestionManifest(storage, "cache/datasets2md/example")
    manifest.documents = {
        "b.md": {
            "indexed_parsed_sha256": "b-sha",
            "indexed_chunker_version": "chunker",
            "indexed_embedding_model": "embedding",
        },
        "ignored.md": {"parsed_sha256": "not-indexed"},
        "a.md": {
            "indexed_parsed_sha256": "a-sha",
            "indexed_chunker_version": "chunker",
            "indexed_embedding_model": "embedding",
        },
    }

    revision = manifest.update_indexed_dataset_revision()
    manifest.save()

    loaded = IngestionManifest.load(storage, manifest.parsed_rel)
    assert loaded.indexed_dataset_revision == revision

    loaded.documents = dict(reversed(list(loaded.documents.items())))
    assert loaded.update_indexed_dataset_revision() == revision


@pytest.mark.asyncio
async def test_failed_conversion_preserves_stale_parse_and_retries(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_bytes(f"{raw_rel}/report.pdf", b"new source")
    storage.write_text(f"{parsed_rel}/report.pdf.md", "old parsed")

    manifest = IngestionManifest(storage, parsed_rel)
    manifest.documents["report.pdf"] = {
        "source_sha256": content_hash(b"old source"),
        "source_mtime": 1.0,
        "parsed_sha256": content_hash("old parsed"),
        "parser_version": PARSER_VERSION,
    }
    manifest.save()
    mocker.patch.object(conversion, "get_storage", return_value=storage)
    failed_conversion = mocker.patch.object(
        conversion,
        "convert_document",
        side_effect=InfrastructureError(
            "OCR unavailable",
            kind=InfrastructureErrorKind.SERVICE_UNAVAILABLE,
            provider="docling_stack",
            operation="convert_document",
        ),
    )

    first = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert storage.read_text(f"{parsed_rel}/report.pdf.md") == "old parsed"
    assert first.failures[0].stage == "conversion"
    failed_state = IngestionManifest.load(storage, parsed_rel).documents["report.pdf"]
    assert failed_state["source_sha256"] == content_hash(b"old source")

    mocker.stop(failed_conversion)
    mocker.patch.object(
        conversion,
        "convert_document",
        return_value=DocumentConversion(markdown="new parsed"),
    )

    second = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert second.converted == 1
    assert storage.read_text(f"{parsed_rel}/report.pdf.md") == "new parsed"
    state = IngestionManifest.load(storage, parsed_rel).documents["report.pdf"]
    assert state["source_sha256"] == content_hash(b"new source")
    assert state["parsed_sha256"] == content_hash("new parsed")


@pytest.mark.asyncio
async def test_invalid_document_is_ignored_and_not_retried(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_bytes(f"{raw_rel}/SampleCo - Strategy paper.pptx", b"shell-pptx")
    storage.write_bytes(f"{raw_rel}/ok.pdf", b"good")
    source_document = next(
        item
        for item in source.snapshot_source_files(storage, raw_rel)
        if item.filename.endswith(".pptx")
    )
    mocker.patch.object(conversion, "get_storage", return_value=storage)
    mocker.patch(
        "lib.datasets.paths.dataset_parsed_path",
        return_value=parsed_rel,
    )

    async def convert(path):
        if path.name.endswith(".pptx"):
            raise InfrastructureError(
                f"Could not convert {path.name}: Input document {path} is not valid.",
                kind=InfrastructureErrorKind.INVALID_RESPONSE,
                provider="docling_stack",
                operation="convert_document",
            )
        return DocumentConversion(markdown="ok text")

    converter = mocker.patch.object(
        conversion,
        "convert_document",
        side_effect=convert,
    )

    first = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)
    second = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert first.converted == 1
    assert first.ignored == 1
    assert first.failures == []
    assert second.converted == 0
    assert second.ignored == 0
    assert converter.await_count == 2
    state = IngestionManifest.load(storage, parsed_rel).documents[
        "SampleCo - Strategy paper.pptx"
    ]
    assert state["ignored_reason"] == "unreadable"
    assert state["source_sha256"] == source_document.sha256
    assert "is not valid" in state["last_conversion_error"]
    assert storage.read_text(f"{parsed_rel}/ok.pdf.md") == "ok text"
    rows = conversion.list_ignored_documents("example")
    assert rows == [
        (
            "SampleCo - Strategy paper.pptx",
            "PowerPoint file is not valid for conversion "
            "(often empty or missing slides).",
        )
    ]
    section = conversion.format_ignored_documents_section("example")
    assert "Documents that could not be processed" in section
    assert "SampleCo - Strategy paper.pptx" in section


@pytest.mark.asyncio
async def test_empty_conversion_is_ignored_cleans_stale_state_and_is_not_retried(
    tmp_path,
    mocker,
):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_bytes(f"{raw_rel}/image-only.pdf", b"non-empty source")
    storage.write_text(f"{parsed_rel}/image-only.pdf.md", "stale parsed text")
    source_document = source.snapshot_source_files(storage, raw_rel)[0]

    manifest = IngestionManifest(storage, parsed_rel)
    manifest.documents["image-only.pdf"] = {
        "source_sha256": content_hash(b"old source"),
        "source_mtime": 1.0,
        "parsed_sha256": content_hash("stale parsed text"),
        "parser_version": PARSER_VERSION,
        "indexed_parsed_sha256": content_hash("stale parsed text"),
        "indexed_chunker_version": CHUNKER_VERSION,
        "indexed_embedding_model": "test-model",
    }
    manifest.save()
    mocker.patch.object(conversion, "get_storage", return_value=storage)
    converter = mocker.patch.object(
        conversion,
        "convert_document",
        return_value=DocumentConversion(markdown=""),
    )

    first = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)
    second = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert first.ignored == 1
    assert first.failures == []
    assert second.ignored == 0
    assert converter.await_count == 1
    assert not storage.exists(f"{parsed_rel}/image-only.pdf.md")
    state = IngestionManifest.load(storage, parsed_rel).documents["image-only.pdf"]
    assert state == {
        "source_sha256": source_document.sha256,
        "source_mtime": source_document.mtime,
        "parser_version": PARSER_VERSION,
        "ignored_reason": "no_extractable_text",
    }


@pytest.mark.asyncio
async def test_ignored_conversion_removes_existing_qdrant_document(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_bytes(f"{raw_rel}/image-only.pdf", b"non-empty source")
    source_document = source.snapshot_source_files(storage, raw_rel)[0]

    manifest = IngestionManifest(storage, parsed_rel)
    manifest.documents["image-only.pdf"] = {
        "source_sha256": source_document.sha256,
        "source_mtime": source_document.mtime,
        "parser_version": PARSER_VERSION,
        "ignored_reason": "no_extractable_text",
    }
    manifest.save()
    mocker.patch.object(indexing, "get_storage", return_value=storage)

    qdrant = mocker.Mock()
    qdrant.collection_exists.return_value = True
    qdrant.get_document_mtimes.return_value = {"image-only.pdf": source_document.mtime}
    mocker.patch.object(indexing, "QdrantAdapter", return_value=qdrant)

    embeddings = mocker.Mock()
    embeddings.model = "test-model"
    mocker.patch.object(indexing, "EmbeddingService", return_value=embeddings)

    result = await indexing.reconcile_index(
        "example",
        raw_rel,
        parsed_rel,
        sources=[source_document],
        manifest=manifest,
    )

    assert result.removed_qdrant == 1
    assert result.failures == []
    qdrant.delete_document.assert_called_once_with(
        "image-only.pdf",
        raise_on_error=True,
    )


@pytest.mark.asyncio
async def test_parsed_orphans_are_removed_without_qdrant(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.mkdir(raw_rel)
    storage.write_text(f"{parsed_rel}/deleted.pdf.md", "obsolete")
    mocker.patch.object(conversion, "get_storage", return_value=storage)

    result = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert result.removed_parsed == 1
    assert not storage.exists(f"{parsed_rel}/deleted.pdf.md")


@pytest.mark.asyncio
async def test_failed_index_does_not_advance_manifest_checkpoint(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_text(f"{raw_rel}/report.md", "source")
    storage.write_text(f"{parsed_rel}/report.md", "parsed")
    source_document = source.snapshot_source_files(storage, raw_rel)[0]

    manifest = IngestionManifest(storage, parsed_rel)
    manifest.documents["report.md"] = {
        "source_sha256": source_document.sha256,
        "source_mtime": source_document.mtime,
        "parsed_sha256": content_hash("parsed"),
        "parser_version": PARSER_VERSION,
        "indexed_parsed_sha256": "old-index",
        "indexed_chunker_version": CHUNKER_VERSION,
        "indexed_embedding_model": "test-model",
    }
    old_revision = manifest.update_indexed_dataset_revision()
    manifest.save()
    mocker.patch.object(indexing, "get_storage", return_value=storage)

    qdrant = mocker.Mock()
    qdrant.collection_exists.return_value = True
    qdrant.get_document_mtimes.return_value = {"report.md": 0.0}
    qdrant.ensure_collection.return_value = None
    mocker.patch.object(indexing, "QdrantAdapter", return_value=qdrant)

    embeddings = mocker.Mock()
    embeddings.model = "test-model"
    embeddings.vector_size = mocker.AsyncMock(return_value=3)
    mocker.patch.object(indexing, "EmbeddingService", return_value=embeddings)
    mocker.patch.object(
        indexing,
        "replace_document",
        side_effect=RuntimeError("partial upsert"),
    )

    result = await indexing.reconcile_index(
        "example",
        raw_rel,
        parsed_rel,
        sources=[source_document],
        manifest=manifest,
    )

    assert result.failures[0].stage == "index"
    loaded = IngestionManifest.load(storage, parsed_rel)
    state = loaded.documents["report.md"]
    assert state["indexed_parsed_sha256"] == "old-index"
    assert loaded.indexed_dataset_revision == old_revision


@pytest.mark.asyncio
async def test_oversized_document_is_skipped_without_embedding(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    storage.write_text(f"{raw_rel}/oversized.md", "source")
    oversized_text = "x" * (indexing.MAX_CHARACTERS_PER_DOCUMENT + 1)
    storage.write_text(f"{parsed_rel}/oversized.md", oversized_text)
    source_document = source.snapshot_source_files(storage, raw_rel)[0]

    manifest = IngestionManifest(storage, parsed_rel)
    manifest.documents["oversized.md"] = {
        "source_sha256": source_document.sha256,
        "source_mtime": source_document.mtime,
        "parsed_sha256": content_hash(oversized_text),
        "parser_version": PARSER_VERSION,
    }
    manifest.save()
    mocker.patch.object(indexing, "get_storage", return_value=storage)

    qdrant = mocker.Mock()
    qdrant.collection_exists.return_value = True
    qdrant.get_document_mtimes.return_value = {"oversized.md": 0.0}
    mocker.patch.object(indexing, "QdrantAdapter", return_value=qdrant)

    embeddings = mocker.Mock()
    embeddings.model = "test-model"
    embeddings.vector_size = mocker.AsyncMock(return_value=3)
    mocker.patch.object(indexing, "EmbeddingService", return_value=embeddings)

    result = await indexing.reconcile_index(
        "example",
        raw_rel,
        parsed_rel,
        sources=[source_document],
        manifest=manifest,
    )

    assert result.failures == []
    assert result.ignored == 1
    embeddings.embed_many.assert_not_called()
    qdrant.delete_document.assert_called_once_with(
        "oversized.md",
        raise_on_error=True,
    )
    state = IngestionManifest.load(storage, parsed_rel).documents["oversized.md"]
    assert state["indexed_parsed_sha256"] == content_hash(oversized_text)
    assert state["indexed_sparse_version"] == indexing.SPARSE_ENCODER_VERSION
    assert "500,000-character limit" in state["index_ignored_reason"]

    second_result = await indexing.reconcile_index(
        "example",
        raw_rel,
        parsed_rel,
        sources=[source_document],
    )

    assert second_result.failures == []
    assert second_result.ignored == 0
    qdrant.delete_document.assert_called_once_with(
        "oversized.md",
        raise_on_error=True,
    )


@pytest.mark.asyncio
async def test_stored_page_with_embedded_picture_is_converted_again_once(tmp_path, mocker):
    storage = LocalStorage(tmp_path)
    raw_rel = "datasets/example"
    parsed_rel = "cache/datasets2md/example"
    page = f"# Home\n\n![Team](data:image/png;base64,{'Ab3/' * 1000})\n\nWe teach driving.\n"
    manifest = IngestionManifest(storage, parsed_rel)
    for filename, text in (("home.md", page), ("plain.md", "# Plain\n")):
        storage.write_text(f"{raw_rel}/{filename}", text)
        storage.write_text(f"{parsed_rel}/{filename}", text)
    for document in source.snapshot_source_files(storage, raw_rel):
        manifest.documents[document.filename] = {
            "source_sha256": document.sha256,
            "source_mtime": document.mtime,
            "parsed_sha256": content_hash(storage.read_text(f"{parsed_rel}/{document.filename}")),
            "parser_version": PARSER_VERSION,
        }
    manifest.save()
    mocker.patch.object(conversion, "get_storage", return_value=storage)
    mocker.patch.object(
        converter, "_backend", return_value=lambda path: DocumentConversion(markdown=path.read_text()),
    )

    first = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)
    second = await conversion.reconcile_conversions("example", raw_rel, parsed_rel)

    assert (first.converted, second.converted) == (1, 0)
    assert storage.read_text(f"{parsed_rel}/home.md") == "# Home\n\n![Team]()\n\nWe teach driving.\n"
    assert storage.read_text(f"{raw_rel}/home.md") == page
