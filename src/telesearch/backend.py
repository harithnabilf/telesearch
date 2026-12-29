"""Holds the settings, the database, the accounts and the current search."""

import asyncio
from collections.abc import Callable
from pathlib import Path

from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session, sessionmaker

from telesearch.config import Settings, load_settings, make_private_folder, save_settings
from telesearch.db import open_database
from telesearch.errors import TeleSearchError
from telesearch.gemini import Extractor, GeminiExtractor
from telesearch.locations import Places
from telesearch.search import SearchJob
from telesearch.telegram import SESSION_NAME, TelegramSource, TelethonSource


def open_gemini(settings: Settings) -> Extractor:
    return GeminiExtractor(settings.gemini_api_key, settings.gemini_model, settings.requests_per_minute)


def open_data(folder: Path) -> sessionmaker[Session]:
    """Open the database, or say which file or folder is the problem."""
    file = folder / "telesearch.db"
    try:
        make_private_folder(folder)
        return open_database(file)
    except OSError as error:
        raise TeleSearchError(f"Could not use the data folder {folder} ({error.strerror}).") from None
    except DatabaseError as error:
        raise TeleSearchError(
            f"Could not open {file} ({error.orig}). If it is damaged, delete it to start with an empty list."
        ) from None


class Backend:
    """Tests and the demo pass their own `open_source` and `open_extractor`."""

    def __init__(
        self,
        folder: Path,
        open_source: Callable[[Settings, Path], TelegramSource] = TelethonSource,
        open_extractor: Callable[[Settings], Extractor] = open_gemini,
        demo: bool = False,
    ):
        self.folder = folder
        self.demo = demo
        self.sessions = open_data(folder)
        self.settings = load_settings(folder)
        self.places = Places(self.settings.aliases)
        self.job: SearchJob | None = None
        self._open_source = open_source
        self._open_extractor = open_extractor
        self._source: TelegramSource | None = None
        self._extractor: Extractor | None = None
        self._starting = asyncio.Lock()

    @property
    def ready(self) -> bool:
        return self.demo or self.settings.complete

    def source(self) -> TelegramSource:
        self._require_settings()
        if self._source is None:
            self._source = self._open_source(self.settings, self.folder)
        return self._source

    def extractor(self) -> Extractor:
        self._require_settings()
        if self._extractor is None:
            self._extractor = self._open_extractor(self.settings)
        return self._extractor

    async def change_settings(self, changes: dict) -> None:
        await self.close_accounts()
        if any(changes.get(name, value) != value for name, value in self.settings.telegram_login.items()):
            # The saved session belongs to the old account. Remove it before
            # saving, so that new settings never meet an old session.
            try:
                (self.folder / SESSION_NAME).unlink(missing_ok=True)
            except OSError:
                raise TeleSearchError(
                    "TeleSearch is already running in another window. Close that one first.", "busy"
                ) from None
        save_settings(self.folder, changes)
        self.settings = load_settings(self.folder)

    async def start_search(self, query: str) -> SearchJob:
        """Only one search runs at a time, so a new one stops the old one."""
        source, extractor = self.source(), self.extractor()
        async with self._starting:
            if self.job:
                await self.job.cancel()
            self.job = SearchJob(query, source, extractor, self.sessions, self.places, self.settings.max_posts)
            self.job.start()
            return self.job

    async def close_accounts(self) -> None:
        if self.job:
            await self.job.cancel()
        if self._source:
            await self._source.close()
        if self._extractor:
            await self._extractor.close()
        self._source = self._extractor = None

    async def close(self) -> None:
        await self.close_accounts()
        self.sessions.kw["bind"].dispose()

    def _require_settings(self) -> None:
        if not self.ready:
            raise TeleSearchError("Finish the setup first.", "setup")
