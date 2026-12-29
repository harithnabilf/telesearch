"""Holds the settings, the database, the accounts and the current search."""

import asyncio
from collections.abc import Callable
from pathlib import Path

from telesearch.config import Settings, load_settings, make_private_folder, save_settings
from telesearch.db import open_database
from telesearch.errors import TeleSearchError
from telesearch.gemini import Extractor, GeminiExtractor
from telesearch.locations import Places
from telesearch.search import SearchJob
from telesearch.telegram import TelegramSource, TelethonSource


def open_gemini(settings: Settings) -> Extractor:
    return GeminiExtractor(settings.gemini_api_key, settings.gemini_model, settings.requests_per_minute)


class Backend:
    """Tests and the demo pass their own `open_source` and `open_extractor`."""

    def __init__(
        self,
        folder: Path,
        open_source: Callable[[Settings, Path], TelegramSource] = TelethonSource,
        open_extractor: Callable[[Settings], Extractor] = open_gemini,
        demo: bool = False,
    ):
        make_private_folder(folder)
        self.folder = folder
        self.demo = demo
        self.settings = load_settings(folder)
        self.places = Places(self.settings.aliases)
        self.sessions = open_database(folder / "telesearch.db")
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
        before = self.settings
        save_settings(self.folder, changes)
        self.settings = load_settings(self.folder)
        if self.settings.telegram_login != before.telegram_login:
            # The saved session belongs to the old account.
            (self.folder / "telegram.session").unlink(missing_ok=True)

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
