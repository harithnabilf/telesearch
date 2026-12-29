"""Telegram posts, and the cheap checks that run before any AI is used."""

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from telesearch.locations import simplify

MAX_LINKS = 10

WANTED = re.compile(r"\b(wtb|wtr|want(ed)? to (buy|rent))\b")
OFFERED = re.compile(r"\b(wts|wtl|for sale|for rent|to let|(untuk )?(dijual|disewa)|untuk (jualan|sewa))\b")
CONTACT_LINK = re.compile(r"\b(t\.me|wa\.me|wasap\.my|wa\.link)/")
INVISIBLE = re.compile(r"[\u200b-\u200f\u2060\ufe0e\ufe0f\ufeff]")


@dataclass(frozen=True)
class Post:
    chat_id: int
    message_id: int  # only unique inside one chat
    sender_id: int
    text: str
    posted_at: datetime
    edited_at: datetime | None = None
    chat_title: str = ""
    link: str | None = None

    @property
    def key(self) -> tuple[int, int]:
        return self.chat_id, self.message_id

    @property
    def content_key(self) -> str:
        """The same for reposts: one sender, same words, any chat, any spacing.

        Symbols are kept on purpose, because a cross can mean "sold".
        """
        text = " ".join(INVISIBLE.sub("", simplify(self.text)).split())
        return hashlib.sha256(f"{self.sender_id}|{text}".encode()).hexdigest()


def newest_of_each(posts: Iterable[Post]) -> list[Post]:
    """Drop reposts, keep the newest copy, and return the newest posts first."""
    newest: dict[str, Post] = {}
    for post in posts:
        kept = newest.get(post.content_key)
        if kept is None or post.posted_at > kept.posted_at:
            newest[post.content_key] = post
    return sorted(newest.values(), key=lambda post: post.posted_at, reverse=True)


def may_be_listing(text: str) -> bool:
    """False for "want to buy" ads and for posts that are only lists of links."""
    plain = simplify(text)
    if WANTED.search(plain) and not OFFERED.search(plain):
        return False
    return len(CONTACT_LINK.findall(plain)) <= MAX_LINKS
