"""Turning real Telethon message objects into posts, and the client's life cycle."""

import asyncio
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from conftest import ACCOUNTS
from telethon import TelegramClient, errors, types

from telesearch import telegram
from telesearch.config import Settings
from telesearch.errors import TeleSearchError
from telesearch.telegram import TelethonSource, message_link, to_post

DATE = datetime(2026, 1, 1, tzinfo=UTC)
PHOTO = types.ChatPhotoEmpty()
AGENT = types.PeerUser(77)
CLIENT = SimpleNamespace(_self_id=1, _mb_entity_cache={})  # what Telethon needs to finish a message


def channel(**fields):
    return types.Channel(**{"id": 123, "title": "Demo group", "photo": PHOTO, "date": DATE, "megagroup": True} | fields)


def message(peer, chat, text="WTS unit", sender=AGENT, **fields):
    built = types.Message(id=5, peer_id=peer, date=DATE, message=text, from_id=sender, **fields)
    built._finish_init(CLIENT, {built.chat_id: chat}, None)
    return built


def test_post_from_a_group():
    post = to_post(message(types.PeerChannel(123), channel()))
    assert post.key == (-1000000000123, 5)
    assert (post.sender_id, post.text, post.chat_title) == (77, "WTS unit", "Demo group")
    assert post.link == "https://t.me/c/123/5"
    assert post.posted_at == DATE and post.edited_at is None


def test_channel_post_without_a_sender_counts_as_the_channel():
    built = message(types.PeerChannel(123), channel(broadcast=True, megagroup=False), sender=None)
    assert to_post(built).sender_id == -1000000000123


def test_links():
    old_and_new_names = [types.Username("old_demo"), types.Username("new_demo", active=True)]
    assert message_link(channel(username="demo"), 5) == "https://t.me/demo/5"
    assert message_link(channel(usernames=old_and_new_names), 5) == "https://t.me/new_demo/5"
    small_group = types.Chat(id=9, title="Small", photo=PHOTO, participants_count=3, date=DATE, version=1)
    assert message_link(small_group, 5) is None


def test_hidden_whatsapp_link_is_kept():
    entities = [
        types.MessageEntityTextUrl(0, 8, "https://wa.me/60120000001"),
        types.MessageEntityTextUrl(0, 8, "https://example.com/photos"),
    ]
    post = to_post(message(types.PeerChannel(123), channel(), text="WhatsApp me", entities=entities))
    assert post.text == "WhatsApp me\nhttps://wa.me/60120000001"


class SearchClient:
    def __init__(self, messages, error=None):
        self.messages, self.error = messages, error

    def is_connected(self):
        return True

    async def iter_messages(self, entity, search):
        for item in self.messages:
            yield item
        if self.error:
            raise self.error


def run_search(client, folder):
    async def collect():
        source = TelethonSource(Settings(**ACCOUNTS), folder, lambda *a, **k: client)
        return [post async for post in source.search("seksyen 7")]

    return asyncio.run(collect())


def test_private_chats_and_empty_messages_are_ignored(tmp_path):
    user = types.User(77, first_name="Demo")
    messages = [
        message(AGENT, user, text="private words"),
        message(types.PeerChannel(123), channel(), text=""),
        message(types.PeerChannel(123), channel(), text="WTS unit"),
    ]
    assert [post.text for post in run_search(SearchClient(messages), tmp_path)] == ["WTS unit"]


@pytest.mark.parametrize(
    "client, code",
    [
        (SearchClient([], errors.AuthKeyUnregisteredError(None)), "signed_out"),
        (SearchClient([], errors.FloodWaitError(None, 300)), "flood_wait"),
        (SearchClient([], errors.SessionRevokedError(None)), "signed_out"),
        (SearchClient([], errors.AuthKeyNotFound()), "signed_out"),
        (SearchClient([], TimeoutError()), "offline"),
        (SearchClient([], errors.ChannelPrivateError(None)), "telegram"),
    ],
)
def test_search_problems_are_explained(client, code, tmp_path):
    with pytest.raises(TeleSearchError) as problem:
        run_search(client, tmp_path)
    assert problem.value.code == code


class RealClient(TelegramClient):
    """The real client with its session file, but it never goes online."""

    async def connect(self):
        raise self.error


@pytest.mark.parametrize(
    "error, kept",
    [(OSError(), True), (errors.AuthKeyDuplicatedError(None), False), (errors.AuthKeyNotFound(), False)],
)
def test_session_file_after_a_problem(tmp_path, monkeypatch, error, kept):
    """Windows cannot delete an open file, so this also tests that close() lets go of it."""
    monkeypatch.setattr(RealClient, "error", error, raising=False)
    file = tmp_path / "telegram.session"

    async def try_and_close():
        source = TelethonSource(Settings(**ACCOUNTS), tmp_path, RealClient)
        with pytest.raises(TeleSearchError):
            await source.send_code()
        assert file.exists() is kept
        await source.close()

    asyncio.run(try_and_close())
    file.unlink(missing_ok=True)


class SilentClient:
    """Telegram is blocked: the connection is made, but no answer ever comes."""

    connected = False

    def is_connected(self):
        return self.connected

    async def connect(self):
        self.connected = True  # Telethon says so too, although nothing works yet
        await asyncio.Event().wait()

    async def disconnect(self):
        self.connected = False


def test_a_network_that_never_answers(tmp_path, monkeypatch):
    monkeypatch.setattr(telegram, "CONNECT_SECONDS", 0.01)
    clients = []

    def make_client(*arguments, **options):
        clients.append(SilentClient())
        return clients[-1]

    async def try_twice():
        source = TelethonSource(Settings(**ACCOUNTS), tmp_path, make_client)
        for _ in range(2):
            with pytest.raises(TeleSearchError) as problem:
                await source.is_signed_in()
            assert problem.value.code == "offline"

    asyncio.run(asyncio.wait_for(try_twice(), 5))
    assert len(clients) == 2 and not any(client.connected for client in clients)


def test_stop_while_connecting(tmp_path):
    client = SilentClient()

    async def stop():
        source = TelethonSource(Settings(**ACCOUNTS), tmp_path, lambda *a, **k: client)
        connecting = asyncio.create_task(source.is_signed_in())
        await asyncio.sleep(0.01)
        assert client.connected
        connecting.cancel()
        await asyncio.wait([connecting])

    asyncio.run(stop())
    assert not client.connected
