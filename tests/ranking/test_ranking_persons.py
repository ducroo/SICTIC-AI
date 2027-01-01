import pytest

from lib.people.model import Person
from skills.ranking.ranking_persons import (
    _resolve_members,
    rank_person_rows,
    ranking_persons,
)


MEMBERS = [
    Person(
        full_name="Uli Muster",
        linkedin_id="uli-muster",
        email_addresses=["uli@muster.example", "uli.muster@investor.sictic.ch"],
    ),
    Person(
        full_name="Jane Doe",
        linkedin_id="jane-doe",
        email_addresses=["jane@sictic.ch"],
    ),
]


def test_resolve_members_uses_person_matching_for_candidates_and_optouts():
    selected = _resolve_members(
        MEMBERS,
        candidates=["uli@muster.example", "Jane Doe"],
        optout=["jane-doe"],
    )

    assert selected == [MEMBERS[0]]


def test_resolve_members_reports_unknown_requested_candidate():
    with pytest.raises(ValueError, match="Missing Member"):
        _resolve_members(MEMBERS, candidates=["Missing Member"], optout=None)


@pytest.mark.parametrize("reference", ["eloïse", "https://linkedin.com/in/elo%C3%AFse/"])
def test_ranking_filters_use_original_handle(reference):
    person = Person(full_name="Unrelated display name", linkedin_id="eloïse")
    assert _resolve_members([person], candidates=[reference], optout=None) == [person]
    assert _resolve_members([person], candidates=None, optout=[reference]) == []


@pytest.mark.asyncio
async def test_ranking_reads_slug_filename_but_returns_canonical_id(mock_env, mocker):
    person = Person(full_name="Eloïse", linkedin_id="eloïse")
    mocker.patch("skills.ranking.ranking_persons.persons_in_dataset", return_value=[person])

    class Profile:
        identifier = "eloïse"
        path = "person_profile/eloïse-manual.md"

        def content(self):
            return "Full-name: Eloïse\nlinkedin-id: eloïse\nEmail-addresses: \n\nProfile"

    mocker.patch("skills.ranking.ranking_persons.select_insights", return_value=[Profile()])
    item = {"id": "eloïse", "text": "Profile", "rank": 1, "rationale": "Strong fit"}
    ranker = mocker.patch("skills.ranking.ranking_persons.ranking_top_k", return_value=([item], 1))
    mocker.patch("skills.ranking.ranking_persons.ranking_rationale", return_value=[item])
    rows = await rank_person_rows()
    assert list(ranker.await_args.kwargs["all_profiles"]) == ["eloïse"]
    assert rows[0]["linkedin_id"] == "eloïse"

    engine = mocker.AsyncMock(return_value=([item], 1))
    assert await rank_person_rows(engine=engine) == rows
    assert engine.await_args == ranker.await_args
    ranker.assert_awaited_once()


@pytest.mark.asyncio
async def test_ranking_rejects_ambiguous_filename_even_when_one_owner_is_excluded(mock_env, mocker):
    mocker.patch("skills.ranking.ranking_persons.persons_in_dataset", return_value=[
        Person(linkedin_id="one.two"), Person(linkedin_id="one-two"),
    ])
    with pytest.raises(ValueError, match="collision"):
        await rank_person_rows(candidates=["one.two"])


@pytest.mark.asyncio
async def test_rank_person_rows_uses_roster_metadata_and_linkedin_id(mock_env, mocker):
    mocker.patch(
        "skills.ranking.ranking_persons.persons_in_dataset",
        return_value=MEMBERS,
    )
    class FakeProfile:
        identifier = "uli-muster"
        path = "person_profile/uli-muster-model.md"

        def content(self):
            return "Profile body without metadata headers"

    select = mocker.patch(
        "skills.ranking.ranking_persons.select_insights",
        return_value=[FakeProfile()],
    )
    mocker.patch(
        "skills.ranking.ranking_persons.ranking_top_k",
        return_value=(
            [{"id": "uli-muster", "text": "Profile body", "rank": 1}],
            1,
        ),
    )
    mocker.patch(
        "skills.ranking.ranking_persons.ranking_rationale",
        return_value=[
            {
                "id": "uli-muster",
                "text": "Profile body",
                "rank": 1,
                "rationale": "Strong fit.",
            }
        ],
    )

    rows = await rank_person_rows(
        source_dossiers=["sictic-members"],
        skill="person_profile",
        objective="Find experts",
        candidates=["Uli Muster"],
        top_k=1,
    )

    select.assert_called_once_with(["sictic-members"], "person_profile")

    assert rows == [
        {
            "rank": 1,
            "full_name": "Uli Muster",
            "email_addresses": [
                "uli@muster.example",
                "uli.muster@investor.sictic.ch",
            ],
            "linkedin_id": "uli-muster",
            "rationale": "Strong fit.",
        }
    ]


@pytest.mark.asyncio
async def test_rank_person_rows_filters_people_before_reading_profiles(mock_env, mocker):
    mocker.patch(
        "skills.ranking.ranking_persons.persons_in_dataset",
        return_value=MEMBERS,
    )

    class FakeProfile:
        def __init__(self, identifier):
            self.identifier = identifier
            self.path = f"person_profile/{identifier}-model.md"

        def content(self):
            if self.identifier == "jane-doe":
                raise AssertionError("excluded profile must not be read")
            return "Uli profile"

    mocker.patch(
        "skills.ranking.ranking_persons.select_insights",
        return_value=[FakeProfile("uli-muster"), FakeProfile("jane-doe")],
    )
    ranking = mocker.patch(
        "skills.ranking.ranking_persons.ranking_top_k",
        return_value=([{"id": "uli-muster", "text": "Uli profile", "rank": 1}], 1),
    )
    mocker.patch(
        "skills.ranking.ranking_persons.ranking_rationale",
        return_value=[
            {
                "id": "uli-muster",
                "text": "Uli profile",
                "rank": 1,
                "rationale": "Strong fit.",
            }
        ],
    )

    await rank_person_rows(
        candidates=["Uli Muster", "Jane Doe"],
        optout=["jane@sictic.ch"],
        top_k=1,
    )

    assert ranking.await_args.kwargs["all_profiles"] == {
        "uli-muster": "Uli profile"
    }


@pytest.mark.asyncio
async def test_ranking_persons_renders_structured_rows_as_markdown(mock_env, mocker):
    mocker.patch(
        "skills.ranking.ranking_persons.rank_person_rows",
        return_value=[
            {
                "rank": 1,
                "full_name": "Uli Muster",
                "email_addresses": [
                    "uli@muster.example",
                    "uli.muster@investor.sictic.ch",
                ],
                "linkedin_id": "uli-muster",
                "rationale": "Strong fit.",
            }
        ],
    )

    result = await ranking_persons(
        objective="Find experts",
        top_k=1,
    )

    assert "| Rank | Full Name | Email Addresses | LinkedIn ID | Rationale |" in result
    assert (
        "| 1 | Uli Muster | uli@muster.example, uli.muster@investor.sictic.ch | "
        "uli-muster | Strong fit. |"
    ) in result
