"""One property as read from a post, with messy values cleaned up.

The field types and descriptions are also the schema sent to Gemini. The
validators accept what a model may still get wrong, such as "RM 455k" for a
price or "N/A" for a missing name, so that one odd value never loses a listing.
"""

import re
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, field_validator

from telesearch.locations import simplify

PropertyType = Literal[
    "Terrace house", "Semi-D", "Bungalow", "Townhouse", "Cluster house",
    "Flat", "Apartment", "Condominium", "Serviced residence", "Studio", "SOHO",
    "Room", "Shop", "Office", "Factory or warehouse", "Hotel", "Land", "Other",
]  # fmt: skip
Tenure = Literal["Freehold", "Leasehold"]
LandTitle = Literal["Bumi lot", "Non-Bumi lot", "Malay reserve"]

EMPTY = {"", "n/a", "na", "nil", "none", "null", "unknown", "not given", "not stated", "-"}
KINDS = {
    "sale": "sale", "sell": "sale", "for sale": "sale", "wts": "sale", "jual": "sale", "dijual": "sale",
    "rent": "rent", "let": "rent", "for rent": "rent", "wtl": "rent", "sewa": "rent", "disewa": "rent",
}  # fmt: skip
UNAVAILABLE = re.compile(r"\b(false|no|not|0|unavailable|sold|rented|taken|closed)\b")

LARGEST = 10_000_000_000  # no home costs this much, and SQLite cannot store much larger numbers
MULTIPLIERS = {
    "k": 1_000, "ribu": 1_000,
    "m": 1_000_000, "mil": 1_000_000, "mill": 1_000_000, "million": 1_000_000, "juta": 1_000_000,
}  # fmt: skip
NUMBER = re.compile(r"(\d{1,3}(?:[, ]\d{3})+|\d+)(\.\d+)?\s*(k|ribu|million|mill|mil|m|juta)?")
# Words that may stand next to a number without changing it.
AROUND_NUMBER = re.compile(
    r"(?<![a-z])(rm|myr|nego|negotiable|asking|only|per|month|monthly|mth|sebulan|bulan|bln|"
    r"sq\.? ?ft|sf|kaki persegi|bath|baths|bathrooms?|bilik air|storeys?|tingkat)(?![a-z])"
)
SIDES = re.compile(r"(\d+(?:\.\d+)?) ?(?:ft|')? ?[x×] ?(\d+(?:\.\d+)?) ?(?:ft|')?")

# A Malaysian mobile number without its first 0 or 60. Those that start with
# 11 or 15 are one digit longer.
MOBILE = r"1(?:[15]\d{8}|[02-46-9]\d{7})"


