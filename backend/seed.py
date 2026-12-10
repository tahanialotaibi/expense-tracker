"""التصنيفات الافتراضية والبيانات التجريبية."""

import os
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from auth import hash_password
from models import Category, Transaction, User

DEMO_EMAIL = "demo@example.com"
DEMO_PASSWORD = "Demo@12345"

# (الاسم، النوع، السقف الشهري)
DEFAULT_CATEGORIES = [
    ("الطعام", "expense", Decimal("1500")),
    ("المواصلات", "expense", Decimal("600")),
    ("الفواتير", "expense", Decimal("900")),
    ("الترفيه", "expense", Decimal("500")),
    ("الصحة", "expense", None),
    ("الراتب", "income", None),
    ("دخل إضافي", "income", None),
]


def add_default_categories(db: Session, user: User) -> dict[str, Category]:
    categories = {
        name: Category(user_id=user.id, name=name, type=kind, monthly_limit=limit)
        for name, kind, limit in DEFAULT_CATEGORIES
    }
    db.add_all(categories.values())
    db.flush()
    return categories


def seed_demo_data(db: Session, today: date) -> None:
    """يضيف مستخدماً تجريبياً فقط إذا كانت قاعدة البيانات فارغة."""
    if os.getenv("SEED_DEMO", "true").lower() != "true":
        return
    if db.scalar(select(func.count(User.id))):
        return

    user = User(
        name="مستخدم تجريبي", email=DEMO_EMAIL, hashed_password=hash_password(DEMO_PASSWORD)
    )
    db.add(user)
    db.flush()
    categories = add_default_categories(db, user)

    first = today.replace(day=1)
    previous = (first - timedelta(days=1)).replace(day=1)

    # (التصنيف، المبلغ، يوم الشهر، الملاحظة)
    rows = [
        ("الراتب", "9000", 1, "راتب الشهر"),
        ("دخل إضافي", "750", 5, "عمل حر"),
        ("الطعام", "420.50", 2, "مقاضي الأسبوع"),
        ("الطعام", "310", 6, "مطاعم"),
        ("الطعام", "560", 9, "مقاضي"),
        ("المواصلات", "180", 3, "وقود"),
        ("المواصلات", "95", 8, "سيارة أجرة"),
        ("الفواتير", "650", 4, "كهرباء"),
        ("الفواتير", "345", 7, "إنترنت وجوال"),
        ("الترفيه", "120", 5, "سينما"),
        ("الصحة", "230", 6, "صيدلية"),
    ]
    for month_start in (previous, first):
        for name, amount, day, note in rows:
            # لا نسجل عمليات بتواريخ مستقبلية في الشهر الحالي
            if month_start == first:
                day = min(day, today.day)
            db.add(
                Transaction(
                    user_id=user.id,
                    category_id=categories[name].id,
                    amount=Decimal(amount),
                    note=note,
                    occurred_at=month_start.replace(day=day),
                )
            )
    db.commit()
