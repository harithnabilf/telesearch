"""Saving posts and finding listings again."""

import itertools
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from telesearch.db import SavedListing, SavedPost
from telesearch.listing import Listing, bedroom_count
from telesearch.locations import Places
from telesearch.posts import Post


# How many ids to put in one query. SQLite allows about 32,000.
MAX_IDS = 10_000


def find_saved(session: Session, post: Post, texts_now: dict[tuple[int, int], str] | None = None) -> SavedPost | None:
    """The saved entry for this text, if the AI has read it before.

    The entry moves to this copy of the text if this copy is newer, or if the
    copy it belonged to was edited and says something else now. That keeps the
    person's stars and marks, and the link leads to a post with this text.
    `texts_now` has the content key of every post Telegram just returned.
    """
    saved = session.scalar(select(SavedPost).where(SavedPost.content_key == post.content_key))
    if saved is None:
        return None
    key_now = (texts_now or {}).get((saved.chat_id, saved.message_id), saved.content_key)
    if post.posted_at >= saved.posted_at or key_now != saved.content_key:
        old_place = _find_place(session, post)
        if old_place is not None and old_place is not saved:
            session.delete(old_place)
            session.flush()
        _copy_place(post, saved)
    return saved


def save_reading(session: Session, places: Places, post: Post, listings: list[Listing]) -> SavedPost:
    """Save what the AI read from a new or edited post."""
    saved = _find_place(session, post)
    if saved is None:
        saved = SavedPost()
        session.add(saved)
    _copy_place(post, saved)
    saved.content_key = post.content_key
    saved.text = post.text

    new = [SavedListing(**listing.model_dump()) for listing in listings]
    for before, now in _same_units(places, list(saved.listings), new):
        now.starred = before.starred
        if now.available == before.available:
            # Otherwise the post itself has news, such as "SOLD": trust it.
            now.marked_available = before.marked_available
    saved.listings = new
    session.flush()
    return saved


def _find_place(session: Session, post: Post) -> SavedPost | None:
    return session.scalar(
        select(SavedPost).where(SavedPost.chat_id == post.chat_id, SavedPost.message_id == post.message_id)
    )


def _copy_place(post: Post, saved: SavedPost) -> None:
    for name in ("chat_id", "message_id", "posted_at", "edited_at", "chat_title", "link"):
        setattr(saved, name, getattr(post, name))


def _same_units(
    places: Places, old: list[SavedListing], new: list[SavedListing]
) -> list[tuple[SavedListing, SavedListing]]:
    """Pair the units of an edited post with those of its earlier version."""
    if len(old) == len(new) == 1:
        return [(old[0], new[0])]

    def same(a: SavedListing, b: SavedListing) -> bool:
        return (a.kind, a.bedrooms, a.lot) == (b.kind, b.bedrooms, b.lot) and (
            places.words(a.location) == places.words(b.location)
        )

    def nearly_same(a: SavedListing, b: SavedListing) -> bool:
        """The AI can add "Block A" or leave out the town when it reads a post again."""
        words_a, words_b = set(places.words(a.location)), set(places.words(b.location))
        return (
            (a.kind, a.property_type) == (b.kind, b.property_type)
            and (a.bedrooms == b.bedrooms or None in (a.bedrooms, b.bedrooms))
            and (a.lot == b.lot or None in (a.lot, b.lot))
            and bool(words_a and words_b)
            and (words_a <= words_b or words_b <= words_a)
        )

    pairs, left = [], list(new)
    # Exact matches first, so that no unit takes the star of its neighbour.
    for test in (same, nearly_same):
        for unit in list(left):
            match = next((item for item in old if test(item, unit)), None)
            if match:
                pairs.append((match, unit))
                old.remove(match)
                left.remove(unit)
    return pairs


@dataclass(frozen=True)
class Filters:
    kind: str = ""  # "sale", "rent" or "" for both
    max_price: int | None = None
    min_bedrooms: int | None = None
    property_type: str = ""
    hide_unavailable: bool = False
    starred: bool = False


@dataclass(frozen=True)
class Found:
    listings: list[SavedListing]
    total: int  # before the filters
    property_types: dict[str, int]


SORT_VALUES: dict[str, Callable[[SavedListing], object]] = {
    "price": lambda item: item.price,
    "type": lambda item: item.property_type,
    "location": lambda item: item.location.lower() or None,
    "bedrooms": lambda item: bedroom_count(item.bedrooms),
    "bathrooms": lambda item: item.bathrooms,
    "size": lambda item: item.built_up_sqft or item.land_sqft,
    "posted": lambda item: item.post.posted_at,
}


def find_listings(
    session: Session, places: Places, query: str, filters: Filters, sort: str = "price", descending: bool = False
) -> Found:
    """Saved listings for a place, or every starred listing if there is no query."""
    if query:
        ids = _ids_in_place(session, places, query)
        wanted = [SavedListing.id.in_(some) for some in itertools.batched(ids, MAX_IDS)]
    else:
        wanted = [SavedListing.starred.is_(True)]
    all_listings = select(SavedListing).options(joinedload(SavedListing.post))
    listings = [item for condition in wanted for item in session.scalars(all_listings.where(condition))]
    return Found(
        listings=sort_listings(apply_filters(listings, filters), sort, descending),
        total=len(listings),
        property_types=dict(sorted(Counter(item.property_type for item in listings).items())),
    )


def _ids_in_place(session: Session, places: Places, query: str) -> list[int]:
    rows = session.execute(
        select(SavedListing.id, SavedListing.location, SavedPost.id.label("post_id"), SavedPost.text)
        .join(SavedListing.post)
        .order_by(SavedPost.id)
    )
    ids = []
    for _, group in itertools.groupby(rows, key=lambda row: row.post_id):
        units = list(group)
        found = places.in_place(query, units[0].text, [unit.location for unit in units])
        ids += [unit.id for unit, is_here in zip(units, found) if is_here]
    return ids


def apply_filters(listings: Iterable[SavedListing], filters: Filters) -> list[SavedListing]:
    """A listing that does not state its price or bedrooms fails those two filters."""

    def keep(item: SavedListing) -> bool:
        bedrooms = bedroom_count(item.bedrooms)
        return (
            (not filters.kind or item.kind == filters.kind)
            and (not filters.property_type or item.property_type == filters.property_type)
            and (filters.max_price is None or (item.price is not None and item.price <= filters.max_price))
            and (filters.min_bedrooms is None or (bedrooms is not None and bedrooms >= filters.min_bedrooms))
            and (not filters.hide_unavailable or item.is_available)
            and (not filters.starred or item.starred)
        )

    return [item for item in listings if keep(item)]


def sort_listings(listings: Iterable[SavedListing], sort: str, descending: bool) -> list[SavedListing]:
    """Sort by one column. Listings without a value always come last."""
    value = SORT_VALUES[sort]
    newest_first = sorted(listings, key=lambda item: item.post.posted_at, reverse=True)
    known = [item for item in newest_first if value(item) is not None]
    unknown = [item for item in newest_first if value(item) is None]
    return sorted(known, key=value, reverse=descending) + unknown
