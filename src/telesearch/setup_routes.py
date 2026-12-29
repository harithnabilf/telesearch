"""API for the setup page: accounts first, then the Telegram sign-in."""

import re

from fastapi import APIRouter, Request
from pydantic import BaseModel

from telesearch.backend import Backend
from telesearch.config import ACCOUNT_FIELDS, where_set
from telesearch.errors import TeleSearchError
from telesearch.locations import simplify

router = APIRouter()


class Accounts(BaseModel):
    """An empty field keeps the value that is already saved."""

    telegram_api_id: str = ""
    telegram_api_hash: str = ""
    telegram_phone: str = ""
    gemini_api_key: str = ""


class Code(BaseModel):
    code: str


class Password(BaseModel):
    password: str


def backend_of(request: Request) -> Backend:
    return request.app.state.backend


@router.get("")
async def status(request: Request):
    """Tells the page which step is next and which values exist, never what they are."""
    backend = backend_of(request)
    fields = where_set(backend.folder)
    if not backend.settings.complete:
        return {"fields": fields, "next": "accounts", "problem": None}
    source = backend.source()
    try:
        signed_in, problem = await source.is_signed_in(), None
    except TeleSearchError as error:
        signed_in, problem = False, error.as_dict()
    # A reload in the middle of a sign-in goes on with the same code.
    step = "done" if signed_in else source.waiting_for or "accounts"
    return {"fields": fields, "next": step, "problem": problem}


@router.post("/accounts")
async def save_accounts(request: Request, accounts: Accounts):
    backend = backend_of(request)
    changes = clean_accounts(accounts)
    missing = [
        name for name in ACCOUNT_FIELDS if name not in changes and where_set(backend.folder)[name] == "missing"
    ]
    if missing:
        raise TeleSearchError("Fill in every field.", "input")
    await backend.change_settings(changes)
    await backend.extractor().check()
    if await backend.source().is_signed_in():
        return {"next": "done"}
    await backend.source().send_code()
    return {"next": "code"}


@router.post("/new-code")
async def new_code(request: Request):
    await backend_of(request).source().send_code()
    return {"next": "code"}


@router.post("/code")
async def enter_code(request: Request, body: Code):
    digits = re.sub(r"\D", "", body.code)
    if not digits:
        raise TeleSearchError("Type the code that Telegram sent you.", "wrong_code")
    needs_password = await backend_of(request).source().enter_code(digits)
    return {"next": "password" if needs_password else "done"}


@router.post("/password")
async def enter_password(request: Request, body: Password):
    if not body.password:
        raise TeleSearchError("Type your Telegram password.", "wrong_password")
    await backend_of(request).source().enter_password(body.password)
    return {"next": "done"}


def clean_accounts(accounts: Accounts) -> dict:
    changes = {name: value.strip() for name, value in accounts.model_dump().items() if value.strip()}
    if api_id := changes.get("telegram_api_id"):
        if not api_id.isdecimal() or int(api_id) == 0:
            raise TeleSearchError("The API ID is a number, such as 1234567.", "input")
        changes["telegram_api_id"] = int(api_id)
    if api_hash := changes.get("telegram_api_hash"):
        if not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
            raise TeleSearchError("The API hash has 32 letters and numbers. Copy it again.", "input")
    if phone := changes.get("telegram_phone"):
        digits = re.sub(r"[\s()-]", "", simplify(phone))
        if re.fullmatch(r"601[0-9]{8,9}", digits):
            digits = "+" + digits  # a Malaysian mobile number that only misses its plus
        if not re.fullmatch(r"\+[1-9][0-9]{7,14}", digits):
            raise TeleSearchError(
                "Start the phone number with + and its country code, such as +60 12-000 0001.", "input"
            )
        changes["telegram_phone"] = digits
    return changes
