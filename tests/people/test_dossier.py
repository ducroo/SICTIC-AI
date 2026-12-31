import pytest

from lib.datasets.models import Chunk
from lib.people.dossier import (
    MAX_FULL_DOCUMENT_CHARACTERS,
    build_person_dossier,
    is_personal_document,
    person_in_filename,
)


@pytest.fixture(autouse=True)
def parsed_dataset_path(mocker, mock_env):
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[Person(full_name="Stefan Muster")])
    mocker.patch(
        "lib.people.dossier.dataset_parsed_path",
        return_value="docling_data/datasets2md/sampleco",
    )


def _chunk(document_name: str, text: str = "Stefan Muster is mentioned.") -> Chunk:
    return Chunk(
        chunk_id=f"{document_name}-1",
        document_name=document_name,
        page_number=1,
        last_modified=0.0,
        text=text,
        score=1.0,
    )


def test_person_in_filename_requires_name_tokens():
    assert person_in_filename("CV Stefan Muster.pdf", "Stefan Muster")
    assert person_in_filename("S Muster passport.pdf", "Stefan Muster")
    assert not person_in_filename("Sampleco Investor Pitch.pdf", "Sample Co")
    assert not person_in_filename("Muster customer contract.pdf", "Stefan Muster")


def test_personal_document_uses_precise_phrases():
    assert is_personal_document("CVs of founders.pdf")
    assert is_personal_document("curriculum_vitae.pdf")
    assert is_personal_document("criminal record.pdf")
    assert is_personal_document("reference letter.pdf")
    assert not is_personal_document("customer contract.pdf")
    assert not is_personal_document("employment regulations.pdf")
    assert not is_personal_document("background information.pdf")


@pytest.mark.asyncio
async def test_personal_document_expands_once(mocker):
    chunks = [
        _chunk("CVs of founders.pdf"),
        _chunk("CVs of founders.pdf", "Stefan Muster has another mention."),
    ]
    mocker.patch(
        "lib.people.dossier.get_filtered_chunks",
        return_value=chunks,
    )
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = "Complete founder CV document."

    dossier, mentions = await build_person_dossier(
        "sampleco",
        "Stefan Muster",
        "Who is Stefan Muster?",
    )

    assert len(dossier) == 1
    assert dossier[0].text == "Complete founder CV document."
    assert mentions == []
    storage.read_text.assert_called_once()


@pytest.mark.asyncio
async def test_cv_with_en_dash_expands_after_identity_match(mocker):
    filename = "applications/CV–SMuster-BusinessDev.pdf"
    named_page = _chunk(filename)
    second_page = named_page.model_copy(update={
        "chunk_id": f"{filename}-2",
        "page_number": 2,
        "text": "Experience organising events.",
    })
    other_cv = _chunk("applications/CV–Other-Applicant.pdf", "Another applicant.")
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch(
        "lib.people.dossier.iter_parsed_chunks",
        return_value=iter([named_page, second_page, other_cv]),
    )
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = f"{named_page.text}\n\n{second_page.text}"

    dossier, mentions = await build_person_dossier("sampleco", "Stefan Muster", "")

    assert [(doc.document_name, doc.page_number, doc.text) for doc in dossier] == [
        (filename, "all", storage.read_text.return_value),
    ]
    assert mentions == []
    storage.read_text.assert_called_once_with(f"docling_data/datasets2md/sampleco/{filename}.md")


@pytest.mark.asyncio
async def test_cv_filename_matches_unique_name_across_accent_variants(mocker):
    from lib.people.model import Person

    person = Person(full_name="Stefan Mùster")
    filename = "applications/CV_STEFAN_MUSTER.pdf"
    cv = _chunk(filename, "Stefan Múster\n\nExperience organising events.")
    unrelated_mention = _chunk("meeting notes.pdf", "Stefan Muster participated.")
    generic_file = _chunk("Stefan Muster meeting notes.pdf", "Unattributed notes.")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[person])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch(
        "lib.people.dossier.iter_parsed_chunks",
        return_value=[cv, unrelated_mention, generic_file],
    )
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = f"{cv.text}\n\nOther experience on page two."

    dossier, mentions = await build_person_dossier("sampleco", person.full_name, "", person=person)

    assert [(doc.document_name, doc.page_number, doc.text) for doc in dossier] == [
        (filename, "all", storage.read_text.return_value),
    ]
    assert mentions == []
    storage.read_text.assert_called_once_with(f"docling_data/datasets2md/sampleco/{filename}.md")


