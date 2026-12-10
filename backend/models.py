"""نماذج SQLAlchemy (جداول قاعدة البيانات)."""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    hashed_password: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class Category(Base):
    __tablename__ = "categories"
    __table_args__ = (
        UniqueConstraint("user_id", "name", "type", name="uq_category_user_name_type"),
        # مطلوب ليشير إليه المفتاح الأجنبي المركب في جدول العمليات
        UniqueConstraint("id", "user_id", name="uq_category_id_user"),
        CheckConstraint("type IN ('expense', 'income')", name="ck_category_type"),
        CheckConstraint(
            "monthly_limit IS NULL OR monthly_limit > 0", name="ck_category_limit_positive"
        ),
        CheckConstraint(
            "type = 'expense' OR monthly_limit IS NULL", name="ck_category_income_no_limit"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(60))
    type: Mapped[str] = mapped_column(String(10))
    monthly_limit: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        # يمنع على مستوى قاعدة البيانات ربط عملية بتصنيف يملكه مستخدم آخر
        ForeignKeyConstraint(
            ["category_id", "user_id"],
            ["categories.id", "categories.user_id"],
            name="fk_transaction_category_owner",
        ),
        CheckConstraint("amount > 0", name="ck_transaction_amount_positive"),
        Index("ix_transactions_user_date", "user_id", "occurred_at"),
        Index("ix_transactions_category", "category_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    category_id: Mapped[int] = mapped_column()
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    note: Mapped[str | None] = mapped_column(String(255))
    occurred_at: Mapped[date] = mapped_column(Date)

    category: Mapped[Category] = relationship(
        lazy="joined",
        primaryjoin="Transaction.category_id == Category.id",
        foreign_keys=[category_id],
    )
