"""One search: find posts on Telegram, read the new ones with AI, save them."""

import asyncio
import itertools
import logging
import time
from collections.abc import Sequence
from contextlib import aclosing

from sqlalchemy.orm import Session, sessionmaker

from telesearch import store
from telesearch.db import SavedPost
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
            "new_listings": 0,  # in the searched place
            "elsewhere": 0,  # listings in these posts that are in other places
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
            "waiting": self._extractor.seconds_to_wait() if self.state == "running" else 0,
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
        texts_now = {post.key: post.content_key for post in posts}
        unread = []
        with self._sessions.begin() as session:
            for post in candidates:
                if saved := store.find_saved(session, post, texts_now):
                    self.counts["elsewhere"] += len(saved.listings) - self._count_here(saved)
                else:
                    unread.append(post)
        self.counts["saved"] = len(candidates) - len(unread)
        self.counts["to_read"] = len(unread)
        self.revision += 1  # links and dates of reposts may have moved
        return unread

    def _count_here(self, saved: SavedPost) -> int:
        """How many listings of a saved post are in the searched place."""
        return sum(self._places.in_place(self.query, saved.text, [item.location for item in saved.listings]))

    async def _read_posts(self, posts: list[Post]) -> None:
        self.step = "reading"
        batches = itertools.batched(posts, POSTS_PER_REQUEST)
        problems: list[TeleSearchError] = []

        async def read_batches() -> None:
            # The workers share `batches`, so each batch is read by one of them.
            for batch in batches:
                if problems:
                    return
                try:
                    await self._read_batch(batch)
                except TeleSearchError as problem:
                    # The other workers finish what they have already sent.
                    problems.append(problem)

        async with asyncio.TaskGroup() as group:
            for _ in range(PARALLEL_REQUESTS):
                group.create_task(read_batches())
        if problems:
            raise problems[0]

    async def _read_batch(self, posts: Sequence[Post]) -> None:
        missing = await self._ask(posts)
        # Ask once more for the posts that are missing, in halves in case the
        # answer was cut off because it was too long.
        middle = (len(missing) + 1) // 2
        for half in (missing[:middle], missing[middle:]):
            if half:
                self.counts["unread"] += len(await self._ask(half))

    async def _ask(self, posts: Sequence[Post]) -> list[Post]:
        """Send one request, save the answer at once, and return the posts it left out."""
        reading = await self._extractor.read([post.text for post in posts])
        here = total = 0
        with self._sessions.begin() as session:
            for number, listings in reading.listings.items():
                saved = store.save_reading(session, self._places, posts[number], listings)
                here += self._count_here(saved)
                total += len(listings)
        self.counts["read"] += len(reading.listings)
        self.counts["not_listings"] += sum(not listings for listings in reading.listings.values())
        self.counts["new_listings"] += here
        self.counts["elsewhere"] += total - here
        self.counts["requests"] += reading.requests
        self.counts["input_tokens"] += reading.input_tokens
        self.counts["output_tokens"] += reading.output_tokens
        self.revision += 1
        return [post for number, post in enumerate(posts) if number not in reading.listings]
