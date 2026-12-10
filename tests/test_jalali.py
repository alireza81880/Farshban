"""تست‌های تقویم جلالی: مرز ماه، سال و کبیسه."""

from __future__ import annotations

import pytest

from farshban.jalali import JalaliDate, days_in_month, is_leap_year


def test_parse_and_format():
    date = JalaliDate.parse("1405/9/18")
    assert date == JalaliDate(1405, 9, 18)
    assert str(date) == "1405-09-18"


def test_add_days_stays_in_month():
    assert str(JalaliDate.parse("1405-09-18").add_days(7)) == "1405-09-25"


def test_add_days_crosses_azar_to_dey():
    # آذر و دی هر دو ۳۰ روز دارند.
    assert str(JalaliDate.parse("1405-09-25").add_days(19)) == "1405-10-14"


def test_add_days_crosses_shahrivar_with_31_days():
    assert str(JalaliDate.parse("1405-06-31").add_days(1)) == "1405-07-01"


def test_add_days_crosses_leap_year():
    assert is_leap_year(1403)
    assert days_in_month(1403, 12) == 30
    assert str(JalaliDate.parse("1403-12-30").add_days(1)) == "1404-01-01"


def test_add_negative_days():
    assert str(JalaliDate.parse("1405-10-01").add_days(-1)) == "1405-09-30"


def test_ordering():
    assert JalaliDate.parse("1405-09-18") < JalaliDate.parse("1405-09-25")
    assert max(JalaliDate.parse("1405-09-25"), JalaliDate.parse("1405-09-21")) == JalaliDate.parse(
        "1405-09-25"
    )


def test_invalid_date_rejected():
    with pytest.raises(ValueError):
        JalaliDate.parse("1405-09-31")  # آذر ۳۰ روز دارد