@pytest.mark.asyncio
async def test_cv_filename_accent_fallback_requires_a_unique_roster_name(mocker):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person

    first = Person(full_name="Stefan Mùster", linkedin_id="stefan-one")
    second = Person(full_name="Stefan Múster", linkedin_id="stefan-two")
    cv = _chunk("CV_STEFAN_MUSTER.pdf", "Experience organising events.")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[first, second])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[cv])

    assert await get_filtered_chunks("sampleco", first.full_name, "", person=first) == []
    assert await get_filtered_chunks("sampleco", second.full_name, "", person=second) == []


@pytest.mark.asyncio
async def test_pdf_and_markdown_resumes_expand_from_their_parsed_paths(mocker):
    chunks = [
        _chunk(
            "resumes/Peter-Muster-2025-CV.pdf",
            "Peter Muster is mentioned in his CV.",
        ),
        _chunk(
            "resumes/Peter Muster-resume.md",
            "Peter Muster is mentioned in his resume.",
        ),
    ]
    mocker.patch(
        "lib.people.dossier.get_filtered_chunks",
        return_value=chunks,
    )
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    parsed_documents = {
        (
            "docling_data/datasets2md/sampleco/"
            "resumes/Peter-Muster-2025-CV.pdf.md"
        ): "Complete PDF resume.",
        (
            "docling_data/datasets2md/sampleco/"
            "resumes/Peter Muster-resume.md"
        ): "Complete Markdown resume.",
    }
    storage.exists.side_effect = parsed_documents.__contains__
    storage.read_text.side_effect = parsed_documents.__getitem__

    dossier, mentions = await build_person_dossier(
        "sampleco",
        "Peter Muster",
        "Who is Peter Muster?",
    )

    assert [document.document_name for document in dossier] == [
        "resumes/Peter Muster-resume.md",
        "resumes/Peter-Muster-2025-CV.pdf",
    ]
    assert [document.text for document in dossier] == [
        "Complete Markdown resume.",
        "Complete PDF resume.",
    ]
    assert mentions == []


@pytest.mark.asyncio
async def test_generic_document_remains_a_chunk(mocker):
    chunk = _chunk("Customer Contract Examples.pdf")
    mocker.patch(
        "lib.people.dossier.get_filtered_chunks",
        return_value=[chunk],
    )
    storage = mocker.patch("lib.people.dossier.get_storage").return_value

    dossier, mentions = await build_person_dossier(
        "sampleco",
        "Stefan Muster",
        "Who is Stefan Muster?",
    )

    assert dossier == []
    assert mentions == [chunk]
    storage.read_text.assert_not_called()


@pytest.mark.asyncio
async def test_oversized_personal_document_remains_a_chunk(mocker):
    chunk = _chunk("Stefan Muster CV.pdf")
    mocker.patch(
        "lib.people.dossier.get_filtered_chunks",
        return_value=[chunk],
    )
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = "x" * (MAX_FULL_DOCUMENT_CHARACTERS + 1)

    dossier, mentions = await build_person_dossier(
        "sampleco",
        "Stefan Muster",
        "Who is Stefan Muster?",
    )

    assert dossier == []
    assert mentions == [chunk]


def test_unique_ordered_combinations_and_short_exact_names():
    from lib.people.dossier import _unique_name_phrases
    names = ("Valentina Carla Mercedes Muster", "Maarten Lucas Steven du Bois de Monte", "Li Bo")
    variants = _unique_name_phrases(names, 8)
    assert "valentina muster" in variants[0]
    assert "lucas du bois de monte" in variants[1]
    assert "du de" not in variants[1]
    assert "li bo" in variants[2]
    assert "muster valentina" not in variants[0]


def test_all_shared_combinations_are_ambiguous_even_short_exact_names():
    from lib.people.dossier import _unique_name_phrases
    variants = _unique_name_phrases(("Valentina Carla Muster", "Valentina Maria Muster"), 8)
    assert all("valentina muster" not in names for names in variants)
    assert "valentina carla muster" in variants[0]
    assert not _unique_name_phrases(("Li Bo", "Li Ming Bo"), 8)[0]
    assert not any(_unique_name_phrases(("Stefan Muster", "Stefan Muster"), 8))


