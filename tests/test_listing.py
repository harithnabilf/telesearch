import pytest
from conftest import make_listing

from telesearch.listing import Listing, bedroom_count, parse_bedrooms, parse_number, parse_phone, whatsapp_link


@pytest.mark.parametrize(
    "value, expected",
    [
        (455000, 455000),
        ("RM 455k", 455000),
        ("RM1.2 mil", 1200000),
        ("1.65 juta", 1650000),
        ("RM1,800/month", 1800),
        ("1100sqft", 1100),
        ("RM 1.2mill nego", 1200000),
        ("RM 1 200 000", 1200000),
        ("RM 1.300.000", None),
        ("RM 455.000", None),
        ("RM400k - RM450k", None),
        ("RM500 psf", None),
        ("1 acre", None),
        ("100 sqm", None),
        ("5 mins walk", None),
        (10**400, None),
        (float("inf"), None),
        (float("nan"), None),
        ("9" * 400, None),
        (-5, None),
        (0, None),
        ("0", None),
        ("N/A", None),
        ("null", None),
        (None, None),
        (True, None),
    ],
)
def test_parse_number(value, expected):
    assert parse_number(value) == expected


@pytest.mark.parametrize(
    "value, text, count",
    [
        ("3+1", "3+1", 3),
        ("4 + 1 (maid)", "4+1", 4),
        (3, "3", 3),
        ("3.0", "3", 3),
        ("10 rooms", "10", 10),
        ("studio unit", "Studio", 0),
        (0, None, None),
        ("null", None, None),
        (None, None, None),
    ],
)
def test_bedrooms(value, text, count):
    assert parse_bedrooms(value) == text
    assert bedroom_count(text) == count


@pytest.mark.parametrize(
    "value, expected",
    [
        ("012-000 0001", "60120000001"),
        ("0120000001", "60120000001"),
        ("+60 12-000 0001", "60120000001"),
        ("60120000001", "60120000001"),
        ("120000001", "60120000001"),
        ("https://wa.me/60120000001", "60120000001"),
        ("012-000 0001 / 012-000 0002", "60120000001"),
        ("+65 8000 0001", "6580000001"),
        ("0060120000001", "60120000001"),
        ("011-0000 0001", "601100000001"),
        ("+60 (0)12-000 0001", "60120000001"),
        ("+60 012-000 0001", "60120000001"),
        ("60012-0000001", "60120000001"),
        ("012\u2013000 0001", "60120000001"),  # en dash
        ("012\u2011000\u00a00001", "60120000001"),  # non-breaking dash and space
        ("０１２－０００ ０００１", "60120000001"),
        ("𝟎𝟏𝟐-𝟎𝟎𝟎 𝟎𝟎𝟎𝟏", "60120000001"),
        ("012-000 0001 012-000 0002", "60120000001"),
        ("012-000 0001\n012-000 0002", "60120000001"),
        ("03-5550 0000", "60355500000"),
        ("PM me", None),
        ("12345", None),
        (None, None),
    ],
)
def test_parse_phone(value, expected):
    assert parse_phone(value) == expected


def test_whatsapp_link_only_for_mobiles():
    assert whatsapp_link("60120000001") == "https://wa.me/60120000001"
    assert whatsapp_link("60355500000") is None
    assert whatsapp_link(parse_phone("1800-88-1234")) is None
    assert whatsapp_link("6580000001") == "https://wa.me/6580000001"
    assert whatsapp_link(None) is None


def test_one_odd_value_does_not_lose_the_listing():
    listing = Listing.model_validate(
        {
            "kind": "WTS",
            "available": "Unavailable",
            "property_type": "Castle",
            "location": "  RESIDENSI CONTOH, SEKSYEN 7 ",
            "price": "RM 455k nego",
            "bedrooms": "3+1",
            "bathrooms": "2 bath",
            "tenure": "LEASEHOLD 99 years",
            "land_title": "Non Bumi Lot",
            "contact_name": "null",
            "surprise": 1,
        }
    )
    assert listing.kind == "sale"
    assert listing.available is False
    assert listing.property_type == "Other"
    assert listing.location == "Residensi Contoh, Seksyen 7"
    assert (listing.price, listing.bedrooms, listing.bathrooms) == (455000, "3+1", 2)
    assert (listing.tenure, listing.land_title) == ("Leasehold", "Non-Bumi lot")
    assert listing.contact_name is None


def test_capitals_are_calmed_except_in_short_names():
    listing = make_listing(location="KONDOMINIUM CUBA, USJ 1, SHAH ALAM", contact_name="AINA DEMO")
    assert listing.location == "Kondominium Cuba, USJ 1, Shah Alam"
    assert listing.contact_name == "Aina Demo"


def test_defaults():
    listing = make_listing(price=None, tenure="N/A", land_title="freehold")
    assert listing.available is True
    assert listing.price is listing.tenure is listing.land_title is None


def test_sizes_given_as_two_sides():
    assert make_listing(land_sqft="22x75").land_sqft == 1650
    assert make_listing(land_sqft="22' x 75'").land_sqft == 1650
    assert make_listing(built_up_sqft="1,100 sq ft").built_up_sqft == 1100


@pytest.mark.parametrize(
    "value, expected",
    [("Sold out", False), ("not available", False), (False, False), ("rented", False), ("yes", True), (None, True)],
)
def test_available(value, expected):
    assert make_listing(available=value).available is expected
