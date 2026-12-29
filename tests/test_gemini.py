import asyncio
import json
from types import SimpleNamespace

import pytest
from google.genai import errors

from telesearch import gemini
from telesearch.errors import TeleSearchError
from telesearch.gemini import GeminiExtractor, RateLimiter, parse_answer

SALE = {"kind": "sale", "location": "Seksyen 7", "price": 1}


def quota_error(quota_id, delay="7s"):
    details = [{"violations": [{"quotaId": quota_id}]}, {"retryDelay": delay}]
    return errors.ClientError(429, {"error": {"status": "RESOURCE_EXHAUSTED", "details": details}})


class FakeModels:
    """Gives the prepared answers one by one: text to return or an error to raise."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.prompts = []

    async def generate_content(self, model, contents, config):
        self.prompts.append(contents)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        usage = SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=None)
        return SimpleNamespace(text=answer, usage_metadata=usage)


@pytest.fixture
def naps(monkeypatch):
    """Records the waits instead of waiting."""
    naps = []

    async def nap(seconds):
        naps.append(seconds)

    monkeypatch.setattr(gemini.asyncio, "sleep", nap)
    return naps


def read(texts, *answers):
    models = FakeModels(*answers)
    extractor = GeminiExtractor("", "model", 100, client=SimpleNamespace(aio=SimpleNamespace(models=models)))
    return asyncio.run(extractor.read(texts)), models


def entries(**posts):
    return json.dumps([{"post": int(name[1:]), "listings": listings} for name, listings in posts.items()])


def test_reads_a_batch_and_counts_tokens():
    reading, models = read(["a", "b"], entries(p0=[SALE], p1=[]))
    assert len(reading.listings[0]) == 1 and reading.listings[1] == []
    assert (reading.requests, reading.input_tokens, reading.output_tokens) == (1, 10, 5)


def test_asks_again_only_for_missing_and_invalid_posts():
    bad = [{"kind": "swap"}]
    reading, models = read(["a", "b", "c"], entries(p0=[SALE], p1=bad), entries(p1=[SALE]), entries(p2=[]))
    assert set(reading.listings) == {0, 1, 2}
    assert models.prompts[1:] == ["=== post 1 ===\nb", "=== post 2 ===\nc"]


def test_gives_up_on_a_post_after_the_second_try():
    reading, models = read(["a"], "not json", None)
    assert reading.listings == {} and reading.requests == 2


def test_ignores_numbers_that_were_not_asked_for():
    reading, _ = read(["a"], entries(p0=[], p7=[SALE]))
    assert set(reading.listings) == {0}


def test_waits_as_long_as_google_asks(naps):
    reading, _ = read(["a"], quota_error("RequestsPerMinute"), entries(p0=[]))
    assert naps == [7.0] and reading.requests == 2


def test_daily_limit_stops_at_once(naps):
    with pytest.raises(TeleSearchError) as problem:
        read(["a"], quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier"))
    assert problem.value.code == "gemini_quota" and naps == []


def test_wrong_key_stops_at_once(naps):
    details = {"error": {"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}
    with pytest.raises(TeleSearchError) as problem:
        read(["a"], errors.ClientError(400, details))
    assert problem.value.code == "gemini_key" and naps == []


def test_server_trouble_is_retried_then_reported(naps):
    trouble = [errors.ServerError(503, {"error": {"status": "UNAVAILABLE"}}), ConnectionError()] * 2
    with pytest.raises(TeleSearchError) as problem:
        read(["a"], *trouble)
    assert problem.value.code == "gemini_down" and naps == [2, 4, 8]


def test_parse_answer_survives_nonsense():
    for text in (None, "", "[", "{}", "3", '["a", null]'):
        assert parse_answer(text) == {}


def test_rate_limiter_waits_when_the_minute_is_full(naps):
    async def three_calls():
        limiter = RateLimiter(2)
        for _ in range(3):
            await limiter.wait()

    asyncio.run(three_calls())
    assert len(naps) == 1 and 59 < naps[0] <= 60
