"""تاریخ جلالی سبک، بدون وابستگی خارجی، برای محاسبهٔ قطعی موعد.

طول ماه‌ها: شش ماه اول ۳۱ روز، پنج ماه بعد ۳۰ روز و اسفند ۲۹ یا ۳۰ روز.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import total_ordering

MONTH_LENGTHS: tuple[int, ...] = (31, 31, 31, 31, 31, 31, 30, 30, 30, 30, 30, 29)


def is_leap_year(year: int) -> bool:
    """چرخهٔ ۳۳سالهٔ رایج تقویم جلالی."""
    return year % 33 in {1, 5, 9, 13, 17, 22, 26, 30}


def days_in_month(year: int, month: int) -> int:
    if month == 12 and is_leap_year(year):
        return 30
    return MONTH_LENGTHS[month - 1]


@total_ordering
@dataclass(frozen=True)
class JalaliDate:
    year: int
    month: int
    day: int

    def __post_init__(self) -> None:
        if not 1 <= self.month <= 12:
            raise ValueError(f"ماه نامعتبر: {self.month}")
        limit = days_in_month(self.year, self.month)
        if not 1 <= self.day <= limit:
            raise ValueError(f"روز نامعتبر: {self.day} برای {self.year}-{self.month:02d}")

    @classmethod
    def parse(cls, text: str) -> JalaliDate:
        """پذیرش «۱۴۰۵-۰۹-۱۸»، «1405/09/18» یا «1405-9-18» (ارقام لاتین)."""
        normalized = text.strip().replace("/", "-").replace("٫", "-")
        parts = normalized.split("-")
        if len(parts) != 3:
            raise ValueError(f"قالب تاریخ نامعتبر: {text!r}")
        try:
            year, month, day = (int(part) for part in parts)
        except ValueError as exc:
            raise ValueError(f"قالب تاریخ نامعتبر: {text!r}") from exc
        return cls(year, month, day)

    def _key(self) -> tuple[int, int, int]:
        return (self.year, self.month, self.day)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, JalaliDate):
            return NotImplemented
        return self._key() < other._key()

    def __str__(self) -> str:
        return f"{self.year:04d}-{self.month:02d}-{self.day:02d}"

    def add_days(self, days: int) -> JalaliDate:
        """افزودن روز با پیمایش تقویم؛ برای بازه‌های کوچک دمو کافی و شفاف است."""
        year, month, day = self.year, self.month, self.day
        step = 1 if days >= 0 else -1
        for _ in range(abs(days)):
            day += step
            if day > days_in_month(year, month):
                day = 1
                month += 1
                if month > 12:
                    month = 1
                    year += 1
            elif day < 1:
                month -= 1
                if month < 1:
                    month = 12
                    year -= 1
                day = days_in_month(year, month)
        return JalaliDate(year, month, day)
