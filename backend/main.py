"""نقاط نهاية REST API لمنصة متابعة المصاريف والميزانيات."""

import os
from contextlib import asynccontextmanager
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Path, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import schemas
from auth import (
    DUMMY_HASH,
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from database import Base, SessionLocal, engine, get_db, wait_for_database
from models import Category, Transaction, User
from seed import add_default_categories, seed_demo_data

APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "Asia/Riyadh"))
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "http://localhost:8080").split(",")
    if origin.strip()
]
ZERO = Decimal("0")

DbDep = Annotated[Session, Depends(get_db)]
UserDep = Annotated[User, Depends(get_current_user)]
IdPath = Annotated[int, Path(gt=0, le=2_147_483_647)]


def today() -> date:
    return datetime.now(APP_TIMEZONE).date()


@asynccontextmanager
async def lifespan(_: FastAPI):
    wait_for_database()
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        seed_demo_data(db, today())
    yield


app = FastAPI(
    title="Smart Expense & Budget Tracker API",
    version="1.0.0",
    lifespan=lifespan,
    root_path=os.getenv("ROOT_PATH", ""),
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health", tags=["system"])
def health(db: DbDep) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ok"}


# ---------------------------------------------------------------- المصادقة
def token_response(user: User) -> schemas.TokenOut:
    return schemas.TokenOut(
        access_token=create_access_token(user.id), user=schemas.UserOut.model_validate(user)
    )


@app.post("/auth/register", response_model=schemas.TokenOut, status_code=201, tags=["auth"])
def register(payload: schemas.UserRegister, db: DbDep):
    user = User(
        name=payload.name, email=payload.email, hashed_password=hash_password(payload.password)
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "البريد الإلكتروني مسجل مسبقاً")
    add_default_categories(db, user)
    db.commit()
    db.refresh(user)
    return token_response(user)


@app.post("/auth/login", response_model=schemas.TokenOut, tags=["auth"])
def login(payload: schemas.UserLogin, db: DbDep):
    user = db.scalar(select(User).where(User.email == payload.email))
    valid = verify_password(payload.password, user.hashed_password if user else DUMMY_HASH)
    if user is None or not valid:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED, "البريد الإلكتروني أو كلمة المرور غير صحيحة"
        )
    return token_response(user)


@app.get("/auth/me", response_model=schemas.UserOut, tags=["auth"])
def me(user: UserDep):
    return user


# --------------------------------------------------------------- التصنيفات
def owned_category(db: Session, user: User, category_id: int) -> Category:
    category = db.scalar(
        select(Category).where(Category.id == category_id, Category.user_id == user.id)
    )
    if category is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "التصنيف غير موجود")
    return category


def has_transactions(db: Session, category_id: int) -> bool:
    query = select(Transaction.id).where(Transaction.category_id == category_id).limit(1)
    return db.scalar(query) is not None


def commit_or_conflict(db: Session, message: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, message)


@app.get("/categories", response_model=list[schemas.CategoryOut], tags=["categories"])
def list_categories(user: UserDep, db: DbDep, type: schemas.EntryType | None = None):
    query = select(Category).where(Category.user_id == user.id)
    if type:
        query = query.where(Category.type == type)
    return db.scalars(query.order_by(Category.type, Category.name)).all()


@app.post(
    "/categories", response_model=schemas.CategoryOut, status_code=201, tags=["categories"]
)
def create_category(payload: schemas.CategoryIn, user: UserDep, db: DbDep):
    category = Category(user_id=user.id, **payload.model_dump())
    db.add(category)
    commit_or_conflict(db, "يوجد تصنيف بنفس الاسم والنوع")
    return category


@app.put("/categories/{category_id}", response_model=schemas.CategoryOut, tags=["categories"])
def update_category(category_id: IdPath, payload: schemas.CategoryIn, user: UserDep, db: DbDep):
    category = owned_category(db, user, category_id)
    if payload.type != category.type and has_transactions(db, category.id):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "لا يمكن تغيير نوع تصنيف مرتبط بعمليات"
        )
    category.name = payload.name
    category.type = payload.type
    category.monthly_limit = payload.monthly_limit
    commit_or_conflict(db, "يوجد تصنيف بنفس الاسم والنوع")
    return category


@app.delete("/categories/{category_id}", status_code=204, tags=["categories"])
def delete_category(category_id: IdPath, user: UserDep, db: DbDep):
    category = owned_category(db, user, category_id)
    message = "لا يمكن حذف تصنيف مرتبط بعمليات، احذف عملياته أو انقلها أولاً"
    if has_transactions(db, category.id):
        raise HTTPException(status.HTTP_409_CONFLICT, message)
    db.delete(category)
    commit_or_conflict(db, message)
    return Response(status_code=204)


# ---------------------------------------------------------------- العمليات
def owned_transaction(db: Session, user: User, transaction_id: int) -> Transaction:
    transaction = db.scalar(
        select(Transaction).where(
            Transaction.id == transaction_id, Transaction.user_id == user.id
        )
    )
    if transaction is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "العملية غير موجودة")
    return transaction


