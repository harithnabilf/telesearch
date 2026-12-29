"""Saving posts and finding listings again."""

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from telesearch.db import SavedListing, SavedPost
from telesearch.listing import Listing, bedroom_count
from telesearch.locations import Places
from telesearch.posts import Post


def is_saved(session: Session, post: Post) -> bool:
    """True if this text was read before, so the AI can skip it.

    A repost of a saved text takes over the saved entry, which keeps the
    person's stars and marks and points the link at the newest copy.
    """
    same_text = session.scalar(select(SavedPost).where(SavedPost.content_key == post.content_key))
    if same_text is None:
        return False
    if post.posted_at >= same_text.posted_at:
        old_place = _find_place(session, post)
        if old_place is not None and old_place is not same_text:
            session.delete(old_place)
            session.flush()
        _copy_place(post, same_text)
    return True


def save_reading(session: Session, post: Post, listings: list[Listing]) -> None:
    """Save what the AI read from a new or edited post."""
    saved = _find_place(session, post)
    if saved is None:
        saved = SavedPost()
        session.add(saved)
    _copy_place(post, saved)
    saved.content_key = post.content_key
    saved.text = post.text

    old = list(saved.listings)
    new = [SavedListing(**listing.model_dump()) for listing in listings]
    for listing in new:
        match = _same_unit(listing, old, only_one=len(old) == len(new) == 1)
        if match is not None:
            listing.starred = match.starred
            if listing.available == match.available:
                # Otherwise the post itself has news, such as "SOLD": trust it.
                listing.marked_available = match.marked_available
            old.remove(match)
    saved.listings = new
    session.flush()


def _find_place(session: Session, post: Post) -> SavedPost | None:
    return session.scalar(
        select(SavedPost).where(SavedPost.chat_id == post.chat_id, SavedPost.message_id == post.message_id)
    )


def _copy_place(post: Post, saved: SavedPost) -> None:
    for name in ("chat_id", "message_id", "posted_at", "edited_at", "chat_title", "link"):
        setattr(saved, name, getattr(post, name))


def _same_unit(listing: SavedListing, old: list[SavedListing], only_one: bool) -> SavedListing | None:
    """Find the unit in the earlier version of an edited post."""
    if only_one:
        return old[0]
    places = Places()

    def identity(item: SavedListing):
        return item.kind, item.bedrooms, item.lot, places.words(item.location)

    return next((item for item in old if identity(item) == identity(listing)), None)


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
        rows = session.execute(select(SavedListing.id, SavedListing.location))
        wanted = SavedListing.id.in_([id for id, location in rows if places.matches(query, location)])
    else:
        wanted = SavedListing.starred.is_(True)
    listings = session.scalars(select(SavedListing).where(wanted).options(joinedload(SavedListing.post))).all()
    return Found(
        listings=sort_listings(apply_filters(listings, filters), sort, descending),
        total=len(listings),
        property_types=dict(sorted(Counter(item.property_type for item in listings).items())),
    )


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
