"""Connectorهای منبع داده: دمو (فعال) و live (stub با گیت مجوز)."""

from farshban.connectors.demo import DemoConnector
from farshban.connectors.live import LiveConnector

__all__ = ["DemoConnector", "LiveConnector"]
