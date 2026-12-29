"""One search: find posts on Telegram, read the new ones with AI, save them."""

import asyncio
import itertools
import logging
import time
from contextlib import aclosing

from sqlalchemy.orm import Session, sessionmaker

from telesearch import store
from telesearch.errors import TeleSearchError
from telesearch.gemini import Extractor
from telesearch.locations import Places
from telesearch.posts import Post, may_be_listing, newest_of_each
from telesearch.telegram import TelegramSource

log = logging.getLogger(__name__)

POSTS_PER_REQUEST = 8
PARALLEL_REQUESTS = 3


class SearchJob:
    """Runs in the background. The page polls `snapshot()` to follow along."""

    _ids = itertools.count(1)

    def __init__(
        self,
        query: str,
        source: TelegramSource,
        extractor: Extractor,
        sessions: sessionmaker[Session],
        places: Places,
        max_posts: int,
    ):
        self.id = next(self._ids)
        self.query = query
        self._source = source
        self._extractor = extractor
        self._sessions = sessions
        self._places = places
        self._max_posts = max_posts

        self.state = "running"  # then "done", "failed" or "cancelled"
        self.step = "searching"  # then "reading"
        self.problem: TeleSearchError | None = None
        self.revision = 0  # goes up when saved listings change, so the page knows to reload them
        self.counts = {
            "found": 0,  # posts Telegram returned
            "reposts": 0,  # same sender, same text
            "skipped": 0,  # "want to buy" ads, link lists, other places
            "saved": 0,  # read in an earlier search
            "to_read": 0,
            "read": 0,
            "not_listings": 0,
            "new_listings": 0,
            "unread": 0,  # Gemini gave no usable answer
            "requests": 0,
            "input_tokens": 0,
            "output_tokens": 0,
        }
        self.limit_reached = False
        self._started = time.monotonic()
        self._seconds: float | None = None
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())

    async def cancel(self) -> None:
        if self._task and not self._task.done():
            self._task.cancel()
        await self.wait()

    async def wait(self) -> None:
        if self._task:
            await asyncio.wait([self._task])

    def snapshot(self) -> dict:
        return {
            "id": self.id,
            "query": self.query,
            "state": self.state,
            "step": self.step,
            "problem": self.problem.as_dict() if self.problem else None,
            "revision": self.revision,
            "limit_reached": self.limit_reached,
            "seconds": round(self._seconds or time.monotonic() - self._started, 1),
            **self.counts,
        }

    async def _run(self) -> None:
        try:
            posts = await self._find_posts()
            await self._read_posts(self._pick_unread(posts))
            # A search that Telegram cut short still shows what it found.
            self.state = "failed" if self.problem and not posts else "done"
        except asyncio.CancelledError:
            self.state = "cancelled"
        except TeleSearchError as problem:
            self.state, self.problem = "failed", problem
        except Exception:
            log.exception("The search stopped because of a bug")
            self.state = "failed"
            self.problem = TeleSearchError("Something went wrong inside TeleSearch. The terminal shows the details.")
        finally:
            self._seconds = time.monotonic() - self._started

    async def _find_posts(self) -> list[Post]:
        """Search every spelling of the place. A post found twice counts once."""
        found: dict[tuple[int, int], Post] = {}
        try:
            for term in self._places.search_terms(self.query):
                async with aclosing(self._source.search(term)) as results:
                    async for post in results:
                        found[post.key] = post
                        self.counts["found"] = len(found)
                        if len(found) >= self._max_posts:
                            self.limit_reached = True
                            return list(found.values())
        except TeleSearchError as problem:
            self.problem = problem
        return list(found.values())

    def _pick_unread(self, posts: list[Post]) -> list[Post]:
        unique = newest_of_each(posts)
        self.counts["reposts"] = len(posts) - len(unique)
        candidates = [
            post for post in unique if may_be_listing(post.text) and self._places.matches(self.query, post.text)
        ]
        self.counts["skipped"] = len(unique) - len(candidates)
        with self._sessions.begin() as session:
            unread = [post for post in candidates if not store.is_saved(session, post)]
        self.counts["saved"] = len(candidates) - len(unread)
        self.counts["to_read"] = len(unread)
        self.revision += 1  # links and dates of reposts may have moved
        return unread

    async def _read_posts(self, posts: list[Post]) -> None:
        self.step = "reading"
        slots = asyncio.Semaphore(PARALLEL_REQUESTS)

        async def read(batch: tuple[Post, ...]) -> None:
            async with slots:
                await self._read_batch(batch)

        try:
            async with asyncio.TaskGroup() as group:
                for batch in itertools.batched(posts, POSTS_PER_REQUEST):
                    group.create_task(read(batch))
        except ExceptionGroup as group:
            raise group.exceptions[0] from None

    async def _read_batch(self, posts: tuple[Post, ...]) -> None:
        reading = await self._extractor.read([post.text for post in posts])
        with self._sessions.begin() as session:
            for number, listings in reading.listings.items():
                store.save_reading(session, posts[number], listings)
                self.counts["new_listings"] += len(listings)
                self.counts["not_listings"] += not listings
        self.counts["read"] += len(posts)
        self.counts["unread"] += len(posts) - len(reading.listings)
        self.counts["requests"] += reading.requests
        self.counts["input_tokens"] += reading.input_tokens
        self.counts["output_tokens"] += reading.output_tokens
        self.revision += 1
