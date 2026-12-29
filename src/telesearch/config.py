"""Settings: where they are kept, and how they are read and saved."""

import json
import os
from dataclasses import dataclass, field, fields
from pathlib import Path

from telesearch.errors import TeleSearchError
from telesearch.locations import DEFAULT_ALIASES

DEFAULT_MODEL = "gemini-3.5-flash-lite"

# Setting name -> environment variable that overrides the saved value.
ENVIRONMENT = {
    "telegram_api_id": "TELEGRAM_API_ID",
    "telegram_api_hash": "TELEGRAM_API_HASH",
    "telegram_phone": "TELEGRAM_PHONE_NUMBER",
    "gemini_api_key": "AI_API_KEY",
    "gemini_model": "AI_MODEL",
    "requests_per_minute": "AI_RPM",
    "aliases": "TELEGRAM_SEARCH_ALIASES",
    "max_posts": "TELEGRAM_MAX_POSTS",
}

# The settings the setup page asks for. The rest have defaults that work.
ACCOUNT_FIELDS = ("telegram_api_id", "telegram_api_hash", "telegram_phone", "gemini_api_key")
NUMBER_FIELDS = ("telegram_api_id", "requests_per_minute", "max_posts")


@dataclass(frozen=True)
class Settings:
    # repr=False keeps secrets out of logs and error messages.
    telegram_api_id: int = field(default=0, repr=False)
    telegram_api_hash: str = field(default="", repr=False)
    telegram_phone: str = field(default="", repr=False)
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = DEFAULT_MODEL
    requests_per_minute: int = 10
    aliases: str = DEFAULT_ALIASES
    max_posts: int = 1000

    @property
    def complete(self) -> bool:
        return all(getattr(self, name) for name in ACCOUNT_FIELDS)

    @property
    def telegram_login(self) -> dict[str, int | str]:
        names = ("telegram_api_id", "telegram_api_hash", "telegram_phone")
        return {name: getattr(self, name) for name in names}


def data_folder() -> Path:
    """The private folder for settings, the Telegram session and the database."""
    chosen = os.environ.get("TELESEARCH_HOME")
    return Path(chosen).expanduser() if chosen else Path.home() / ".telesearch"


def make_private_folder(folder: Path) -> None:
    if not folder.exists():
        folder.mkdir(parents=True, mode=0o700)


def make_private_file(path: Path) -> None:
    """Create the file if it is new, and let only this user open it.

    SQLite would create it readable for every user of the computer. Windows
    has no such file modes, and keeps the home folder private instead.
    """
    path.touch(mode=0o600)
    path.chmod(0o600)


def load_settings(folder: Path) -> Settings:
    values = _read_file(folder) | _read_environment()
    known = {f.name for f in fields(Settings)}
    values = {name: value for name, value in values.items() if name in known}
    for name in NUMBER_FIELDS:
        if name in values:
            values[name] = _whole_number(name, values[name])
    return Settings(**values)


def save_settings(folder: Path, changes: dict) -> None:
    """Merge the changes into settings.json, readable only by this user."""
    make_private_folder(folder)
    path = folder / "settings.json"
    text = json.dumps(_read_file(folder) | changes, indent=2)
    # Write a new file and swap it in, so a crash cannot leave half a file.
    temporary = path.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    with open(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
    os.replace(temporary, path)


def where_set(folder: Path) -> dict[str, str]:
    """Say where each account setting comes from, without giving its value."""
    saved, environment = _read_file(folder), _read_environment()
    return {
        name: "environment" if name in environment else "saved" if saved.get(name) else "missing"
        for name in ACCOUNT_FIELDS
    }


def _read_file(folder: Path) -> dict:
    path = folder / "settings.json"
    if not path.exists():
        return {}
    try:
        values = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        values = None
    if not isinstance(values, dict):
        raise TeleSearchError(f"Could not read {path}. Fix it, or delete it to set up again.")
    return values


def _read_environment() -> dict:
    found = {name: os.environ.get(variable, "").strip() for name, variable in ENVIRONMENT.items()}
    return {name: value for name, value in found.items() if value}


def _whole_number(name: str, value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = 0
    if number < 1:
        raise TeleSearchError(f"{ENVIRONMENT[name]} must be a whole number above zero.")
    return number
