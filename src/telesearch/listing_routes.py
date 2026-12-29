"""API for searching, and for reading and marking saved listings."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, StringConstraints
from sqlalchemy.orm import joinedload

from telesearch.backend import Backend
from telesearch.db import SavedListing
from telesearch.errors import TeleSearchError
from telesearch.listing import whatsapp_link
from telesearch.locations import split_words
from telesearch.store import Filters, find_listings

router = APIRouter()

SortColumn = Literal["price", "type", "location", "bedrooms", "bathrooms", "size", "posted"]


class SearchRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Marks(BaseModel):
    starred: bool | None = None
    available: bool | None = None


def backend_of(request: Request) -> Backend:
    return request.app.state.backend


@router.get("/state")
def state(request: Request):
    return {"demo": backend_of(request).demo}


@router.get("/listings")
def listings(
    request: Request,
    query: Annotated[str, Query(max_length=100)] = "",
    kind: Literal["", "sale", "rent"] = "",
    max_price: Annotated[int | None, Query(ge=0)] = None,
    min_bedrooms: Annotated[int | None, Query(ge=0)] = None,
    property_type: str = "",
    hide_unavailable: bool = False,
    starred: bool = False,
    sort: SortColumn = "price",
    descending: bool = False,
):
    backend = backend_of(request)
    filters = Filters(kind, max_price, min_bedrooms, property_type, hide_unavailable, starred)
    with backend.sessions() as session:
        found = find_listings(session, backend.places, query.strip(), filters, sort, descending)
        return {
            "listings": [as_json(item) for item in found.listings],
            "total": found.total,
            "property_types": found.property_types,
        }


@router.patch("/listings/{listing_id}")
def mark(request: Request, listing_id: int, marks: Marks):
    with backend_of(request).sessions.begin() as session:
        listing = session.get(SavedListing, listing_id, options=[joinedload(SavedListing.post)])
        if listing is None:
            raise TeleSearchError("That listing is no longer saved. Reload the page.", "gone")
        if marks.starred is not None:
            listing.starred = marks.starred
        if marks.available is not None:
            listing.marked_available = marks.available
        return as_json(listing)


@router.post("/search")
async def start_search(request: Request, search: SearchRequest):
    if not split_words(search.query):
        raise TeleSearchError("Type a place name, such as Seksyen 7 Shah Alam.", "input")
    job = await backend_of(request).start_search(search.query)
    return job.snapshot()


@router.get("/search")
async def follow_search(request: Request):
    job = backend_of(request).job
    return job.snapshot() if job else None


@router.delete("/search")
async def cancel_search(request: Request):
    job = backend_of(request).job
    if job:
        await job.cancel()
    return job.snapshot() if job else None


def as_json(listing: SavedListing) -> dict:
    post = listing.post
    return {
        "id": listing.id,
        "kind": listing.kind,
        "available": listing.is_available,
        "starred": listing.starred,
        "property_type": listing.property_type,
        "storeys": listing.storeys,
        "lot": listing.lot,
        "location": listing.location,
        "price": listing.price,
        "bedrooms": listing.bedrooms,
        "bathrooms": listing.bathrooms,
        "built_up_sqft": listing.built_up_sqft,
        "land_sqft": listing.land_sqft,
        "tenure": listing.tenure,
        "land_title": listing.land_title,
        "contact_name": listing.contact_name,
        "contact_number": listing.contact_number,
        "whatsapp": whatsapp_link(listing.contact_number),
        "text": post.text,
        "posted_at": post.posted_at.isoformat(),
        "edited_at": post.edited_at.isoformat() if post.edited_at else None,
        "chat_title": post.chat_title,
        "link": post.link,
    }