def test_full_word_normalization():
    from lib.people.dossier import _phrase_pattern, _matches_phrase
    pattern = _phrase_pattern(frozenset({"valentina muster"}))
    assert _matches_phrase(pattern, "CV_VALENTINA-MUSTER.pdf")
    assert _matches_phrase(pattern, "Valentina\nMuster")
    assert not _matches_phrase(pattern, "Valentina Mustert")
    assert not _matches_phrase(pattern, "Valentina Muster2")
    assert not _matches_phrase(pattern, "NotValentina Muster")
    assert not _matches_phrase(pattern, "Valentina is friends with Muster")


@pytest.mark.asyncio
async def test_scan_recovers_short_names_filenames_and_contacts_without_semantic_search(mocker):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person
    target = Person(full_name="Valentina Carla Mercedes Muster", email_addresses=["v@example.com"],
                    linkedin_id="valentina-muster")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[target])
    sync = mocker.patch("lib.people.dossier.sync_datasets")
    chunks = [
        _chunk("CV_Valentina_Muster.pdf", "Work history without a name"),
        _chunk("letter.pdf", "Valentina Muster wrote this."),
        _chunk("email.pdf", "Contact v@example.com"),
        _chunk("link.pdf", "https://www.linkedin.com/in/valentina-muster/"),
        _chunk("other.pdf", "Valentina Mustert wrote this."),
    ]
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=iter(chunks))
    result = await get_filtered_chunks("sampleco", target.full_name, "unused", person=target)
    assert result == chunks[:4]
    sync.assert_awaited_once_with(["sampleco"], raise_on_error=True)


@pytest.mark.asyncio
async def test_ambiguous_names_need_contact_evidence(mocker):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person
    one = Person(full_name="Valentina Carla Muster", email_addresses=["one@example.com"])
    two = Person(full_name="Valentina Maria Muster", email_addresses=["two@example.com"])
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[one, two])
    mocker.patch("lib.people.dossier.sync_datasets")
    chunks = [_chunk("a.pdf", "Valentina Muster"),
              _chunk("b.pdf", "Valentina Muster one@example.com"),
              _chunk("c.pdf", "Valentina Muster two@example.com")]
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=iter(chunks))
    assert await get_filtered_chunks("sampleco", one.full_name, "", person=one) == [chunks[1]]


@pytest.mark.asyncio
async def test_short_name_document_expands_and_deduplicates(mocker):
    from lib.people.model import Person
    person = Person(full_name="Valentina Carla Mercedes Muster")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[person])
    mocker.patch("lib.people.dossier.sync_datasets")
    cv = _chunk("CV_Valentina_Muster.pdf", "Professional history")
    passage = _chunk("meeting.pdf", "Valentina Muster participated.")
    second = passage.model_copy(update={"chunk_id": "meeting-2", "page_number": 2})
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=iter([cv, cv, passage, passage, second]))
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = "Full resume"
    dossier, mentions = await build_person_dossier("sampleco", person.full_name, "", person=person)
    assert len(dossier) == 1
    assert len(mentions) == 2
    assert {c.chunk_id for c in mentions} == {passage.chunk_id, second.chunk_id}
    storage.read_text.assert_called_once()


@pytest.mark.asyncio
async def test_missing_roster_and_sync_failure_are_not_empty_evidence(mocker):
    from lib.people.dossier import get_filtered_chunks
    read = mocker.patch("lib.people.dossier.persons_in_dataset", side_effect=FileNotFoundError("roster"))
    with pytest.raises(FileNotFoundError):
        await get_filtered_chunks("sampleco", "Stefan Muster", "")
    read.side_effect = None
    read.return_value = []
    mocker.patch("lib.people.dossier.sync_datasets", side_effect=RuntimeError("ingestion"))
    with pytest.raises(RuntimeError, match="ingestion"):
        await get_filtered_chunks("sampleco", "Stefan Muster", "")


def test_enriched_person_keeps_roster_identity(mocker):
    from lib.people.dossier import _identity_filter, _matches_phrase
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[Person(full_name="Jane Doe")])
    enriched = Person(full_name="Jane Doe", linkedin_id="jane-doe")
    target, pattern, _, _ = _identity_filter("sampleco", enriched.full_name, enriched)
    assert target is enriched
    assert _matches_phrase(pattern, "Jane Doe")


