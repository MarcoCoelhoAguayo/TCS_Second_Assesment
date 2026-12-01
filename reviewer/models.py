from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")
    employee: str = Field(min_length=1, max_length=150)
    submitted_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    expense_date: date
    category: str = Field(min_length=1, max_length=80)
    vendor: str = Field(min_length=1, max_length=200)
    amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    receipt: Literal["attached", "missing"]
    pre_approval: str | None = Field(default=None, max_length=100)
    description: str = Field(min_length=1, max_length=12000)

    @field_validator("amount")
    @classmethod
    def finite(cls, value):
        if not value.is_finite():
            raise ValueError("Amount must be finite")
        return value

    @model_validator(mode="after")
    def dates(self):
        if self.expense_date > self.submitted_at.date():
            raise ValueError("Expense date cannot be after the submission date")
        return self


class Facts(BaseModel):
    """Semantic extraction only. Null means unknown; never invent a number."""
    model_config = ConfigDict(extra="forbid")
    kind: Literal["meal", "entertainment", "hotel", "per_diem", "ground_transport",
                  "parking", "flight", "equipment", "software", "prohibited", "unknown"]
    evidence: str = Field(min_length=1, max_length=2000)
    # Each populated fact needs its own verbatim source fragment, checked before use.
    sources: dict[str, str] = Field(default_factory=dict)
    attendees: int | None = Field(default=None, ge=1, le=1000)
    attendees_documented: bool | None = None
    business_purpose: bool | None = None
    alcohol_present: bool | None = None
    alcohol_amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    nights: int | None = Field(default=None, ge=1, le=366)
    nightly_amounts: list[Decimal] | None = None
    city: str | None = Field(default=None, max_length=100)
    days: int | None = Field(default=None, ge=1, le=366)
    overnight: bool | None = None
    separate_meal_amount: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    flight_class: Literal["economy", "business", "other"] | None = None
    flight_hours: Decimal | None = Field(default=None, gt=0, le=100)

    def check_sources(self, claim: Claim):
        if self.evidence not in claim.description:
            raise ValueError("evidence must be copied verbatim from the claim description")
        for key, value in self.model_dump(exclude={"kind", "evidence", "sources"}).items():
            if value is not None:
                source = self.sources.get(key, "")
                if not source or source not in claim.description:
                    raise ValueError(f"Provide a verbatim sources.{key} quote from the description")
