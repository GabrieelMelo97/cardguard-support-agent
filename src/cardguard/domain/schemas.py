"""Strict Pydantic v2 Data Contracts for FinTech Card Operations."""

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field


class CardStatus(StrEnum):
    ACTIVE = "ACTIVE"
    TEMP_LOCKED = "TEMP_LOCKED"
    PERMANENTLY_BLOCKED = "PERMANENTLY_BLOCKED"


class TransactionStatus(StrEnum):
    POSTED = "POSTED"
    PENDING = "PENDING"
    DISPUTED = "DISPUTED"
    REVERSED = "REVERSED"


class RiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class DisputeReason(StrEnum):
    UNRECOGNIZED_CHARGE = "UNRECOGNIZED_CHARGE"
    DUPLICATE_CHARGE = "DUPLICATE_CHARGE"
    MERCHANT_CANCELLED_NO_REFUND = "MERCHANT_CANCELLED_NO_REFUND"
    GOODS_NOT_RECEIVED = "GOODS_NOT_RECEIVED"


class CustomerProfile(BaseModel):
    customer_id: str
    full_name: str
    segment: Literal["STANDARD", "GOLD", "BLACK"]
    credit_score: int = Field(ge=0, le=1000)
    monthly_income_brl: float = Field(ge=0.0)
    account_tenure_months: int = Field(ge=0)
    overdue_days: int = Field(default=0, ge=0)


class CardAccount(BaseModel):
    card_id: str
    customer_id: str
    last4: str = Field(min_length=4, max_length=4)
    brand: Literal["VISA", "MASTERCARD"]
    status: CardStatus
    credit_limit_brl: float = Field(ge=0.0)
    available_limit_brl: float = Field(ge=0.0)
    due_day: int = Field(ge=1, le=28)


class TransactionRecord(BaseModel):
    tx_id: str
    card_id: str
    customer_id: str
    merchant_name: str
    category: str
    amount_brl: float = Field(gt=0.0)
    tx_date: date
    status: TransactionStatus
    is_online: bool = False
    city: str = "São Paulo"
    fraud_flag_score: float = Field(default=0.05, ge=0.0, le=1.0)


class InvoiceSummary(BaseModel):
    invoice_id: str
    card_id: str
    customer_id: str
    reference_month: str = Field(pattern=r"^\d{4}-\d{2}$")
    total_amount_brl: float = Field(ge=0.0)
    minimum_payment_brl: float = Field(ge=0.0)
    due_date: date
    status: Literal["OPEN", "CLOSED", "PAID", "OVERDUE"]
    barcode_masked: str


class DisputeCase(BaseModel):
    dispute_id: str
    idempotency_key: str
    tx_id: str
    customer_id: str
    reason: DisputeReason
    amount_brl: float
    provisional_credit_brl: float
    status: Literal["OPENED", "UNDER_REVIEW", "RESOLVED"]
    created_at: datetime


class LimitIncreaseRequest(BaseModel):
    request_id: str
    idempotency_key: str
    card_id: str
    customer_id: str
    previous_limit_brl: float
    requested_limit_brl: float
    approved_limit_brl: float
    status: Literal["APPROVED", "REJECTED"]
    created_at: datetime


class HITLApprovalRequest(BaseModel):
    approval_id: str
    thread_id: str
    customer_id: str
    tool_name: str
    risk_level: RiskLevel
    idempotency_key: str
    payload: dict[str, Any]
    summary_pt: str
    status: Literal["PENDING", "APPROVED", "REJECTED"] = "PENDING"
    reviewer_note: str | None = None
    created_at: datetime
    resolved_at: datetime | None = None


class PolicyEvaluationResult(BaseModel):
    eligible: bool
    reason_code: str
    explanation: str
    provisional_credit_brl: float = 0.0
    max_approved_limit_brl: float | None = None
    requires_hitl: bool = True
