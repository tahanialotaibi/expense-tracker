"""مخططات Pydantic للتحقق من المدخلات وتشكيل المخرجات."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    PlainSerializer,
    StringConstraints,
    field_validator,
    model_validator,
)

EntryType = Literal["expense", "income"]
AlertStatus = Literal["ok", "warning", "exceeded", "no_limit"]

# نخزن ونحسب بـ Decimal لتفادي أخطاء الفاصلة العائمة، ونرسل أرقاماً في JSON
Money = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
PositiveAmount = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class StrictInput(BaseModel):
    """أساس المدخلات: يرفض الحقول غير المعروفة."""

    model_config = ConfigDict(extra="forbid")


# ---------- المصادقة ----------
class UserRegister(StrictInput):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("password")
    @classmethod
    def password_bytes(cls, value: str) -> str:
        # bcrypt يقبل 72 بايت كحد أقصى، والحرف العربي يشغل بايتين
        if len(value.encode("utf-8")) > 72:
            raise ValueError("كلمة المرور أطول من المسموح (72 بايت)")
        return value


class UserLogin(StrictInput):
    email: EmailStr
    password: str = Field(min_length=1, max_length=72)

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: str
    created_at: datetime


class TokenOut(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user: UserOut


# ---------- التصنيفات ----------
class CategoryIn(StrictInput):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    type: EntryType
    monthly_limit: PositiveAmount | None = None

    @model_validator(mode="after")
    def income_has_no_limit(self) -> "CategoryIn":
        if self.type == "income" and self.monthly_limit is not None:
            raise ValueError("السقف الشهري متاح لتصنيفات المصاريف فقط")
        return self


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    type: EntryType
    monthly_limit: Money | None


# ---------- العمليات ----------
class TransactionIn(StrictInput):
    category_id: int = Field(gt=0, le=2_147_483_647)
    amount: PositiveAmount
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)] | None = None
    occurred_at: date

    @field_validator("note")
    @classmethod
    def empty_note_is_null(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("occurred_at")
    @classmethod
    def reasonable_date(cls, value: date) -> date:
        if not 2000 <= value.year <= 2100:
            raise ValueError("التاريخ يجب أن يكون بين عامي 2000 و 2100")
        return value


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category_id: int
    amount: Money
    note: str | None
    occurred_at: date
    category: CategoryOut


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int
    income_total: Money
    expense_total: Money


# ---------- التقارير ----------
class CategoryUsage(BaseModel):
    category_id: int
    name: str
    spent: Money
    monthly_limit: Money | None
    percentage: float | None
    status: AlertStatus


class MonthlySummary(BaseModel):
    month: str
    total_income: Money
    total_expense: Money
    balance: Money
    categories: list[CategoryUsage]
