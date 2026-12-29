"""The setup flow, with a pretend Telethon client that raises real Telethon errors."""

import json
import sqlite3

import pytest
from conftest import ACCOUNTS, ADDRESS, search
from fastapi.testclient import TestClient
from telethon import TelegramClient, errors, types

from telesearch.backend import Backend
from telesearch.config import save_settings
from telesearch.errors import TeleSearchError
from telesearch.telegram import TelethonSource
from telesearch.web import create_app

FORM = {name: str(value) for name, value in ACCOUNTS.items()}


class FakeClient:
    """Accepts the code 12345 and, if `password` is set, that password."""

    password = None
    send_error = None

    def __init__(self, *arguments, **options):
        self.connected = self.signed_in = False
        self.expired = False

    def is_connected(self):
        return self.connected

    async def connect(self):
        self.connected = True

    async def disconnect(self):
        self.connected = False

    async def __call__(self, request):
        """Any request that only works after the sign-in."""
        if not self.signed_in:
            raise errors.AuthKeyUnregisteredError(request)

    async def send_code_request(self, phone):
        if self.send_error:
            raise self.send_error
        self.expired = False

    async def sign_in(self, phone=None, code=None, *, password=None):
        if password is not None:
            if password != self.password:
                raise errors.PasswordHashInvalidError(None)
        elif self.expired:
            raise errors.PhoneCodeExpiredError(None)
        elif code != "12345":
            raise errors.PhoneCodeInvalidError(None)
        elif self.password:
            raise errors.SessionPasswordNeededError(None)
        self.signed_in = True


@pytest.fixture
def client_class():
    return type("Client", (FakeClient,), {})


@pytest.fixture
def new_backend(tmp_path, client_class, extractor):
    return Backend(
        tmp_path / "home",
        lambda settings, folder: TelethonSource(settings, folder, make_client=client_class),
        lambda settings: extractor,
    )


@pytest.fixture
def setup(new_backend):
    with TestClient(create_app(new_backend), base_url=ADDRESS, headers={"origin": ADDRESS}) as client:
        yield client


def test_first_run_goes_to_the_setup_page(setup):
    answer = setup.get("/", follow_redirects=False)
    assert (answer.status_code, answer.headers["location"]) == (307, "/setup")
    assert setup.get("/api/setup").json()["fields"] == dict.fromkeys(ACCOUNTS, "missing")
    assert setup.post("/api/search", json={"query": "x"}).json()["code"] == "setup"


def test_code_then_done(setup, new_backend):
    assert setup.post("/api/setup/accounts", json=FORM).json() == {"next": "code"}
    wrong = setup.post("/api/setup/code", json={"code": "99999"})
    assert (wrong.status_code, wrong.json()["code"]) == (400, "wrong_code")
    assert setup.post("/api/setup/code", json={"code": " 123 45 "}).json() == {"next": "done"}
    status = setup.get("/api/setup").json()
    assert status["next"] == "done" and set(status["fields"].values()) == {"saved"}
    assert setup.get("/", follow_redirects=False).status_code == 200


def test_expired_code_and_a_new_one(setup, new_backend):
    setup.post("/api/setup/accounts", json=FORM)
    assert setup.get("/api/setup").json()["next"] == "code"  # also after a reload of the page
    new_backend.source()._client.expired = True
    assert setup.post("/api/setup/code", json={"code": "12345"}).json()["code"] == "expired_code"
    assert setup.post("/api/setup/new-code").json() == {"next": "code"}
    assert setup.post("/api/setup/code", json={"code": "12345"}).json() == {"next": "done"}


def test_account_with_a_password(setup, client_class):
    client_class.password = "made up password"
    setup.post("/api/setup/accounts", json=FORM)
    assert setup.post("/api/setup/code", json={"code": "12345"}).json() == {"next": "password"}
    assert setup.get("/api/setup").json()["next"] == "password"
    assert setup.post("/api/setup/password", json={"password": "nope"}).json()["code"] == "wrong_password"
    assert setup.post("/api/setup/password", json={"password": "made up password"}).json() == {"next": "done"}


def test_a_finished_sign_in_forgets_its_step(setup, new_backend):
    setup.post("/api/setup/accounts", json=FORM)
    client = new_backend.source()._client
    client.signed_in = True  # Telegram accepted the code, but the answer got lost
    assert setup.get("/api/setup").json()["next"] == "done"
    client.signed_in = False
    assert setup.get("/api/setup").json()["next"] == "accounts"


@pytest.mark.parametrize(
    "error, code, words",
    [
        (errors.FloodWaitError(None, 600), "flood_wait", "Wait 10 minutes"),
        (errors.FloodWaitError(None, 90), "flood_wait", "Wait 90 seconds"),
        (errors.ApiIdInvalidError(None), "wrong_keys", "API ID"),
        (errors.PhoneNumberInvalidError(None), "wrong_phone", "country code"),
        (errors.PhoneNumberFloodError(None), "flood_wait", "Too many"),
        (ConnectionError(), "offline", "internet"),
        (sqlite3.OperationalError("database is locked"), "busy", "already running"),
        (sqlite3.OperationalError("database or disk is full"), "session_file", "disk is full"),
        (errors.AuthKeyUnregisteredError(None), "signed_out", "Sign in again"),
        (errors.AuthKeyDuplicatedError(None), "signed_out", "Sign in again"),
        (errors.SendCodeUnavailableError(None), "no_new_code", "Use the last code"),
        (errors.UpdateAppToLoginError(None), "telegram", "UpdateAppToLoginError"),
    ],
)
def test_telegram_errors_are_explained(setup, client_class, error, code, words):
    client_class.send_error = error
    answer = setup.post("/api/setup/accounts", json=FORM).json()
    assert answer["code"] == code
    assert words in answer["message"]


