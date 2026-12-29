from dataclasses import replace

from conftest import find, make_listing, make_post, search, wait_for

from telesearch.errors import TeleSearchError

PLACE = "Seksyen 7 Shah Alam"


def test_reads_new_posts_and_shows_them(web, source, extractor):
    source.posts = [make_post(f"WTS unit {n}, {PLACE}", message=n) for n in range(20)]
    job = search(web)
    assert job["state"] == "done"
    assert (job["found"], job["to_read"], job["read"], job["new_listings"]) == (20, 20, 20, 20)
    assert job["requests"] == 3  # 8 + 8 + 4 posts
    assert len(find(web)) == 20
    assert source.terms[:2] == ["seksyen 7 shah alam", "seksyen 7 shahalam"]


def test_second_search_costs_nothing(web, source, extractor):
    question = make_post(f"Ada kondo di {PLACE}?", message=2)
    extractor.answers[question.text] = []
    source.posts = [make_post(f"WTS unit, {PLACE}"), question]
    assert search(web)["not_listings"] == 1
    extractor.texts.clear()
    job = search(web)
    assert extractor.texts == []
    assert (job["saved"], job["to_read"], job["requests"]) == (2, 0, 0)
    assert len(find(web)) == 1


def test_only_an_edited_post_is_read_again(web, source, extractor):
    source.posts = [make_post(f"WTS A {PLACE} RM400k", message=1), make_post(f"WTS B {PLACE}", message=2)]
    search(web)
    extractor.texts.clear()
    edited = f"WTS A {PLACE} RM390k"
    extractor.answers[edited] = [make_listing(price=390_000)]
    source.posts[0] = make_post(edited, message=1)
    search(web)
    assert extractor.texts == [edited]
    assert sorted(item["price"] for item in find(web)) == [390_000, 400_000]


def test_skips_reposts_wanted_ads_and_other_places(web, source, extractor):
    unit = f"WTS unit, {PLACE}"
    source.posts = [
        make_post(unit, chat=-1, day=1),
        make_post(unit, chat=-2, day=2),
        make_post(f"WTB condo {PLACE}", message=3),
        make_post("WTS unit, Seksyen 17 Shah Alam, 7 rooms", message=4),
    ]
    job = search(web)
    assert (job["found"], job["reposts"], job["skipped"], job["read"]) == (4, 1, 2, 1)
    assert extractor.texts == [unit]


def test_unreadable_post_is_counted_and_tried_again_next_time(web, source, extractor):
    source.posts = [make_post(f"WTS unit, {PLACE}")]
    extractor.answers[source.posts[0].text] = None
    assert search(web)["unread"] == 1
    extractor.answers.clear()
    assert search(web)["new_listings"] == 1


def test_telegram_problem_with_no_posts_fails_with_the_reason(web, source):
    source.error = TeleSearchError("Telegram wants a break.", "flood_wait")
    job = search(web)
    assert job["state"] == "failed"
    assert job["problem"] == {"code": "flood_wait", "message": "Telegram wants a break."}


def test_telegram_problem_halfway_keeps_the_posts_found(web, source):
    source.posts = [make_post(f"WTS unit, {PLACE}")]
    source.error = TeleSearchError("Telegram wants a break.", "flood_wait")
    job = search(web)
    assert job["state"] == "done"
    assert job["problem"]["code"] == "flood_wait"
    assert len(find(web)) == 1


def test_gemini_problem_is_shown(web, source, extractor):
    source.posts = [make_post(f"WTS unit {n}, {PLACE}", message=n) for n in range(30)]
    extractor.error = TeleSearchError("The daily limit is used up.", "gemini_quota")
    job = search(web)
    assert (job["state"], job["problem"]["code"]) == ("failed", "gemini_quota")


def test_a_bug_ends_the_search_without_showing_internals(web, source, extractor):
    source.posts = [make_post(f"WTS unit, {PLACE}")]
    extractor.error = RuntimeError("secret detail")
    job = search(web)
    assert job["state"] == "failed"
    assert "secret detail" not in job["problem"]["message"]


def test_cancel(web, source, extractor):
    source.posts = [make_post(f"WTS unit, {PLACE}")]
    extractor.hold = True
    web.post("/api/search", json={"query": PLACE})
    wait_for(web, lambda job: job["step"] == "reading")
    assert web.delete("/api/search").json()["state"] == "cancelled"
    assert find(web) == []


def test_new_search_stops_the_running_one(web, source, extractor, backend):
    source.posts = [make_post(f"WTS unit, {PLACE}")]
    extractor.hold = True
    web.post("/api/search", json={"query": PLACE})
    wait_for(web, lambda job: job["step"] == "reading")
    first = backend.job
    job = search(web, "Setia Alam")  # nothing to read there, so the hold does not matter
    assert first.state == "cancelled"
    assert (job["query"], job["state"]) == ("Setia Alam", "done")


def test_stops_at_the_post_limit(web, source, backend):
    backend.settings = replace(backend.settings, max_posts=3)
    source.posts = [make_post(f"WTS unit {n}, {PLACE}", message=n) for n in range(9)]
    job = search(web)
    assert (job["found"], job["limit_reached"]) == (3, True)


def test_marks_are_saved(web, source):
    source.posts = [make_post(f"WTS unit, {PLACE}")]
    search(web)
    listing = find(web)[0]
    assert web.patch(f"/api/listings/{listing['id']}", json={"starred": True}).json()["starred"]
    assert not web.patch(f"/api/listings/{listing['id']}", json={"available": False}).json()["available"]
    saved = find(web)[0]
    assert (saved["starred"], saved["available"]) == (True, False)
    assert find(web, hide_unavailable=True) == []
    assert web.patch("/api/listings/999", json={"starred": True}).status_code == 400


def test_post_text_arrives_as_plain_data(web, source, extractor):
    attack = f"WTS {PLACE} <img src=x onerror=alert(1)><script>alert(2)</script>"
    extractor.answers[attack] = [make_listing(location=f"{PLACE} <b>bold</b>", contact_name="<i>Ejen</i>")]
    source.posts = [make_post(attack)]
    search(web)
    answer = web.get("/api/listings", params={"query": PLACE})
    assert answer.headers["content-type"] == "application/json"
    assert answer.json()["listings"][0]["text"] == attack
