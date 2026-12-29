import pytest

from telesearch.locations import MAX_SPELLINGS, Places

places = Places()


@pytest.mark.parametrize(
    "query, location",
    [
        ("Shah Alam Seksyen 7", "Seksyen 7, Shah Alam"),
        ("sek 7 shah alam", "Residensi Contoh, Section 7, Shah Alam, Selangor"),
        ("Section 7", "Sek.7"),
        ("sek7", "Seksyen 7"),
        ("seksyen 7", "𝗦𝗲𝗸𝘀𝘆𝗲𝗻 𝟳, 𝗦𝗵𝗮𝗵 𝗔𝗹𝗮𝗺"),
        ("jln contoh 7/2", "Jalan Contoh 7/2, Seksyen 7"),
        ("shah alam", "#ShahAlam"),
        ("U12", "Seksyen U12, Shah Alam"),
    ],
)
def test_same_place(query, location):
    assert places.matches(query, location)


@pytest.mark.parametrize(
    "query, location",
    [
        ("seksyen 7", "Seksyen 17, Shah Alam"),
        ("seksyen 7", "Seksyen 70"),
        ("seksyen 7", "Seksyen 17, 7 Jalan Contoh"),
        ("seksyen 7 shah alam", "Seksyen 7, Bandar Contoh"),
        ("sek 7", "Sekolah 7"),
        ("seksyen 7", ""),
        ("", "Seksyen 7"),
        (" , ", "Seksyen 7"),
    ],
)
def test_different_place(query, location):
    assert not places.matches(query, location)


def test_search_terms_use_whole_words_only():
    terms = places.search_terms("Section 7")
    assert terms == ["seksyen 7", "section 7", "sek 7", "sec 7", "sect 7"]
    # "sec" inside "second" is not an alias.
    assert places.search_terms("Second Street") == ["second street"]


def test_search_terms_combine_and_stop_at_a_limit():
    terms = places.search_terms("jln contoh seksyen 7 shah alam")
    assert terms[0] == "jalan contoh seksyen 7 shah alam"
    assert "jln contoh seksyen 7 shah alam" in terms
    assert len(terms) == len(set(terms)) == MAX_SPELLINGS


def test_own_aliases():
    own = Places("petaling jaya:pj; broken ;:x;seksyen:sek")
    assert own.matches("pj", "Seksyen 14, Petaling Jaya")
    assert own.matches("sek 14", "Seksyen 14, Petaling Jaya")
