"""One property as read from a post, with messy values cleaned up.

The field types and descriptions are also the schema sent to Gemini. The
validators accept what a model may still get wrong, such as "RM 455k" for a
price or "N/A" for a missing name, so that one odd value never loses a listing.
"""

import re
from typing import Any, Literal, get_args

from pydantic import BaseModel, Field, field_validator

PropertyType = Literal[
    "Terrace house", "Semi-D", "Bungalow", "Townhouse", "Cluster house",
    "Flat", "Apartment", "Condominium", "Serviced residence", "Studio", "SOHO",
    "Room", "Shop", "Office", "Factory or warehouse", "Hotel", "Land", "Other",
]  # fmt: skip
Tenure = Literal["Freehold", "Leasehold"]
LandTitle = Literal["Bumi lot", "Non-Bumi lot", "Malay reserve"]

EMPTY = {"", "n/a", "na", "nil", "none", "null", "unknown", "not given", "not stated", "-"}
KINDS = {
    "sale": "sale", "sell": "sale", "for sale": "sale", "wts": "sale", "jual": "sale",
    "rent": "rent", "let": "rent", "for rent": "rent", "wtl": "rent", "sewa": "rent",
}  # fmt: skip
MULTIPLIERS = {"k": 1_000, "ribu": 1_000, "m": 1_000_000, "mil": 1_000_000, "million": 1_000_000, "juta": 1_000_000}
NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)(?:\s*(k|ribu|million|mil|m|juta)\b)?", re.IGNORECASE)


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
        return str(value).strip().lower() not in {"false", "no", "0", "unavailable", "sold", "rented", "taken"}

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

    @field_validator("price", "bathrooms", "built_up_sqft", "land_sqft", mode="before")
    @classmethod
    def _whole(cls, value: Any) -> int | None:
        number = parse_number(value)
        return round(number) or None if number else None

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
    """Read 455000, "RM 455k", "1.2 mil" or "1,100 sqft". Zero means "not given"."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    found = NUMBER.search(str(value))
    if not found:
        return None
    digits, unit = found.groups()
    number = float(digits.replace(",", "")) * MULTIPLIERS.get((unit or "").lower(), 1)
    return number or None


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
    for candidate in re.findall(r"\+?\d[\d\s().-]{6,}\d", str(value or "")):
        digits = re.sub(r"\D", "", candidate).removeprefix("00")
        if digits.startswith("0"):
            digits = "6" + digits
        elif digits.startswith("1") and not candidate.startswith("+") and len(digits) in (9, 10):
            digits = "60" + digits
        if 9 <= len(digits) <= 15:
            return digits
    return None


def whatsapp_link(phone: str | None) -> str | None:
    """Malaysian landlines have no WhatsApp, so only mobiles get a link."""
    if not phone or (phone.startswith("60") and not phone.startswith("601")):
        return None
    return f"https://wa.me/{phone}"
