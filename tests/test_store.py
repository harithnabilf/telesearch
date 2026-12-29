import pytest
from conftest import make_listing, make_post

from telesearch import store
from telesearch.db import SavedListing, SavedPost, open_database
from telesearch.locations import Places
from telesearch.store import Filters, find_listings

places = Places()


@pytest.fixture
def session(tmp_path):
    sessions = open_database(tmp_path / "test.db")
    with sessions() as session:
        yield session
    sessions.kw["bind"].dispose()


def save(session, text, *listings, **place):
    store.save_reading(session, places, make_post(text, **place), list(listings))


def prices(session, query="Seksyen 7", sort="price", descending=False, **filters):
    found = find_listings(session, places, query, Filters(**filters), sort, descending)
    return [item.price for item in found.listings]


def test_same_message_id_in_two_chats(session):
    save(session, "Unit A", make_listing(price=1), chat=-1, message=5)
    save(session, "Unit B", make_listing(price=2), chat=-2, message=5)
    assert prices(session) == [1, 2]


def test_times_come_back_in_utc(session):
    save(session, "Unit A", make_listing())
    session.commit()
    session.expire_all()
    assert session.query(SavedPost).one().posted_at == make_post("Unit A").posted_at


def test_post_without_listings_is_remembered(session):
    post = make_post("Any condo here?")
    assert store.find_saved(session, post) is None
    store.save_reading(session, places, post, [])
    assert store.find_saved(session, post).listings == []


def test_edited_text_needs_reading_but_a_new_edit_date_does_not(session):
    save(session, "RM400k", make_listing())
    touched = make_post("RM400k", edited_at=make_post("", day=2).posted_at)
    assert store.find_saved(session, touched)
    assert not store.find_saved(session, make_post("RM390k", edited_at=touched.edited_at))


def test_edit_replaces_the_listing_and_keeps_the_star(session):
    save(session, "RM400k", make_listing(price=400_000))
    session.query(SavedListing).one().starred = True
    save(session, "RM390k", make_listing(price=390_000))
    listing = session.query(SavedListing).one()
    assert (listing.price, listing.starred) == (390_000, True)


def test_edit_of_a_long_list_keeps_the_star_on_the_right_unit(session):
    unit_a = make_listing(location="Residensi Contoh, Seksyen 7", price=1)
    unit_b = make_listing(location="Menara Demo, Seksyen 7", price=2)
    save(session, "1. A 2. B", unit_a, unit_b)
    session.query(SavedListing).filter_by(price=2).one().starred = True
    save(session, "1. B", unit_b)
    assert [item.starred for item in session.query(SavedListing)] == [True]
    save(session, "1. A", unit_a.model_copy(update={"bedrooms": "3"}), unit_a)
    assert [item.starred for item in session.query(SavedListing)] == [False, False]


def test_marks_survive_when_the_ai_words_a_place_differently(session):
    units = [
        make_listing(location="Menara Demo, Seksyen 7, Shah Alam", lot="Level 5", price=1),
        make_listing(location="Menara Demo, Seksyen 7, Shah Alam", lot="Level 9", price=2),
    ]
    save(session, "1. RM1 2. RM2", *units)
    second = session.query(SavedListing).filter_by(price=2).one()
    second.starred, second.marked_available = True, False
    units[0] = units[0].model_copy(update={"location": "Menara Demo, Block A, Seksyen 7, Shah Alam", "price": 10})
    units[1] = units[1].model_copy(update={"location": "Menara Demo, Block A, Seksyen 7, Shah Alam", "price": 20})
    save(session, "1. RM10 2. RM20", *units)
    marks = {item.price: (item.starred, item.is_available) for item in session.query(SavedListing)}
    assert marks == {10: (False, True), 20: (True, False)}


def test_sold_in_an_edit_beats_an_older_mark(session):
    save(session, "RM400k", make_listing())
    session.query(SavedListing).one().marked_available = True
    save(session, "SOLD RM400k", make_listing(available=False))
    assert session.query(SavedListing).one().is_available is False


