"""Signing in to Telegram and searching the groups of the signed-in account."""

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Protocol

from telethon import TelegramClient, errors
from telethon.tl.custom import Message
from telethon.tl.functions.updates import GetStateRequest
from telethon.tl.types import Channel, MessageEntityTextUrl

from telesearch.config import Settings, make_private_file
from telesearch.errors import TeleSearchError
from telesearch.posts import CONTACT_LINK, Post

log = logging.getLogger(__name__)

SESSION_NAME = "telegram.session"
CONNECT_SECONDS = 30


class TelegramSource(Protocol):
    # "code" or "password" in the middle of a sign-in, so that a reloaded page
    # can go on with the same step.
    waiting_for: str | None

    async def is_signed_in(self) -> bool: ...

    async def send_code(self) -> None: ...

    async def enter_code(self, code: str) -> bool:
        """Return True if the account also needs its password."""

    async def enter_password(self, password: str) -> None: ...

    def search(self, text: str) -> AsyncIterator[Post]:
        """Posts from groups and channels that contain the text, newest first."""

    async def close(self) -> None: ...


class TelethonSource:
    def __init__(self, settings: Settings, folder: Path, make_client: Callable = TelegramClient):
        self.waiting_for: str | None = None
        self._settings = settings
        self._session_file = folder / SESSION_NAME
        self._make_client = make_client
        self._client: TelegramClient | None = None

    async def is_signed_in(self) -> bool:
        # Not is_user_authorized(): Telethon remembers its first answer, so it
        # would go on saying yes after the session is ended in Telegram.
        try:
            async with self._telegram() as client:
                await client(GetStateRequest())
        except TeleSearchError as problem:
            if problem.code == "signed_out":
                return False
            raise
        self.waiting_for = None
        return True

    async def send_code(self) -> None:
        async with self._telegram() as client:
            await client.send_code_request(self._settings.telegram_phone)
        self.waiting_for = "code"

    async def enter_code(self, code: str) -> bool:
        async with self._telegram() as client:
            try:
                await client.sign_in(self._settings.telegram_phone, code)
            except errors.SessionPasswordNeededError:
                self.waiting_for = "password"
                return True
        self.waiting_for = None
        return False

    async def enter_password(self, password: str) -> None:
        async with self._telegram() as client:
            await client.sign_in(password=password)
        self.waiting_for = None

    async def search(self, text: str) -> AsyncIterator[Post]:
        async with self._telegram() as client:
            async for message in client.iter_messages(None, search=text):
                # Private chats are none of this app's business.
                if message.raw_text and (message.is_group or message.is_channel):
                    yield to_post(message)

    async def close(self) -> None:
        client, self._client, self.waiting_for = self._client, None, None
        if client:
            try:
                await client.disconnect()
            except Exception as error:  # such as a session file that another copy has locked
                log.warning("Could not close the Telegram session: %s", type(error).__name__)

    @asynccontextmanager
    async def _telegram(self) -> AsyncIterator[TelegramClient]:
        """Give the connected client, and explain every error that happens with it."""
        try:
            if self._client is None:
                make_private_file(self._session_file)
                self._client = self._make_client(
                    str(self._session_file),
                    self._settings.telegram_api_id,
                    self._settings.telegram_api_hash,
                    connection_retries=2,
                    receive_updates=False,
                )
            if not self._client.is_connected():
                await self._connect()
            yield self._client
        except Exception as error:
            if isinstance(error, (errors.AuthKeyDuplicatedError, errors.AuthKeyNotFound)):
                # Telegram does not accept this session any more, so start a new one.
                await self.close()
                with suppress(OSError):
                    self._session_file.unlink()
            raise explain(error, self._session_file) from error

    async def _connect(self) -> None:
        """Connect, or give up: Telethon waits forever on a network that blocks Telegram."""
        try:
            async with asyncio.timeout(CONNECT_SECONDS):
                await self._client.connect()
        except (TimeoutError, asyncio.CancelledError):
            # A half-made connection never answers, so the next try needs a new client.
            await self.close()
            raise


