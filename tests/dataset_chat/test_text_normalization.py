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
        "data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%20viewBox='0%200%203%202'%3E%3C/svg%3E",
        "data:image/svg+xml;utf8,<svg width='10' transform='scale(2)'><path d='M0 0'/></svg>",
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


def test_picture_definitions_of_google_docs_are_removed():
    text = f"![Team photo][image1]\n\nAfter\n\n[image1]: <data:image/png;base64,{PICTURE}>\n\n[image2]: <data:image/png;base64,{PICTURE}>\n[1]: https://example.com\n"

    assert requires_text_normalization(text)
    assert normalize_extracted_text(text) == "![Team photo][image1]\n\nAfter\n\n\n[1]: https://example.com\n"


@pytest.mark.parametrize("drawing", ["<svg/>", "<svg width='1'/>", "<svg width='1'>"])
def test_text_between_two_drawings_is_preserved(drawing):
    text = (
        f"![Spacer](data:image/svg+xml;utf8,{drawing})\n\nRevenue was CHF 5 million.\n\n"
        "![Logo](data:image/svg+xml;utf8,<svg><path/></svg>)\n"
    )

    cleaned = normalize_extracted_text(text)
    assert "\n\nRevenue was CHF 5 million.\n\n![Logo]()\n" in cleaned
    assert not requires_text_normalization(cleaned)


LINE = "Ab3/" * 19
CHECKSUM = "0123456789abcdef" * 4


@pytest.mark.parametrize("gap", ["\n\n", "\n"])
@pytest.mark.parametrize(
    "picture",
    [
        f"[image1]: <data:image/png;base64,{LINE}>",
        f"[image1]: data:image/png;base64,{LINE}",
        f"![Logo](data:image/png;base64,{LINE})",
        f"data:image/png;base64,{LINE}",
    ],
)
def test_text_after_a_picture_is_preserved(picture, gap):
    cleaned = normalize_extracted_text(f"Before\n\n{picture}{gap}{CHECKSUM}\n\nAfter\n")

    assert LINE not in cleaned
    assert cleaned.startswith("Before\n\n")
    assert cleaned.endswith(f"\n{CHECKSUM}\n\nAfter\n")


@pytest.mark.parametrize("last_line", ["Ab3/", "Ab==", "A", "", LINE])
@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\n  "])
def test_wrapped_picture_is_removed_up_to_its_last_line(last_line, line_break):
    payload = line_break.join([LINE, LINE, last_line])

    image = normalize_extracted_text(f"![Logo](data:image/png;base64,{payload})\n\n{CHECKSUM}\n")
    definition = normalize_extracted_text(f"[image1]: <data:image/png;base64,{payload}>\n\n{CHECKSUM}\n")

    assert "".join(image.split()) == f"![Logo](){CHECKSUM}"
    assert definition == f"\n{CHECKSUM}\n"


def test_wrapped_picture_without_an_end_keeps_the_following_text():
    text = f"![Logo](data:image/png;base64,{LINE}\n{LINE}\n\n{CHECKSUM}\n"

    assert normalize_extracted_text(text).endswith(f"\n\n{CHECKSUM}\n")
