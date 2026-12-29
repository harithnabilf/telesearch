"""Signing in to Telegram and searching the groups of the signed-in account."""

import logging
import sqlite3
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Protocol

from telethon import TelegramClient, errors
from telethon.tl.custom import Message
from telethon.tl.types import Channel, MessageEntityTextUrl

from telesearch.config import Settings
from telesearch.errors import TeleSearchError
from telesearch.posts import CONTACT_LINK, Post

log = logging.getLogger(__name__)


class TelegramSource(Protocol):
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
        self._phone = settings.telegram_phone
        self._client = make_client(
            str(folder / "telegram"),
            settings.telegram_api_id,
            settings.telegram_api_hash,
            connection_retries=2,
            receive_updates=False,
        )

    async def is_signed_in(self) -> bool:
        try:
            await self._connect()
            return await self._client.is_user_authorized()
        except Exception as error:
            raise explain(error) from error

    async def send_code(self) -> None:
        try:
            await self._connect()
            await self._client.send_code_request(self._phone)
        except Exception as error:
            raise explain(error) from error

    async def enter_code(self, code: str) -> bool:
        try:
            await self._connect()
            await self._client.sign_in(self._phone, code)
        except errors.SessionPasswordNeededError:
            return True
        except Exception as error:
            raise explain(error) from error
        return False

    async def enter_password(self, password: str) -> None:
        try:
            await self._connect()
            await self._client.sign_in(password=password)
        except Exception as error:
            raise explain(error) from error

    async def search(self, text: str) -> AsyncIterator[Post]:
        if not await self.is_signed_in():
            raise TeleSearchError("You are not signed in to Telegram.", "signed_out")
        try:
            async for message in self._client.iter_messages(None, search=text):
                # Private chats are none of this app's business.
                if message.raw_text and (message.is_group or message.is_channel):
                    yield to_post(message)
        except Exception as error:
            raise explain(error) from error

    async def close(self) -> None:
        await self._client.disconnect()

    async def _connect(self) -> None:
        if not self._client.is_connected():
            await self._client.connect()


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


def explain(error: Exception) -> TeleSearchError:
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
        case errors.UnauthorizedError() | errors.AuthKeyError():
            return TeleSearchError("Telegram has signed this app out. Sign in again.", "signed_out")
        case sqlite3.OperationalError():
            return TeleSearchError("TeleSearch is already running in another window. Close that one first.", "busy")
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
