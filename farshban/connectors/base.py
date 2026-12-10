"""قرارداد مشترک connectorهای منبع داده."""

from __future__ import annotations

from typing import Any, Protocol


class Connector(Protocol):
    """منبع داده باید بتواند یک دیتاست را به شکل دیکشنری بدهد."""

    name: str

    def read(self, dataset: str) -> dict[str, Any]: ...