def test_repost_moves_the_saved_entry_and_keeps_marks(session):
    save(session, "Unit A", make_listing(), chat=-1, message=5)
    session.query(SavedListing).one().starred = True
    assert store.find_saved(session, make_post("unit  a", chat=-2, message=9, day=3, link="https://t.me/demo/9"))
    saved = session.query(SavedPost).one()
    assert (saved.chat_id, saved.message_id, saved.link) == (-2, 9, "https://t.me/demo/9")
    assert saved.listings[0].starred
    # An older copy must not move it back.
    assert store.find_saved(session, make_post("Unit A", chat=-1, message=5))
    assert saved.chat_id == -2


def test_post_edited_into_a_copy_of_another_saved_post(session):
    save(session, "Unit A", make_listing(price=1), message=1)
    save(session, "Unit B", make_listing(price=2), message=2, day=1)
    assert store.find_saved(session, make_post("Unit A", message=2, day=1))
    session.commit()
    assert prices(session) == [1]


def test_missing_price_sorts_last_both_ways(session):
    for number, price in enumerate([500, None, 300, None, 400]):
        save(session, f"Unit {number}", make_listing(price=price), message=number)
    assert prices(session) == [300, 400, 500, None, None]
    assert prices(session, descending=True) == [500, 400, 300, None, None]


@pytest.mark.parametrize("sort", store.SORT_VALUES)
def test_every_column_sorts_with_missing_values(session, sort):
    save(session, "Full", make_listing(bedrooms="3+1", bathrooms=2, built_up_sqft=900), message=1)
    save(session, "Empty", make_listing(price=None), message=2)
    assert len(prices(session, sort=sort)) == len(prices(session, sort=sort, descending=True)) == 2


def test_filters(session):
    rows = [
        make_listing(price=400_000, bedrooms="3+1", property_type="Condominium"),
        make_listing(price=900_000, bedrooms="4", property_type="Terrace house"),
        make_listing(price=1_500, kind="rent", bedrooms="Studio", property_type="SOHO"),
        make_listing(price=None, bedrooms=None, property_type="Condominium"),
        make_listing(price=350_000, available=False, bedrooms="2", property_type="Condominium"),
    ]
    save(session, "List", *rows)
    assert prices(session, kind="rent") == [1_500]
    assert prices(session, max_price=400_000) == [1_500, 350_000, 400_000]
    assert prices(session, min_bedrooms=3) == [400_000, 900_000]
    assert prices(session, property_type="Condominium") == [350_000, 400_000, None]
    assert prices(session, hide_unavailable=True) == [1_500, 400_000, 900_000, None]
    found = find_listings(session, places, "Seksyen 7", Filters(kind="rent"))
    assert found.total == 5
    assert found.property_types == {"Condominium": 3, "SOHO": 1, "Terrace house": 1}


def test_no_query_shows_starred_listings_from_anywhere(session):
    save(session, "A", make_listing(price=1, location="Setia Alam"), message=1)
    save(session, "B", make_listing(price=2), message=2)
    session.query(SavedListing).filter_by(price=1).one().starred = True
    assert prices(session, query="") == [1]


def test_edited_repost_leaves_the_saved_entry_to_the_older_copy(session):
    save(session, "Unit A", make_listing(price=1), chat=-1, message=5, day=3)
    session.query(SavedListing).one().starred = True
    older, edited = make_post("Unit A", chat=-2, message=9), make_post("Unit B", chat=-1, message=5, day=3)
    texts_now = {post.key: post.content_key for post in (older, edited)}
    assert store.find_saved(session, edited, texts_now) is None
    assert store.find_saved(session, older, texts_now).chat_id == -2
    save(session, "Unit B", make_listing(price=2), chat=-1, message=5, day=3)
    assert {item.price: item.starred for item in session.query(SavedListing)} == {1: True, 2: False}


def test_more_listings_than_fit_in_one_query(session, monkeypatch):
    monkeypatch.setattr(store, "MAX_IDS", 2)
    save(session, "List", *(make_listing(price=price) for price in range(1, 6)))
    assert prices(session) == [1, 2, 3, 4, 5]
