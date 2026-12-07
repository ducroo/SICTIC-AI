import unicodedata

import pytest

from lib.slugify import slugify


@pytest.mark.parametrize("value,expected", [
    ("Hello World", "hello-world"),
    ("Some_String", "some_string"),
    ("  Extra   Spaces  ", "extra-spaces"),
    ("Agnès Petit Markowski", "agnès-petit-markowski"),
    ("Bernhard Trösch", "bernhard-trösch"),
    ("Jörg Sabel", "jörg-sabel"),
    ("René Müller", "rené-müller"),
    ("Søren_123", "søren_123"),
    ("김민수", "김민수"),
    ("東京", "東京"),
    ("Straße", "straße"),
    ("Startup: The Future", "startup-the-future"),
    ("Qwen3.5:9b", "qwen3-5-9b"),
    ("Hello 🌍 World", "hello-world"),
    ("multi---hyphen", "multi-hyphen"),
    ("A / B", "a-b"),
    ("../Example.", "example"),
])
def test_slugify_preserves_safe_characters(value, expected):
    assert slugify(value) == expected
    assert slugify(expected) == expected


@pytest.mark.parametrize("value", ["eloïse-casartelli", "elo%C3%AFse-casartelli", "eloi\u0308se-casartelli"])
def test_slugify_url_decoding_and_canonical_unicode_equivalence(value):
    result = slugify(value)
    assert result == "eloïse-casartelli"
    assert unicodedata.is_normalized("NFC", result)


def test_slugify_preserves_combining_marks_without_compatibility_folding():
    assert slugify("İ") == "i\u0307"
    assert slugify("किरण") == "किरण"
    assert slugify("Ａ") == "ａ"
    assert slugify("Ａ") != slugify("A")


def test_jerome_names_produce_distinct_files(tmp_path):
    for name in ("Jérôme Exemple", "Jerome Exemple"):
        (tmp_path / f"{slugify(name)}.json").write_text(name, encoding="utf-8")
    assert (tmp_path / "jérôme-exemple.json").read_text(encoding="utf-8") == "Jérôme Exemple"
    assert (tmp_path / "jerome-exemple.json").read_text(encoding="utf-8") == "Jerome Exemple"


@pytest.mark.parametrize("value", [None, "", "   ", "---", "...", "🌍", "\x00\x1f"])
def test_slugify_rejects_empty_stems(value):
    with pytest.raises(ValueError, match="Empty filename stem"):
        slugify(value)


@pytest.mark.parametrize("value", ["CON", "prn", "AUX", "nul", "COM1", "COM9", "LPT1", "lpt9",
                                   "COM¹", "COM²", "COM³", "LPT¹", "LPT²", "LPT³"])
def test_slugify_rejects_windows_device_names(value):
    with pytest.raises(ValueError, match="Reserved Windows filename"):
        slugify(value)


@pytest.mark.parametrize("value", ["com0", "com10", "console", "nul-model", "_con", "con-report"])
def test_slugify_allows_names_that_are_not_windows_devices(value):
    assert slugify(value) == value


@pytest.mark.parametrize("character", list('<>:"/\\|?*') + [chr(code) for code in range(32)])
def test_slugify_removes_forbidden_filename_characters(character):
    assert slugify(f"left{character}right") == "left-right"


def test_slugify_does_not_limit_length():
    assert slugify("é" * 1000) == "é" * 1000