class Listing(BaseModel):
    kind: Literal["sale", "rent"]
    available: bool = Field(default=True, description="False only if sold, rented or taken")
    property_type: PropertyType = "Other"
    storeys: float | None = Field(default=None, description="Landed homes only, such as 1, 1.5 or 2")
    lot: str | None = Field(default=None, description="Corner lot, End lot, Intermediate lot, or the floor as Level 5")
    location: str = Field(default="", description="Building, street, area and town, most specific first")
    price: int | None = Field(default=None, description="In RM. Per month for rent")
    bedrooms: str | None = Field(default=None, description='Such as "3", "3+1" or "Studio"')
    bathrooms: int | None = None
    built_up_sqft: int | None = None
    land_sqft: int | None = None
    tenure: Tenure | None = None
    land_title: LandTitle | None = None
    contact_name: str | None = None
    contact_number: str | None = None

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, value: Any) -> Any:
        return KINDS.get(str(value).strip().lower(), value)

    @field_validator("available", mode="before")
    @classmethod
    def _available(cls, value: Any) -> bool:
        return not UNAVAILABLE.search(simplify(str(value)))

    @field_validator("property_type", mode="before")
    @classmethod
    def _property_type(cls, value: Any) -> str:
        return next((name for name in get_args(PropertyType) if letters(name) == letters(value)), "Other")

    @field_validator("tenure", mode="before")
    @classmethod
    def _tenure(cls, value: Any) -> str | None:
        return starting_with(value, get_args(Tenure))

    @field_validator("land_title", mode="before")
    @classmethod
    def _land_title(cls, value: Any) -> str | None:
        return starting_with(value, get_args(LandTitle))

    @field_validator("price", "bathrooms", mode="before")
    @classmethod
    def _whole(cls, value: Any) -> int | None:
        return round(parse_number(value) or 0) or None

    @field_validator("built_up_sqft", "land_sqft", mode="before")
    @classmethod
    def _size(cls, value: Any) -> int | None:
        return round(parse_size(value) or 0) or None

    @field_validator("storeys", mode="before")
    @classmethod
    def _storeys(cls, value: Any) -> float | None:
        return parse_number(value)

    @field_validator("bedrooms", mode="before")
    @classmethod
    def _bedrooms(cls, value: Any) -> str | None:
        return parse_bedrooms(value)

    @field_validator("contact_number", mode="before")
    @classmethod
    def _contact_number(cls, value: Any) -> str | None:
        return parse_phone(value)

    @field_validator("location", mode="before")
    @classmethod
    def _location(cls, value: Any) -> str:
        return tidy(value) or ""

    @field_validator("lot", "contact_name", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str | None:
        return tidy(value)


def letters(value: Any) -> str:
    return re.sub(r"[^a-z]", "", str(value).lower())


def starting_with(value: Any, options: tuple[str, ...]) -> str | None:
    """The option that the value begins with, so "LEASEHOLD (99 years)" is "Leasehold"."""
    return next((option for option in options if letters(value).startswith(letters(option))), None)


def tidy(value: Any) -> str | None:
    """Trimmed text without SHOUTING, or None if it says nothing."""
    text = " ".join(str(value).split()) if value is not None else ""
    if text.lower() in EMPTY:
        return None
    return ", ".join(_calm(part.strip()) for part in text.split(","))


def _calm(text: str) -> str:
    # Short names such as USJ 1 or KLCC are meant to be in capitals.
    return text.title() if text.isupper() and len(letters(text)) > 4 else text


def parse_number(value: Any) -> float | None:
    """Read 455000, "RM 455k nego", "1.2 mil" or "1,100 sqft". Zero means "not given".

    Text that is not clearly one number gives None. "RM400k - RM450k" or
    "1 acre" must not turn into a wrong price or size.
    """
    if isinstance(value, bool) or value is None:
        return None
    if not isinstance(value, (int, float)):
        found = NUMBER.fullmatch(AROUND_NUMBER.sub(" ", simplify(str(value))).strip(" /."))
        if not found:
            return None
        digits, decimals, unit = found.groups()
        if decimals and not unit and len(decimals) > 3:
            return None  # "455.000" could be 455 or 455,000
        value = float(re.sub("[, ]", "", digits) + (decimals or "")) * MULTIPLIERS.get(unit, 1)
    return float(value) if 0 < value <= LARGEST else None


def parse_size(value: Any) -> float | None:
    """Like parse_number, and also "22x75": the two sides of a lot in feet."""
    sides = SIDES.fullmatch(simplify(str(value)).strip())
    return parse_number(float(sides[1]) * float(sides[2]) if sides else value)


def parse_bedrooms(value: Any) -> str | None:
    """Return "3", "3+1" or "Studio"."""
    text = str(value or "").strip().lower()
    if "studio" in text:
        return "Studio"
    found = re.search(r"([1-9]\d?)(?:\.0)?(?:\s*\+\s*([1-9]))?", text)
    if not found:
        return None
    main, extra = found.groups()
    return f"{main}+{extra}" if extra else main


def bedroom_count(bedrooms: str | None) -> int | None:
    """The main bedrooms: "3+1" counts as 3 and a studio as 0."""
    if not bedrooms:
        return None
    return 0 if bedrooms == "Studio" else int(bedrooms.split("+")[0])


def parse_phone(value: Any) -> str | None:
    """Return the first phone number in international form, digits only.

    Malaysian numbers written as 012-000 0001 become 60120000001, which is what
    WhatsApp links need.
    """
    for candidate in re.findall(r"\+?[0-9][0-9 ().-]{6,}[0-9]", simplify(str(value or ""))):
        digits = re.sub(r"[^0-9]", "", candidate).removeprefix("00")
        if digits.startswith("1") and not candidate.startswith("+") and len(digits) in (9, 10):
            digits = "60" + digits
        # "+60 (0)12" has a 0 too many.
        digits = re.sub(r"^(600|0)", "60", digits)
        # Leave out a second number right behind the first. One digit too many
        # is something else, such as 1800-88-1234.
        if mobile := re.match("60" + MOBILE + "(?![0-9]$)", digits):
            return mobile[0]
        if 9 <= len(digits) <= 15:
            return digits
    return None


def whatsapp_link(phone: str | None) -> str | None:
    """Malaysian landlines and 1800 numbers have no WhatsApp, so only mobiles get a link."""
    if not phone or (phone.startswith("60") and not re.fullmatch("60" + MOBILE, phone)):
        return None
    return f"https://wa.me/{phone}"
