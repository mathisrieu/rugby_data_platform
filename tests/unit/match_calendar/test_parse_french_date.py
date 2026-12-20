from datetime import datetime

import pytest

from src.match_calendar.bronze_to_silver.transform_calendar import (
    FRENCH_MONTHS,
    parse_french_date,
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("samedi 5 septembre 2026", datetime(2026, 9, 5)),
        ("dimanche 1er mars 2027", datetime(2027, 3, 1)),
        ("Samedi 13 Février 2027", datetime(2027, 2, 13)),
        ("  vendredi 15 août 2026 ", datetime(2026, 8, 15)),
        ("samedi 26 décembre 2026", datetime(2026, 12, 26)),
    ],
)
def test_parse_french_date(text, expected):
    assert parse_french_date(text) == expected


def test_all_twelve_months_are_known():
    assert sorted(FRENCH_MONTHS.values()) == list(range(1, 13))


@pytest.mark.parametrize("text", ["samedi 5 sept 2026", "5 septembre 2026", ""])
def test_parse_french_date_rejects_unexpected_format(text):
    with pytest.raises(ValueError):
        parse_french_date(text)
