from copy import deepcopy
import pytest

from lib.people.linkedin import clean_linkedin_payload, find_cached_person
from lib.people.model import Person
from lib.people.linkedin.identity import extract_linkedin_id, profile_full_name, profile_linkedin_id, profile_requested_id


@pytest.mark.parametrize("value", [
    " ELOÏSE-CASARTELLI ",
    "eloi\u0308se-casartelli",
    "https://www.linkedin.com/in/eloïse-casartelli/?tracking=1",
    "https://www.linkedin.com/in/elo%C3%AFse-casartelli/#about",
])
def test_linkedin_ids_preserve_unicode_independently_of_input_form(value):
    assert extract_linkedin_id(value) == "eloïse-casartelli"


def test_payload_identifier_wins_over_requested_url_without_transliteration():
    assert profile_linkedin_id({
        "publicIdentifier": "éloïse",
        "url": "https://linkedin.com/in/old-handle/",
    }) == "éloïse"


@pytest.mark.parametrize("query,expected", [
    ({"url": "https://linkedin.com/in/elo%C3%AFse/"}, "eloïse"),
    ("https://www.linkedin.com/in/jane/", "jane"),
    ({"url": "https://linkedin.com/company/jane/"}, ""),
    ({"url": "https://linkedin.com.evil.example/in/jane/"}, ""),
    ({"query": "https://www.linkedin.com/in/jane/"}, "jane"),
    ({"query": "https://linkedin.com/company/jane/"}, ""),
    ({"url": "https://linkedin.com/in/jane", "query": "https://linkedin.com/in/other"}, ""),
    ({"url": "https://linkedin.com/in/jane", "query": "https://www.linkedin.com/in/jane/"}, "jane"),
    ({"publicIdentifier": "jane"}, ""),
])
def test_original_query_accepts_personal_linkedin_urls_only(query, expected):
    assert profile_requested_id({"originalQuery": query}) == expected
    assert profile_requested_id({}) is None


@pytest.mark.parametrize("value", ["../unsafe", "foo%2Fbar", "Full Name", "foo\\bar"])
def test_linkedin_extraction_does_not_turn_non_identifiers_into_handles(value):
    assert extract_linkedin_id(value) == ""


def test_explicit_linkedin_id_never_fuzzy_matches_different_cached_id():
    requested = Person(
        full_name="Patrick Schuler",
        linkedin_id="patrick-schuler-requested",
    )
    cached = [
        Person(
            full_name="Patrick Schuler",
            linkedin_id="different-patrick",
            linkedin_profile={"headline": "Wrong person"},
        )
    ]

    assert find_cached_person(requested, cached) is None


def test_email_match_precedes_fuzzy_name_matching():
    requested = Person(
        full_name="P. Schuler",
        email_addresses=["patrick@example.com"],
    )
    expected = Person(
        full_name="Patrick Schuler",
        linkedin_id="schulerp",
        email_addresses=["patrick@example.com"],
    )
    other = Person(
        full_name="P. Schuler",
        linkedin_id="other",
    )

    assert find_cached_person(requested, [other, expected]) is expected


def test_linkedin_cleaning_removes_links_and_technical_fields():
    payload = {
        "fullName": "Jane Doe",
        "profileUrl": "https://www.linkedin.com/in/jane-doe/",
        "headline": "Founder at Example https://example.com/team",
        "summary": "Built [Example](https://example.com) in Zurich",
        "profileImage": "https://cdn.example.com/jane.jpg",
        "entityUrn": "urn:li:fsd_profile:123",
        "tracking": "urn:li:tracking:456",
        "multiLocaleHeadline": {"en_US": "Founder"},
        "peopleAlsoViewed": [{"fullName": "Another Person"}],
        "publications": [
            {"title": "Useful research", "url": "https://example.com/paper"}
        ],
    }
    original = deepcopy(payload)

    cleaned = clean_linkedin_payload(payload)

    assert payload == original
    assert cleaned == {
        "fullName": "Jane Doe",
        "headline": "Founder at Example",
        "summary": "Built Example in Zurich",
        "publications": [{"title": "Useful research"}],
    }


@pytest.mark.parametrize("build", [
    lambda text: {"about": text, "experience": [{"description": text}]},
    lambda text: {"about": text, "experiences": [{"jobDescription": text}]},
    lambda text: {"summary": text, "positions": [{"description": text, "positions": [{"description": text}]}]},
])
def test_linkedin_cleaning_keeps_line_breaks_in_narrative_fields(build):
    text = " Built a team:\r\n•  Sales \n• Product https://example.com\n\nNow in Zurich \n"
    assert clean_linkedin_payload(build(text)) == build("Built a team:\n• Sales\n• Product\n\nNow in Zurich")


@pytest.mark.parametrize("payload", [
    {"fullName": "Jane\nDoe"},
    {"firstName": "Jane\nMarie", "lastName": "van\r\nDoe"},
])
def test_linkedin_cleaning_joins_line_breaks_in_names(payload):
    expected = {key: " ".join(value.split()) for key, value in payload.items()}
    cleaned = clean_linkedin_payload(payload)
    assert cleaned == expected
    assert profile_full_name(cleaned) == " ".join(expected.values())


def test_linkedin_cleaning_joins_line_breaks_in_short_fields():
    assert clean_linkedin_payload({
        "headline": "Founder\nInvestor",
        "experience": [{"position": "Head of\nSales", "companyName": "Example\nAG"}],
    }) == {
        "headline": "Founder Investor",
        "experience": [{"position": "Head of Sales", "companyName": "Example AG"}],
    }
