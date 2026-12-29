"""Demo mode: made-up posts and a pretend Telegram and AI. Needs no accounts."""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from telesearch import store
from telesearch.backend import Backend
from telesearch.gemini import Reading
from telesearch.listing import Listing
from telesearch.locations import Places
from telesearch.posts import Post

# Posts this old are already saved when the demo starts, so that a search
# shows some listings at once and finds the newer ones on "Telegram".
SAVED_AFTER_DAYS = 3


class DemoSource:
    def __init__(self, posts: list[Post]):
        self._posts = posts

    async def is_signed_in(self) -> bool:
        return True

    async def search(self, text: str) -> AsyncIterator[Post]:
        exact = Places(aliases="")
        await asyncio.sleep(0.3)
        for post in self._posts:
            if exact.matches(text, post.text):
                await asyncio.sleep(0.03)
                yield post

    async def close(self) -> None:
        pass


class DemoExtractor:
    def __init__(self, answers: dict[str, list[Listing]]):
        self._answers = answers

    async def read(self, texts: list[str]) -> Reading:
        await asyncio.sleep(1.5)
        listings = {number: self._answers[text] for number, text in enumerate(texts)}
        return Reading(listings, requests=1, input_tokens=1100 + 160 * len(texts), output_tokens=130 * len(texts))

    def seconds_to_wait(self) -> int:
        return 0

    async def close(self) -> None:
        pass


def load_demo_posts() -> tuple[list[Post], dict[str, list[Listing]]]:
    data = json.loads((Path(__file__).parent / "demo_posts.json").read_text(encoding="utf-8"))
    now = datetime.now(UTC)
    posts, answers = [], {}
    for number, item in enumerate(data["posts"], start=1):
        posts.append(
            Post(
                chat_id=-item["chat"],
                message_id=number,
                sender_id=item["agent"],
                text=item["text"],
                posted_at=now - timedelta(days=item["days_ago"], minutes=7 * number),
                chat_title=data["chats"][str(item["chat"])],
                link=f"https://t.me/c/{item['chat']}/{number}",
            )
        )
        answers[item["text"]] = [Listing.model_validate(listing) for listing in item["listings"]]
    return posts, answers


def open_demo(folder: Path) -> Backend:
    posts, answers = load_demo_posts()
    backend = Backend(
        folder,
        open_source=lambda settings, folder: DemoSource(posts),
        open_extractor=lambda settings: DemoExtractor(answers),
        demo=True,
    )
    oldest_first = sorted(posts, key=lambda post: post.posted_at)
    with backend.sessions.begin() as session:
        for post in oldest_first:
            if post.posted_at < datetime.now(UTC) - timedelta(days=SAVED_AFTER_DAYS):
                if not store.find_saved(session, post):
                    store.save_reading(session, backend.places, post, answers[post.text])
    return backend
