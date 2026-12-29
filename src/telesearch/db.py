"""The SQLite tables. A post holds zero or more listings.

A post with no listings is kept too: it records that the AI already read it
and found nothing, so it is never paid for twice.
"""

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import BigInteger, DateTime, ForeignKey, UniqueConstraint, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker
from sqlalchemy.types import TypeDecorator

from telesearch.config import make_private_file


class UtcDateTime(TypeDecorator):
    """SQLite forgets time zones. Store UTC and give back times that say so."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect):
        return value.astimezone(UTC).replace(tzinfo=None) if value else None

    def process_result_value(self, value: datetime | None, dialect):
        return value.replace(tzinfo=UTC) if value else None


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UtcDateTime}


class SavedPost(Base):
    __tablename__ = "posts"
    __table_args__ = (UniqueConstraint("chat_id", "message_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int]
    content_key: Mapped[str] = mapped_column(unique=True)
    text: Mapped[str]
    posted_at: Mapped[datetime]
    edited_at: Mapped[datetime | None]
    chat_title: Mapped[str]
    link: Mapped[str | None]

    listings: Mapped[list["SavedListing"]] = relationship(back_populates="post", cascade="all, delete-orphan")


class SavedListing(Base):
    __tablename__ = "listings"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id"), index=True)

    # Read from the post. The names match telesearch.listing.Listing.
    kind: Mapped[str]
    available: Mapped[bool]
    property_type: Mapped[str]
    storeys: Mapped[float | None]
    lot: Mapped[str | None]
    location: Mapped[str]
    price: Mapped[int | None]
    bedrooms: Mapped[str | None]
    bathrooms: Mapped[int | None]
    built_up_sqft: Mapped[int | None]
    land_sqft: Mapped[int | None]
    tenure: Mapped[str | None]
    land_title: Mapped[str | None]
    contact_name: Mapped[str | None]
    contact_number: Mapped[str | None]

    # Set by the person using the app.
    starred: Mapped[bool] = mapped_column(default=False)
    marked_available: Mapped[bool | None]  # None: trust the post

    post: Mapped[SavedPost] = relationship(back_populates="listings")

    @property
    def is_available(self) -> bool:
        return self.available if self.marked_available is None else self.marked_available


def open_database(path: Path) -> sessionmaker[Session]:
    make_private_file(path)
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