def test_title_in_the_linkedin_name_does_not_match_other_people(mocker):
    from lib.people.dossier import _identity_filter, _matches_phrase
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[
        Person(full_name="Annabelle Muster", linkedin_id="annabelle-muster"),
        Person(full_name="Annabelle Beispiel", linkedin_id="annabelle-beispiel"),
    ])
    enriched = Person(full_name="Dr. Annabelle Muster, Board Member", linkedin_id="annabelle-muster")
    _, pattern, _, _ = _identity_filter("sampleco", enriched.full_name, enriched)
    assert _matches_phrase(pattern, "Annabelle Muster")
    assert not _matches_phrase(pattern, "Dr. Annabelle Beispiel")
    assert not _matches_phrase(pattern, "She is a board member")


@pytest.mark.parametrize("roster_name", ["Joerg Mueller", ""])
def test_the_whole_linkedin_name_also_finds_a_person(mocker, roster_name):
    from lib.people.dossier import _identity_filter, _matches_phrase
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[
        Person(full_name=roster_name, linkedin_id="joerg-mueller"),
    ])
    enriched = Person(full_name="Jörg A. Müller", linkedin_id="joerg-mueller")
    _, pattern, _, _ = _identity_filter("sampleco", enriched.full_name, enriched)
    assert _matches_phrase(pattern, "Founder: Jörg A. Müller")


def test_person_outside_the_roster_matches_only_on_the_whole_linkedin_name(mocker):
    from lib.people.dossier import _identity_filter, _matches_phrase
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[])
    name = "Dr. Anna Example, Board Member"
    outsider = Person(full_name=name, linkedin_id="anna-example", linkedin_profile={"fullName": name})
    _, pattern, _, _ = _identity_filter("sampleco", name, outsider)
    assert _matches_phrase(pattern, "Speaker: Dr. Anna Example, Board Member")
    assert not _matches_phrase(pattern, "Dr. Anna Other")
    assert not _matches_phrase(pattern, "She is a board member")


def test_person_outside_the_roster_also_matches_on_the_requested_name(mocker):
    from lib.people.dossier import _identity_filter, _matches_phrase
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[])
    name = "Dr. Anna Example, Board Member"
    outsider = Person(full_name=name, linkedin_id="anna-example", linkedin_profile={"fullName": name})
    _, pattern, _, _ = _identity_filter("sampleco", "Anna Example", outsider)
    assert _matches_phrase(pattern, "Speaker: Anna Example")
    assert not _matches_phrase(pattern, "Dr. Anna Other")
    assert not _matches_phrase(pattern, "She is a board member")


def test_email_address_of_a_person_without_a_name_is_not_a_name(mocker):
    from lib.people.dossier import _identity_filter, _matches_phrase
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[])
    person = Person(email_addresses=["anna@example-startup.com"])
    _, pattern, _, _ = _identity_filter("sampleco", person.display_name, person)
    assert not _matches_phrase(pattern, "www.example-startup.com")


def test_person_outside_the_roster_without_linkedin_still_matches_on_parts_of_the_name(mocker):
    from lib.people.dossier import _identity_filter, _matches_phrase
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[])
    _, pattern, _, _ = _identity_filter("sampleco", "Annabelle Maria Example", None)
    assert _matches_phrase(pattern, "Annabelle Example")


@pytest.mark.asyncio
async def test_large_named_document_keeps_nameless_pages_once(mocker):
    mocker.patch("lib.people.dossier.sync_datasets")
    a = _chunk("Stefan Muster CV.pdf", "Relevant experience")
    b = a.model_copy(update={"chunk_id": "second", "page_number": 2, "text": "More experience"})
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=iter([a, b, a]))
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = "x" * (MAX_FULL_DOCUMENT_CHARACTERS + 1)
    dossier, mentions = await build_person_dossier("sampleco", "Stefan Muster", "")
    assert not dossier
    assert {c.chunk_id for c in mentions} == {a.chunk_id, b.chunk_id}
    assert len(mentions) == 2
    storage.read_text.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("filename,identifier", [
    ("track-record/eloïse-exemple.md", "eloïse-exemple"),
    ("data-room/ELOÏSE-EXEMPLE.pdf", "eloïse-exemple"),
    ("documents/account-123.docx", "account-123"),
])
async def test_exact_identifier_filename_expands_full_document_once_without_name_in_text(mocker, filename, identifier):
    from lib.people.model import Person
    person = Person(full_name="Different Display Name", linkedin_id=identifier)
    first = _chunk(filename, "First page without personal names")
    second = first.model_copy(update={"chunk_id": "second", "page_number": 2, "text": "Second page"})
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[person])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[first, second, first])
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = "Complete document including material absent from the chunks"
    dossier, mentions = await build_person_dossier("sampleco", person.full_name, "", person=person)
    assert len(dossier) == 1
    assert dossier[0].text == storage.read_text.return_value
    assert dossier[0].document_name == filename
    assert dossier[0].page_number == "all"
    assert mentions == []
    storage.read_text.assert_called_once()