def test_wrong_gemini_key(setup, extractor):
    extractor.error = TeleSearchError("Google did not accept the key.", "gemini_key")
    assert setup.post("/api/setup/accounts", json=FORM).json()["code"] == "gemini_key"


@pytest.mark.parametrize(
    "change",
    [
        {"telegram_api_id": "abc"},
        {"telegram_api_id": "0"},
        {"telegram_api_id": "²"},
        {"telegram_api_hash": "too short"},
        {"telegram_phone": "0120000001"},
        {"telegram_phone": "6580000001"},
        {"gemini_api_key": "  "},
    ],
)
def test_bad_input_is_refused_before_saving(setup, new_backend, change):
    answer = setup.post("/api/setup/accounts", json=FORM | change)
    assert (answer.status_code, answer.json()["code"]) == (400, "input")
    assert not (new_backend.folder / "settings.json").exists()


def test_secrets_never_come_back(setup, new_backend, caplog):
    setup.post("/api/setup/accounts", json=FORM)
    answers = [
        setup.get("/api/setup"),
        setup.get("/setup"),
        setup.post("/api/setup/accounts", json=FORM | {"telegram_api_hash": 12345}),
        setup.post("/api/setup/password", json={"password": ["made up password"]}),
    ]
    text = "".join(answer.text for answer in answers) + caplog.text + repr(new_backend.settings)
    for secret in (*FORM.values(), "made up password"):
        assert secret not in text
    assert json.loads((new_backend.folder / "settings.json").read_text())["gemini_api_key"] == "made-up-key"


def test_empty_fields_keep_saved_values(setup, new_backend):
    setup.post("/api/setup/accounts", json=FORM)
    answer = setup.post("/api/setup/accounts", json={"gemini_api_key": "another-key"})
    assert answer.json() == {"next": "code"}
    assert new_backend.settings.gemini_api_key == "another-key"
    assert new_backend.settings.telegram_phone == ACCOUNTS["telegram_phone"]


def test_another_phone_number_drops_the_old_session(setup, new_backend):
    setup.post("/api/setup/accounts", json=FORM)
    session = new_backend.folder / "telegram.session"
    session.write_text("old session")
    setup.post("/api/setup/accounts", json={"gemini_api_key": "another-key"})
    assert session.read_text() == "old session"
    setup.post("/api/setup/accounts", json={"telegram_phone": "+60120000009"})
    assert session.read_text() == ""


def test_malaysian_number_without_its_plus(setup, new_backend):
    setup.post("/api/setup/accounts", json=FORM | {"telegram_phone": "6012\u2013000 0001"})
    assert new_backend.settings.telegram_phone == "+60120000001"


def test_session_file_locked_by_another_copy(setup, client_class, monkeypatch):
    async def fail(client):
        raise sqlite3.OperationalError("database is locked")

    setup.post("/api/setup/accounts", json=FORM)
    monkeypatch.setattr(client_class, "disconnect", fail)
    assert setup.post("/api/setup/accounts", json={}).json() == {"next": "code"}


class OfflineClient(TelegramClient):
    """The real Telethon client. Only the network is replaced."""

    online = revoked = False

    async def connect(self):
        self.online = True

    def is_connected(self):
        return self.online

    async def __call__(self, request, *arguments, **options):
        if self.revoked:
            raise errors.SessionRevokedError(request)
        return types.messages.Messages(messages=[], topics=[], chats=[], users=[])


@pytest.fixture
def signed_in(tmp_path, extractor, monkeypatch):
    monkeypatch.setattr(OfflineClient, "revoked", False)
    save_settings(tmp_path, ACCOUNTS)
    backend = Backend(
        tmp_path,
        lambda settings, folder: TelethonSource(settings, folder, make_client=OfflineClient),
        lambda settings: extractor,
    )
    with TestClient(create_app(backend), base_url=ADDRESS, headers={"origin": ADDRESS}) as client:
        yield client


def test_session_ended_in_telegram(signed_in, monkeypatch):
    assert search(signed_in)["state"] == "done"
    assert signed_in.get("/api/setup").json()["next"] == "done"
    monkeypatch.setattr(OfflineClient, "revoked", True)
    assert search(signed_in)["problem"]["code"] == "signed_out"
    # The page the message leads to has to offer the sign-in.
    assert signed_in.get("/api/setup").json() | {"fields": 0} == {"fields": 0, "next": "accounts", "problem": None}


def test_damaged_session_file_is_explained(signed_in, tmp_path):
    file = tmp_path / "telegram.session"
    file.write_bytes(b"not a database" * 50)
    assert signed_in.get("/api/setup").json()["problem"]["code"] == "session_file"
    assert str(file) in signed_in.post("/api/setup/accounts", json={}).json()["message"]
    assert search(signed_in)["problem"]["code"] == "session_file"