def to_post(message: Message) -> Post:
    return Post(
        chat_id=message.chat_id,
        message_id=message.id,
        sender_id=message.sender_id or message.chat_id,
        text=message.raw_text + _hidden_contact_links(message),
        posted_at=message.date,
        edited_at=message.edit_date,
        chat_title=getattr(message.chat, "title", None) or "Unknown group",
        link=message_link(message.chat, message.id),
    )


def message_link(chat, message_id: int) -> str | None:
    if not isinstance(chat, Channel):
        return None  # small basic groups have no message links
    names = [chat.username, *(name.username for name in chat.usernames or [] if name.active)]
    username = next((name for name in names if name), None)
    return f"https://t.me/{username}/{message_id}" if username else f"https://t.me/c/{chat.id}/{message_id}"


def _hidden_contact_links(message: Message) -> str:
    """Links behind words such as "WhatsApp me", which plain text would lose."""
    urls = {entity.url for entity, _ in message.get_entities_text(MessageEntityTextUrl)}
    return "".join(f"\n{url}" for url in sorted(urls) if CONTACT_LINK.search(url))


def explain(error: Exception, session_file: Path) -> TeleSearchError:
    """Turn a Telegram error into something the person can act on."""
    match error:
        case TeleSearchError():
            return error
        case errors.FloodWaitError():
            return TeleSearchError(
                f"Telegram wants a break. Wait {_duration(error.seconds)}, then try again.", "flood_wait"
            )
        case errors.PhoneCodeInvalidError() | errors.PhoneCodeEmptyError():
            return TeleSearchError("That code is not right. Check it and try again.", "wrong_code")
        case errors.PhoneCodeExpiredError() | errors.PhoneCodeHashEmptyError():
            return TeleSearchError("That code has expired. Ask for a new one.", "expired_code")
        case ValueError() if "phone_code_hash" in str(error):
            return TeleSearchError("That code no longer works. Ask for a new one.", "expired_code")
        case errors.SendCodeUnavailableError():
            return TeleSearchError(
                "Telegram cannot send another code now. Use the last code it sent, or try again later.", "no_new_code"
            )
        case errors.PasswordHashInvalidError():
            return TeleSearchError("That password is not right. Try again.", "wrong_password")
        case errors.ApiIdInvalidError():
            return TeleSearchError("Telegram did not accept the API ID and API hash. Check both.", "wrong_keys")
        case errors.PhoneNumberInvalidError() | errors.PhoneNumberUnoccupiedError():
            return TeleSearchError(
                "No Telegram account has that phone number. Include the country code, such as +60.", "wrong_phone"
            )
        case errors.PhoneNumberBannedError():
            return TeleSearchError("Telegram has banned that phone number.", "wrong_phone")
        case errors.PhoneNumberFloodError() | errors.PhonePasswordFloodError():
            return TeleSearchError("Too many sign-in attempts. Wait a few hours, then try again.", "flood_wait")
        # Not all of AuthKeyError: Telethon also puts unrelated errors in that class.
        case errors.UnauthorizedError() | errors.AuthKeyDuplicatedError() | errors.AuthKeyNotFound():
            return TeleSearchError(
                "TeleSearch is not signed in to Telegram, or the session was ended. Sign in again.", "signed_out"
            )
        case sqlite3.OperationalError() if "locked" in str(error):
            return TeleSearchError("TeleSearch is already running in another window. Close that one first.", "busy")
        case sqlite3.DatabaseError():
            return TeleSearchError(
                f"Could not use the Telegram session file ({error}). If it is damaged, stop TeleSearch, "
                f"delete {session_file} and sign in again.",
                "session_file",
            )
        case OSError():
            return TeleSearchError("Could not reach Telegram. Check your internet connection.", "offline")
    log.warning("Telegram error: %s", type(error).__name__, exc_info=error)
    return TeleSearchError(f"Telegram reported a problem ({type(error).__name__}). Try again.", "telegram")


def _duration(seconds: int) -> str:
    if seconds < 120:
        return f"{seconds} seconds"
    if seconds < 2 * 3600:
        return f"{round(seconds / 60)} minutes"
    return f"{round(seconds / 3600)} hours"