@pytest.mark.asyncio
async def test_identifier_filename_requires_exact_stem_not_prefix_suffix_or_directory(mocker):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person
    person = Person(full_name="Different Display Name", linkedin_id="account-123")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[person])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[
        _chunk(name, "No personal attribution") for name in [
            "account-1234.md", "account-123-notes.md", "account-123/overview.md",
        ]
    ])
    assert await get_filtered_chunks("sampleco", person.full_name, "", person=person) == []


@pytest.mark.asyncio
async def test_distinct_accented_identifier_does_not_claim_ascii_persons_document(mocker):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person
    first = Person(full_name="First Person", linkedin_id="clément")
    second = Person(full_name="Second Person", linkedin_id="clement")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[first, second])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[_chunk("track-record/clement.md", "No names")])
    assert await get_filtered_chunks("sampleco", first.full_name, "", person=first) == []
    assert len(await get_filtered_chunks("sampleco", second.full_name, "", person=second)) == 1


@pytest.mark.asyncio
async def test_duplicate_name_only_people_do_not_bypass_existing_name_ambiguity(mocker):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person
    first, second = Person(full_name="Same Person"), Person(full_name="Same Person")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[first, second])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[_chunk("same-person.md", "No names")])
    assert await get_filtered_chunks("sampleco", first.full_name, "", person=first) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("provide_person", [False, True])
async def test_name_only_request_cannot_claim_filename_shared_by_named_people_with_distinct_ids(mocker, provide_person):
    from lib.people.dossier import get_filtered_chunks
    from lib.people.model import Person
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[
        Person(full_name="Same Person", linkedin_id="owner-one"),
        Person(full_name="Same Person", linkedin_id="owner-two"),
    ])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[_chunk("same-person.md", "No names")])
    subject = Person(full_name="Same Person") if provide_person else None
    assert await get_filtered_chunks("sampleco", "Same Person", "", person=subject) == []


@pytest.mark.asyncio
async def test_unique_identifier_can_select_a_document_despite_duplicate_display_names(mocker):
    from lib.people.model import Person
    first = Person(full_name="Same Person", linkedin_id="owner-one")
    second = Person(full_name="Same Person", linkedin_id="owner-two")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[first, second])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[_chunk("owner-one.md", "No names")])
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = True
    storage.read_text.return_value = "Complete dedicated record"
    dossier, mentions = await build_person_dossier("sampleco", first.full_name, "", person=first)
    assert [doc.text for doc in dossier] == ["Complete dedicated record"]
    assert mentions == []
    assert await build_person_dossier("sampleco", second.full_name, "", person=second) == ([], [])


@pytest.mark.asyncio
@pytest.mark.parametrize("full_text", [None, "x" * (MAX_FULL_DOCUMENT_CHARACTERS + 1)])
async def test_identifier_document_retains_chunk_fallback_for_missing_or_large_parsed_document(mocker, full_text):
    from lib.people.model import Person
    person = Person(full_name="Different Display Name", linkedin_id="account-123")
    chunk = _chunk("track-record/account-123.md", "No names")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[person])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[chunk])
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    storage.exists.return_value = full_text is not None
    storage.read_text.return_value = full_text
    dossier, mentions = await build_person_dossier("sampleco", person.full_name, "", person=person)
    assert dossier == []
    assert mentions == [chunk]


@pytest.mark.asyncio
async def test_identifier_match_does_not_add_linkedin_json_to_dossier(mocker):
    from lib.people.model import Person
    person = Person(full_name="Different Display Name", linkedin_id="account-123")
    mocker.patch("lib.people.dossier.persons_in_dataset", return_value=[person])
    mocker.patch("lib.people.dossier.sync_datasets")
    mocker.patch("lib.people.dossier.iter_parsed_chunks", return_value=[_chunk("linkedin/account-123.json", "No names")])
    storage = mocker.patch("lib.people.dossier.get_storage").return_value
    assert await build_person_dossier("sampleco", person.full_name, "", person=person) == ([], [])
    storage.read_text.assert_not_called()
