import pytest

from lib.infrastructure.document_conversion.normalization import (
    has_dense_private_use_encoding,
    normalize_extracted_text,
    requires_text_normalization,
)


def test_rejects_dense_private_use_font_mapping_for_ocr():
    encoded = "".join(
        chr(ord(char) + 0xF002)
        for char in "Approved for use through"
        if char != " "
    )

    assert has_dense_private_use_encoding(encoded)
    with pytest.raises(ValueError, match="requires OCR"):
        normalize_extracted_text(encoded)


def test_replaces_sparse_private_use_and_control_runs_with_spaces():
    text = "before\uf0a7\uf0b7after\x00\x01end\nnext"

    assert requires_text_normalization(text)
    assert normalize_extracted_text(text) == "before after end\nnext"


def test_preserves_general_unicode_and_allowed_whitespace():
    text = "Zürich — 東京 😊\tvalue\n"

    assert not requires_text_normalization(text)
    assert normalize_extracted_text(text) == text


def test_canonicalizes_carriage_return_line_endings():
    text = "first\r\nsecond\rthird\n"

    assert requires_text_normalization(text)
    assert normalize_extracted_text(text) == "first\nsecond\nthird\n"


def test_canonicalizes_decomposed_unicode():
    text = "Zu\u0308rich"

    assert requires_text_normalization(text)
    assert normalize_extracted_text(text) == "Zürich"


def test_rejects_unknown_dense_private_use_encoding():
    text = "".join(chr(0xE100 + index) for index in range(20))

    with pytest.raises(ValueError, match="requires OCR"):
        normalize_extracted_text(text)


@pytest.mark.parametrize(
    "character",
    [
        chr(0xE000),
        chr(0xF0000),
        chr(0x100000),
        chr(0xD800),
        chr(0xFDD0),
        chr(0x1FFFE),
    ],
)
def test_excludes_all_target_character_classes(character):
    assert normalize_extracted_text(f"before{character}after") == "before after"


PICTURE = "iVBORw0KGgo" + "Ab3/+x9Z" * 5000 + "Q=="
WRAPPED_PICTURE = "\n".join(PICTURE[start:start + 76] for start in range(0, len(PICTURE), 76))


@pytest.mark.parametrize(
    "address",
    [
        f"data:image/png;base64,{PICTURE}",
        f"DATA:image/jpeg;charset=utf-8;base64,{PICTURE}",
        f"data:image/png;base64,{WRAPPED_PICTURE}",
        "data:image/svg+xml,%3Csvg%20width=%2210%22%3E%3C/svg%3E",
    ],
)
def test_embedded_picture_is_removed_and_its_description_kept(address):
    text = f"Before\n\n![Team photo]({address}) caption\n\nAfter\n"

    assert requires_text_normalization(text)
    cleaned = normalize_extracted_text(text)
    assert cleaned == "Before\n\n![Team photo]() caption\n\nAfter\n"
    assert not requires_text_normalization(cleaned)


def test_linked_pictures_and_text_about_data_are_preserved():
    text = "![Logo](https://example.com/logo.png) Our data: image/png files, base64 encoded.\n"

    assert not requires_text_normalization(text)
    assert normalize_extracted_text(text) == text
