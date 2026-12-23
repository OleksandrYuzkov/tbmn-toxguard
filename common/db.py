"""Спільна база даних API та оракула (PostgreSQL, у тестах SQLite)."""
import os
import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, BigInteger, DateTime, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now():
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class PostRecord(Base):
    __tablename__ = "posts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    ref: Mapped[str] = mapped_column(String(66), unique=True, index=True)
    author: Mapped[str] = mapped_column(String(42), index=True)
    text: Mapped[str] = mapped_column(Text)
    salt: Mapped[str] = mapped_column(String(66))
    content_hash: Mapped[str] = mapped_column(String(66))
    post_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class OracleLog(Base):
    __tablename__ = "oracle_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    post_id: Mapped[int] = mapped_column(BigInteger, index=True)
    action: Mapped[str] = mapped_column(String(20))
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Processed(Base):
    __tablename__ = "oracle_processed"
    post_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    status: Mapped[str] = mapped_column(String(20))
    tx_hash: Mapped[str | None] = mapped_column(String(66), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, onupdate=now)


class Cursor(Base):
    __tablename__ = "cursors"
    name: Mapped[str] = mapped_column(String(40), primary_key=True)
    block: Mapped[int] = mapped_column(BigInteger)


class Explanation(Base):
    __tablename__ = "explanations"
    content_hash: Mapped[str] = mapped_column(String(66), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


def make_engine(url=None):
    url = url or os.getenv("DATABASE_URL", "sqlite:///./toxguard.db")
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    eng = create_engine(url, **kw)
    Base.metadata.create_all(eng)
    return eng


def session_factory(engine):
    return sessionmaker(engine, expire_on_commit=False)


def journal(session, post_id, action, tx_hash=None, **detail):
    session.add(OracleLog(post_id=post_id, action=action, tx_hash=tx_hash, detail=detail))
    session.commit()


def get_cursor(session, name, default):
    row = session.get(Cursor, name)
    return row.block if row else default


def set_cursor(session, name, block):
    row = session.get(Cursor, name)
    if row:
        row.block = block
    else:
        session.add(Cursor(name=name, block=block))
    session.commit()


def find_by_ref(session, ref):
    return session.scalar(select(PostRecord).where(PostRecord.ref == ref.lower()))
