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
        ("Seksyen U8", "Section U-8, Shah Alam"),
        ("Contoh Shah Alam", "Residensi Contoh, Seksyen 7, Shah Alam"),
        ("Taman Sri Muda", "Tmn Seri Muda, Shah Alam"),
        ("Bukit Jelutong", "Bkt Jelutong"),
        ("Presint 9", "Precinct 9, Putrajaya"),
        ("Lorong 5", "Lrg 5"),
        ("PJ", "Seksyen 14, Petaling Jaya"),
        ("seksyen 7", "Sek\u200bsyen 7"),  # with an invisible character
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
        ("Damansara Jaya", "Damansara Damai, Petaling Jaya"),
        ("Setia Alam", "Apartment Contoh, Setia Indah, Shah Alam"),
        ("Subang Jaya", "Subang 2, Shah Alam, dekat Petaling Jaya"),
        ("Kota Damansara", "Ara Damansara, dekat Kota Kemuning"),
        ("Seksyen U8", "Seksyen 13, dekat Hotel U8"),
        ("Taman Setia", "Taman Contoh, Setia Alam"),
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


def test_parts_keep_names_together():
    assert places.parts("Contoh Shah Alam Sek U8/2 Taman Seri Muda") == [
        ["contoh"],
        ["shah", "alam"],
        ["seksyen", "u", "8", "2"],
        ["taman", "seri", "muda"],
    ]
    assert places.parts("Teres 2 tingkat Sek 7 RM500") == [["teres"], ["2"], ["tingkat"], ["seksyen", "7"], ["rm"], ["500"]]


@pytest.mark.parametrize(
    "query, text, locations, expected",
    [
        # Words that no location mentions are about the whole post.
        ("rumah teres seksyen 9", "Rumah teres Sek 9", ["Seksyen 9, Shah Alam"], [True]),
        ("UiTM Shah Alam", "Sek 7 near UiTM Shah Alam", ["Seksyen 7, Shah Alam"], [True]),
        ("Seksyen 7 Shah Alam", "Sek 7 RM400k #shahalam", ["Pangsapuri Sampel, Seksyen 7"], [True]),
        ("teres 2 tingkat sek 7", "Teres 2 tingkat Sek 7", ["Seksyen 7, Shah Alam"], [True]),
        ("seksyen 7", "Teres Sek 7 RM500k", [""], [True]),  # the AI gave no location
        ("seksyen 7", "Teres Sek 9 RM500k", [""], [False]),
        # A numbered place has to be the place of the home itself.
        ("seksyen 7", "Sek 13, 5 min to Sek 7", ["Seksyen 13, Shah Alam"], [False]),
        # A name that belongs to one unit is not about the other units.
        ("menara demo", "1. Menara Demo 2. Residensi Contoh", ["Menara Demo", "Residensi Contoh"], [True, False]),
        ("teres sek 9", "Teres: 1. Sek 9 2. Sek 7", ["Seksyen 9", "Seksyen 7"], [True, False]),
        ("setia alam", "Unit in Klang", ["Klang"], [False]),
        ("!!!", "Unit", ["Seksyen 7"], [False]),
        ("seksyen 7", "Question", [], []),
    ],
)
def test_listings_in_a_place(query, text, locations, expected):
    assert places.in_place(query, text, locations) == expected
