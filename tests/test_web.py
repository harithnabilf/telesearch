from pathlib import Path

import pytest
from conftest import ADDRESS, find, search
from fastapi.testclient import TestClient

import telesearch
from telesearch.demo import open_demo
from telesearch.web import create_app

STATIC = Path(telesearch.__file__).parent / "static"


@pytest.mark.parametrize("host", ["evil.example", "evil.example:8000", "192.168.1.20:8000", "127.0.0.1.evil.example"])
def test_other_hosts_are_refused(web, host):
    for path in ("/", "/api/listings", "/static/app.js"):
        assert web.get(path, headers={"host": host}).status_code == 403


def test_localhost_works_too(web):
    headers = {"host": "localhost:8000", "origin": "http://localhost:8000"}
    assert web.get("/api/state", headers=headers).json() == {"demo": False}
    assert web.delete("/api/search", headers=headers).status_code == 200


@pytest.mark.parametrize("origin", ["https://evil.example", "null", "http://127.0.0.1:9999", "http://localhost:8000"])
def test_changes_from_other_sites_are_refused(web, backend, origin):
    headers = {"origin": origin}
    answers = [
        web.post("/api/search", json={"query": "Seksyen 7"}, headers=headers),
        web.patch("/api/listings/1", json={"starred": True}, headers=headers),
        web.delete("/api/search", headers=headers),
        web.post("/api/setup/accounts", json={}, headers=headers),
        web.post("/api/setup/code", json={"code": "1"}, headers=headers),
    ]
    assert {answer.status_code for answer in answers} == {403}
    assert backend.job is None


def test_missing_origin_is_refused(backend):
    with TestClient(create_app(backend), base_url=ADDRESS) as client:
        assert client.post("/api/search", json={"query": "Seksyen 7"}).status_code == 403


def test_pages_forbid_inline_scripts(web):
    policy = web.get("/").headers["content-security-policy"]
    assert "default-src 'self'" in policy and "unsafe-inline" not in policy
    assert "frame-ancestors 'none'" in policy


def test_scripts_never_build_html_from_text():
    for script in STATIC.glob("*.js"):
        code = script.read_text(encoding="utf-8")
        for unsafe in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
            assert unsafe not in code, f"{unsafe} in {script.name}"


def test_bad_input(web):
    assert web.post("/api/search", json={"query": "   "}).status_code == 422
    assert web.post("/api/search", json={"query": "!!!"}).json()["code"] == "input"
    assert web.get("/api/listings", params={"sort": "password"}).status_code == 422


def test_demo_needs_no_accounts(tmp_path):
    with TestClient(create_app(open_demo(tmp_path)), base_url=ADDRESS, headers={"origin": ADDRESS}) as client:
        assert client.get("/").status_code == 200
        assert client.get("/setup", follow_redirects=False).status_code == 307
        assert client.post("/api/setup/accounts", json={}).status_code == 404
        before = len(find(client))
        job = search(client)
        assert job["state"] == "done" and job["not_listings"] == 1 and job["reposts"] == 1
        assert len(find(client)) == before + job["new_listings"]
        assert job["elsewhere"] == 1  # one post also has a home in Seksyen 9
        assert all("Seksyen 7" in item["location"] for item in find(client))


@pytest.mark.parametrize(
    "query, shown",
    [("rumah teres Seksyen 9", 1), ("terrace Seksyen 7", 2), ("universiti Shah Alam", 1), ("Shah Alam Seksyen 13", 3)],
)
def test_demo_shows_what_it_finds(tmp_path, query, shown):
    with TestClient(create_app(open_demo(tmp_path)), base_url=ADDRESS, headers={"origin": ADDRESS}) as client:
        search(client, query)
        assert len(find(client, query)) == shown