@app.get("/transactions", response_model=schemas.TransactionPage, tags=["transactions"])
def list_transactions(
    user: UserDep,
    db: DbDep,
    date_from: date | None = None,
    date_to: date | None = None,
    category_id: Annotated[int | None, Query(gt=0, le=2_147_483_647)] = None,
    type: schemas.EntryType | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "تاريخ البداية يجب ألا يتجاوز تاريخ النهاية")

    filters = [Transaction.user_id == user.id]
    if date_from:
        filters.append(Transaction.occurred_at >= date_from)
    if date_to:
        filters.append(Transaction.occurred_at <= date_to)
    if category_id:
        filters.append(Transaction.category_id == category_id)
    if type:
        filters.append(
            Transaction.category_id.in_(
                select(Category.id).where(Category.user_id == user.id, Category.type == type)
            )
        )

    items = db.scalars(
        select(Transaction)
        .where(*filters)
        .order_by(Transaction.occurred_at.desc(), Transaction.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()

    # الإجماليات تشمل كل النتائج المطابقة وليس الصفحة الحالية فقط
    grouped = db.execute(
        select(Category.type, func.count(Transaction.id), func.sum(Transaction.amount))
        .join(Category, Category.id == Transaction.category_id)
        .where(*filters)
        .group_by(Category.type)
    ).all()
    totals = {kind: amount for kind, _, amount in grouped}

    return {
        "items": items,
        "total": sum(count for _, count, _ in grouped),
        "income_total": totals.get("income", ZERO),
        "expense_total": totals.get("expense", ZERO),
    }


@app.get(
    "/transactions/{transaction_id}",
    response_model=schemas.TransactionOut,
    tags=["transactions"],
)
def get_transaction(transaction_id: IdPath, user: UserDep, db: DbDep):
    return owned_transaction(db, user, transaction_id)


@app.post(
    "/transactions",
    response_model=schemas.TransactionOut,
    status_code=201,
    tags=["transactions"],
)
def create_transaction(payload: schemas.TransactionIn, user: UserDep, db: DbDep):
    category = owned_category(db, user, payload.category_id)
    transaction = Transaction(user_id=user.id, **payload.model_dump())
    transaction.category = category
    db.add(transaction)
    commit_or_conflict(db, "تعذر حفظ العملية، ربما حُذف التصنيف")
    return transaction


@app.put(
    "/transactions/{transaction_id}",
    response_model=schemas.TransactionOut,
    tags=["transactions"],
)
def update_transaction(
    transaction_id: IdPath, payload: schemas.TransactionIn, user: UserDep, db: DbDep
):
    transaction = owned_transaction(db, user, transaction_id)
    category = owned_category(db, user, payload.category_id)
    for field, value in payload.model_dump().items():
        setattr(transaction, field, value)
    transaction.category = category
    commit_or_conflict(db, "تعذر حفظ العملية، ربما حُذف التصنيف")
    return transaction


@app.delete("/transactions/{transaction_id}", status_code=204, tags=["transactions"])
def delete_transaction(transaction_id: IdPath, user: UserDep, db: DbDep):
    db.delete(owned_transaction(db, user, transaction_id))
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------- التقارير
def budget_status(spent: Decimal, limit: Decimal | None) -> tuple[float | None, str]:
    """warning فوق 80%، و exceeded فوق 100% (المقارنة بـ Decimal قبل التقريب)."""
    if limit is None:
        return None, "no_limit"
    ratio = spent * 100 / limit
    percentage = float(ratio.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    if spent > limit:
        return percentage, "exceeded"
    if spent * 100 > limit * 80:
        return percentage, "warning"
    return percentage, "ok"


@app.get("/analytics/summary", response_model=schemas.MonthlySummary, tags=["analytics"])
def monthly_summary(
    user: UserDep,
    db: DbDep,
    month: Annotated[
        str | None,
        Query(pattern=r"^(20\d{2}|2100)-(0[1-9]|1[0-2])$", description="YYYY-MM"),
    ] = None,
):
    month = month or today().strftime("%Y-%m")
    start = date.fromisoformat(f"{month}-01")
    end = date(start.year + start.month // 12, start.month % 12 + 1, 1)

    spent_by_category = dict(
        db.execute(
            select(Transaction.category_id, func.sum(Transaction.amount))
            .where(
                Transaction.user_id == user.id,
                Transaction.occurred_at >= start,
                Transaction.occurred_at < end,
            )
            .group_by(Transaction.category_id)
        ).all()
    )
    categories = db.scalars(
        select(Category).where(Category.user_id == user.id).order_by(Category.name)
    ).all()

    income = expense = ZERO
    usage = []
    for category in categories:
        amount = spent_by_category.get(category.id, ZERO)
        if category.type == "income":
            income += amount
            continue
        expense += amount
        percentage, alert = budget_status(amount, category.monthly_limit)
        usage.append(
            schemas.CategoryUsage(
                category_id=category.id,
                name=category.name,
                spent=amount,
                monthly_limit=category.monthly_limit,
                percentage=percentage,
                status=alert,
            )
        )
    usage.sort(key=lambda item: (item.percentage or -1, item.spent), reverse=True)

    return schemas.MonthlySummary(
        month=month,
        total_income=income,
        total_expense=expense,
        balance=income - expense,
        categories=usage,
    )
