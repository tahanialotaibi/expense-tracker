"""إعداد الاتصال بقاعدة البيانات."""

import os
import time
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://expense:expense@localhost:5432/expense_tracker",
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    """جلسة قاعدة بيانات لكل طلب."""
    with SessionLocal() as session:
        yield session


def wait_for_database(retries: int = 30, delay: float = 1.0) -> None:
    """ينتظر جاهزية PostgreSQL عند بدء التشغيل."""
    for attempt in range(1, retries + 1):
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return
        except OperationalError:
            if attempt == retries:
                raise
            time.sleep(delay)
