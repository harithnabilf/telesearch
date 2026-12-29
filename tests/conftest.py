"""Fakes for Telegram and Gemini. No test uses the network or a real account."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from telesearch.backend import Backend
from telesearch.config import ENVIRONMENT, save_settings
from telesearch.gemini import Reading
from telesearch.listing import Listing
from telesearch.posts import Post
from telesearch.web import create_app

START = datetime(2026, 1, 1, tzinfo=UTC)
ADDRESS = "http://127.0.0.1:8000"
ACCOUNTS = {
    "telegram_api_id": 1234567,
    "telegram_api_hash": "0123456789abcdef0123456789abcdef",
    "telegram_phone": "+60120000001",
    "gemini_api_key": "made-up-key",
}


def make_post(text: str, chat: int = -1, message: int = 1, sender: int = 1, day: int = 0, **extra) -> Post:
    return Post(chat, message, sender, text, START + timedelta(days=day), chat_title="Demo group", **extra)


def make_listing(**fields) -> Listing:
    return Listing(**{"kind": "sale", "location": "Seksyen 7, Shah Alam", "price": 400_000} | fields)


class FakeSource:
    """Returns every post for every search term, like a very generous Telegram."""

    def __init__(self, posts=()):
        self.posts = list(posts)
        self.terms: list[str] = []
        self.error: Exception | None = None  # raised after the posts

    async def is_signed_in(self):
        return True

    async def search(self, text):
        self.terms.append(text)
        for post in self.posts:
            yield post
        if self.error:
            raise self.error

    async def close(self):
        pass


class FakeExtractor:
    """Finds one listing in each post, unless `answers` says otherwise."""

    def __init__(self):
        self.answers: dict[str, list[Listing] | None] = {}  # None: could not be read
        self.texts: list[str] = []
        self.error: Exception | None = None
        self.good_requests = 0  # how many requests are answered before `error`
        self.hold = False
        self.waiting = 0

    async def check(self):
        if self.error:
            raise self.error

    async def read(self, texts):
        self.texts += texts
        while self.hold:
            await asyncio.sleep(0.01)
        if self.error and not self.good_requests:
            raise self.error
        self.good_requests -= 1
        answers = {number: self.answers.get(text, [make_listing()]) for number, text in enumerate(texts)}
        listings = {number: found for number, found in answers.items() if found is not None}
        return Reading(listings, requests=1, input_tokens=100, output_tokens=10)

    def seconds_to_wait(self):
        return self.waiting

    async def close(self):
        pass


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch):
    for variable in ENVIRONMENT.values():
        monkeypatch.delenv(variable, raising=False)


@pytest.fixture
def source():
    return FakeSource()


@pytest.fixture
def extractor():
    return FakeExtractor()


@pytest.fixture
def backend(tmp_path, source, extractor):
    save_settings(tmp_path, ACCOUNTS)
    return Backend(tmp_path, lambda settings, folder: source, lambda settings: extractor)


@pytest.fixture
def web(backend):
    with TestClient(create_app(backend), base_url=ADDRESS, headers={"origin": ADDRESS}) as client:
        yield client


def search(web: TestClient, query: str = "Seksyen 7 Shah Alam") -> dict:
    """Run a search through the API and wait until it ends."""
    assert web.post("/api/search", json={"query": query}).status_code == 200
    return wait_for(web, lambda job: job["state"] != "running")


def wait_for(web: TestClient, condition) -> dict:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = web.get("/api/search").json()
        if condition(job):
            return job
        time.sleep(0.01)
    raise AssertionError(f"The search did not get there in time: {job}")


def find(web: TestClient, query: str = "Seksyen 7 Shah Alam", **filters) -> list[dict]:
    answer = web.get("/api/listings", params={"query": query, **filters})
    assert answer.status_code == 200, answer.text
    return answer.json()["listings"]
