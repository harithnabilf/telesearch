"""Turning real Telethon message objects into posts, and the client's life cycle."""

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import ACCOUNTS
from telethon import errors, types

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
    def __init__(self, messages, error=None, signed_in=True):
        self.messages, self.error, self.signed_in = messages, error, signed_in

    def is_connected(self):
        return True

    async def is_user_authorized(self):
        return self.signed_in

    async def iter_messages(self, entity, search):
        for item in self.messages:
            yield item
        if self.error:
            raise self.error


def run_search(client):
    async def collect():
        source = TelethonSource(Settings(**ACCOUNTS), Path(), lambda *a, **k: client)
        return [post async for post in source.search("seksyen 7")]

    return asyncio.run(collect())


def test_private_chats_and_empty_messages_are_ignored():
    user = types.User(77, first_name="Demo")
    messages = [
        message(AGENT, user, text="private words"),
        message(types.PeerChannel(123), channel(), text=""),
        message(types.PeerChannel(123), channel(), text="WTS unit"),
    ]
    assert [post.text for post in run_search(SearchClient(messages))] == ["WTS unit"]


@pytest.mark.parametrize(
    "client, code",
    [
        (SearchClient([], signed_in=False), "signed_out"),
        (SearchClient([], errors.FloodWaitError(None, 300)), "flood_wait"),
        (SearchClient([], errors.SessionRevokedError(None)), "signed_out"),
        (SearchClient([], TimeoutError()), "offline"),
        (SearchClient([], errors.ChannelPrivateError(None)), "telegram"),
    ],
)
def test_search_problems_are_explained(client, code):
    with pytest.raises(TeleSearchError) as problem:
        run_search(client)
    assert problem.value.code == code


def test_real_client_lets_go_of_its_session_file(tmp_path):
    """Windows cannot delete an open file, and new accounts need a fresh session."""

    async def open_and_close():
        source = TelethonSource(Settings(**ACCOUNTS), tmp_path)
        await source.close()

    asyncio.run(open_and_close())
    (tmp_path / "telegram.session").unlink()
