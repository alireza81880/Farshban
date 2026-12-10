"""اتصال SQLModel/SQLite؛ موتور تنبل است تا import بدون عارضهٔ جانبی بماند."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from farshban.config import get_settings


@lru_cache
def get_engine() -> Engine:
    url = get_settings().db_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args)


def init_db() -> None:
    """ساخت جدول‌ها؛ در PR-01 مدلی ثبت نشده و metadata خالی است."""
    SQLModel.metadata.create_all(get_engine())


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
