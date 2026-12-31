import pytest
from skills.persons_in_dataset.persons_in_dataset import persons_in_dataset_as_person_objects
from lib.insights import InsightFile
from lib.people.discovery import persons_in_dataset
from lib.people.model import Person
from lib.storage import get_storage


def _manual_path(dataset: str) -> str:
    return InsightFile(
        dataset=dataset,
        skill="persons_in_dataset",
        model="manual",
    ).path


def test_roster_preserves_unicode_and_keeps_distinct_ascii_handle(mock_env):
    get_storage().write_text(_manual_path("sictic-members"),
        "| full-name | linkedin-id |\n|---|---|\n"
        "| Eloïse | eloïse |\n| Other | eloise |\n"
        "| Same Unicode ID | https://linkedin.com/in/elo%C3%AFse/ |\n")
    assert [p.linkedin_id for p in persons_in_dataset("sictic-members")] == ["eloïse", "eloise"]


def test_persons_in_dataset_reads_manual_insight_table(mock_env):
    storage = get_storage()
    manual_path = _manual_path("sictic-members")
    storage.write_text(
        manual_path,
        "\n".join(
            [
                "# Persons in sictic-members",
                "",
                "| full-name | linkedin-id | email-addresses |",
                "|---|---|---|",
                "| Uli Muster | uli-muster | uli@muster.example, uli.muster@investor.sictic.ch |",
                "| Jane Doe | | jane@example.com |",
                "| | no-name | |",
                "| | |",
            ]
        )
        + "\n",
    )

    persons = persons_in_dataset("sictic-members")

    assert persons == [
        Person(
            full_name="Uli Muster",
            linkedin_id="uli-muster",
            email_addresses=["uli@muster.example", "uli.muster@investor.sictic.ch"],
        ),
        Person(
            full_name="Jane Doe",
            linkedin_id="",
            email_addresses=["jane@example.com"],
        ),
        Person(full_name="", linkedin_id="no-name"),
    ]


def test_persons_in_dataset_reads_manual_insight_url_list(mock_env):
    storage = get_storage()
    manual_path = _manual_path("sictic-members")
    storage.write_text(
        manual_path,
        "\n".join(
            [
                "# Persons in sictic-members",
                "",
                "https://www.linkedin.com/in/ulimuster/",
                "https://www.linkedin.com/in/jane-doe/?originalSubdomain=ch",
                "not a profile",
            ]
        )
        + "\n",
    )

    persons = persons_in_dataset("sictic-members")

    assert persons == [
        Person(full_name="", linkedin_id="ulimuster"),
        Person(full_name="", linkedin_id="jane-doe"),
    ]


def test_persons_in_dataset_ignores_linkedin_example_in_intro(mock_env):
    storage = get_storage()
    manual_path = _manual_path("sictic-members")
    storage.write_text(
        manual_path,
        "\n".join(
            [
                "# Persons in sictic-members",
                "",
                "LinkedIn URL = [https://www.linkedin.com/in/linkedinID](https://www.linkedin.com/in/linkedinID)",
                "",
                "| full-name | linkedin-id | email-addresses |",
                "|---|---|---|",
                "| Uli Muster | uli-muster | uli@muster.example |",
            ]
        )
        + "\n",
    )

    persons = persons_in_dataset("sictic-members")

    assert persons == [
        Person(
            full_name="Uli Muster",
            linkedin_id="uli-muster",
            email_addresses=["uli@muster.example"],
        )
    ]


def test_persons_in_dataset_reads_legacy_manual_table_headers(mock_env, mocker):
    storage = get_storage()
    manual_path = _manual_path("sictic-members")
    storage.write_text(
        manual_path,
        "\n".join(
            [
                "# Persons in sictic-members",
                "",
                "Deal leads, feel free to add or remove employees \\- SICTIC-AI will remember the edits.",
                "",
                "| full\\_name | linkedin_id |",
                "| :---- | :---- |",
                "| Patrick Tester | testerp |",
            ]
        )
        + "\n",
    )
    adapter_cls = mocker.patch("skills.persons_in_dataset.persons_in_dataset.LinkedInResolver")
    adapter_cls.return_value.get_cached_persons.return_value = [
        Person(full_name="Patrick Tester", linkedin_id="testerp", email_addresses=["patrick@example.com"])
    ]

    persons = persons_in_dataset("sictic-members")

    assert persons == [
        Person(
            full_name="Patrick Tester",
            linkedin_id="testerp",
        )
    ]


@pytest.mark.asyncio
async def test_persons_in_dataset_writes_discovered_people_to_manual_insight(mock_env, mocker):
    storage = get_storage()
    manual_path = _manual_path("sictic-members")

    adapter_cls = mocker.patch("skills.persons_in_dataset.persons_in_dataset.LinkedInResolver")
    adapter_cls.return_value.get_cached_persons.return_value = [
        Person(full_name="Uli Muster", linkedin_id="uli-muster", email_addresses=["uli@muster.example"]),
        Person(full_name="", linkedin_id="jane-doe"),
    ]

    persons = await persons_in_dataset_as_person_objects("sictic-members")

    assert persons == [
        Person(full_name="Uli Muster", linkedin_id="uli-muster", email_addresses=["uli@muster.example"]),
        Person(full_name="", linkedin_id="jane-doe"),
    ]
    assert storage.exists(manual_path)
    assert storage.read_text(manual_path) == "\n".join(
        [
            "# Persons in sictic-members",
            "",
            "Deal leads, feel free to add or remove employees - SICTIC-AI will remember the edits; this file will never be overwritten.",
            "",
            "| full-name | linkedin-id | email-addresses |",
            "|---|---|---|",
            "| Uli Muster | uli-muster | uli@muster.example |",
            "|  | jane-doe |  |",
            "",
        ]
    )


@pytest.mark.asyncio
async def test_persons_in_dataset_preserves_unsupported_manual_roster(mock_env):
    storage = get_storage()
    manual_path = _manual_path("sictic-members")
    storage.write_text(manual_path, "")
    with pytest.raises(ValueError, match="Unsupported manual"):
        await persons_in_dataset_as_person_objects("sictic-members")
    assert storage.read_text(manual_path) == ""
