import pytest
from lib.people.discovery import _parse_manual_persons_table, _render_manual_persons_table

from lib.people import Person, markdown_table_to_person_objects


@pytest.mark.parametrize("raw_id,expected", [
    ("egl%c4%97-pavyzd%c5%bei%c5%abt%c4%97-phd-123456ab", "eglė-pavyzdžiūtė-phd-123456ab"),
    ("https://www.linkedin.com/in/elo%C3%AFse-casartelli/?tracking=1", "eloïse-casartelli"),
    ("ELOI\u0308SE-CASARTELLI", "eloïse-casartelli"),
    ("jane_doe-123", "jane_doe-123"),
    ("", ""),
])
def test_roster_writer_stores_canonical_readable_linkedin_ids(raw_id, expected):
    person = Person(full_name="Original Name", linkedin_id=raw_id,
                    email_addresses=["person@example.com"])
    original_id = person.linkedin_id
    markdown = _render_manual_persons_table("example", [person])
    assert markdown.splitlines()[-1] == f"| Original Name | {expected} | person@example.com |"
    assert _parse_manual_persons_table(markdown)[0].linkedin_id == expected
    assert person.linkedin_id == original_id


def test_roster_writer_keeps_accented_and_ascii_identities_distinct():
    people = [Person(full_name="Jérôme Exemple", linkedin_id="j%C3%A9r%C3%B4me-exemple"),
              Person(full_name="Jerome Exemple", linkedin_id="jerome-exemple")]
    markdown = _render_manual_persons_table("example", people)
    assert "| Jérôme Exemple | jérôme-exemple |" in markdown
    assert "| Jerome Exemple | jerome-exemple |" in markdown
    assert [p.linkedin_id for p in _parse_manual_persons_table(markdown)] == ["jérôme-exemple", "jerome-exemple"]


def test_markdown_table_to_people_preserves_identity_adhoc_data_and_order():
    markdown = r"""# Experts

| Rank | Full Name | Email Addresses | LinkedIn ID | Rationale |
|---|---|---|---|---|
| 1 | Nina Example | nina@example.com | https://linkedin.com/in/nina-example/ | Hardware \| SaaS |
| 2 | No Email | | no-email | Market access |
"""

    people = markdown_table_to_person_objects(
        markdown,
        tag="expert_search:avientus",
    )

    assert [person.full_name for person in people] == ["Nina Example", "No Email"]
    assert people[0].email_addresses == ["nina@example.com"]
    assert people[0].linkedin_id == "nina-example"
    assert people[0].adhoc_data["expert_search:avientus"] == {
        "rank": "1",
        "rationale": "Hardware | SaaS",
    }


def test_person_merge_combines_preferences_and_namespaced_adhoc_data():
    person = Person(
        full_name="Nina Example",
        adhoc_data={
            "expert_search:avientus": {"rank": "1"},
            "member_preferences": {"deep_dive_invitation": "standard"},
        },
    )
    person.merge(
        Person(
            email_addresses=["nina@investor.sictic.ch"],
            adhoc_data={
                "expert_search:avientus": {"rationale": "Relevant"},
                "member_preferences": {"deep_dive_invitation": "fewer"},
            },
        )
    )

    assert person.adhoc_data["member_preferences"]["deep_dive_invitation"] == "fewer"
    assert person.adhoc_data["expert_search:avientus"] == {
        "rank": "1",
        "rationale": "Relevant",
    }


@pytest.mark.parametrize("headers", [
    "full_name | linkedin_id | email_addresses",
    "full-name | linkedin-id | email-addresses",
    "fullName | linkedinId | emailAddresses",
    r"full\_name | linkedin\_id | email\_addresses",
])
def test_person_table_parser_matches_roster_identity_headers(headers):
    markdown = f"| {headers} |\n|---|---|---|\n| Jane Doe | jane-123 | jane@example.com |"
    people = markdown_table_to_person_objects(markdown, tag="review")
    assert people == _parse_manual_persons_table(markdown)
    assert people == [Person(full_name="Jane Doe", linkedin_id="jane-123", email_addresses=["jane@example.com"])]


def test_person_table_parser_accepts_emphasized_underscore_headers():
    markdown = "| **full_name** | `linkedin_id` | __email_addresses__ |\n|---|---|---|\n| Jane Doe | jane-123 | jane@example.com |"
    people = markdown_table_to_person_objects(markdown, tag="review")
    assert people[0].linkedin_id == "jane-123"
    assert people[0].full_name == "Jane Doe"
    assert people[0].email_addresses == ["jane@example.com"]
