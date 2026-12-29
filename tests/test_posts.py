import pytest
from conftest import make_post

from telesearch.posts import MAX_LINKS, may_be_listing, newest_of_each


def test_same_message_id_in_two_chats_is_two_posts():
    first, second = make_post("Unit A", chat=-1, message=5), make_post("Unit B", chat=-2, message=5)
    assert first.key != second.key
    assert len(newest_of_each([first, second])) == 2


def test_agent_with_five_units_keeps_five_posts():
    posts = [make_post(f"WTS unit {number}", message=number) for number in range(5)]
    assert len(newest_of_each(posts)) == 5


def test_repost_keeps_only_the_newest_copy():
    old = make_post("WTS  Residensi Contoh\nRM400k", chat=-1, day=1)
    new = make_post("wts residensi contoh RM400k", chat=-2, day=3)
    other_agent = make_post("WTS Residensi Contoh RM400k", sender=2, day=2)
    assert newest_of_each([old, new, other_agent]) == [new, other_agent]


def test_a_cross_makes_the_text_different():
    assert make_post("Unit A").content_key != make_post("❌ Unit A").content_key


@pytest.mark.parametrize(
    "text, expected",
    [
        ("WTB condo Seksyen 7", False),
        ("wtr: bilik dekat Seksyen 7", False),
        ("Client want to rent a house", False),
        ("Newtbridge Residence, RM400k", True),  # "wtb" inside a word
        ("WTS unit A. I also help with WTB.", True),
        ("🏠 WTB condo Seksyen 7, budget RM400k", False),
        ("JUAL rumah teres Seksyen 7 RM455k. Want to buy? WhatsApp Aina", True),
        ("SEWA bilik Seksyen 7. Want to rent? PM saya", True),
        ("Condo Seksyen 7 RM400k. Agents with WTB clients, call me", True),
        ("Owner want to rent out fully furnished unit, 3 rooms", True),
        ("Want to buy your first home? Residensi Contoh RM455,000", True),
        ("Residensi Contoh RM400k", True),
        ("wa.me/60120000001 " * MAX_LINKS, True),
        ("t.me/demo/1 " * (MAX_LINKS + 1), False),
    ],
)
def test_may_be_listing(text, expected):
    assert may_be_listing(text) is expected
