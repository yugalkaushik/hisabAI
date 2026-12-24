"""Database tables (system design section 6).

All money is integer rupees. All timestamps are timezone aware in Asia/Kolkata and are
stored as fixed-width ISO strings, so they sort correctly in SQLite.

JSON list columns (aliases, upi_names, options): assign a new list when you change them,
in-place mutation is not tracked.
"""

from datetime import date, datetime
from enum import Enum
from typing import Any, Optional

from sqlalchemy import JSON, String
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel

from app.clock import IST, now_ist


class ISTDateTime(TypeDecorator):
    """Stores aware datetimes as '2026-12-18T18:30:00.000000+05:30', returns aware IST datetimes."""

    impl = String(40)
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect: Any) -> Optional[str]:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=IST)
        return value.astimezone(IST).isoformat(timespec="microseconds")

    def process_result_value(self, value: Optional[str], dialect: Any) -> Optional[datetime]:
        if value is None:
            return None
        return datetime.fromisoformat(value).astimezone(IST)


# ---------- Enums ----------


class EntryKind(str, Enum):
    UDHAAR = "UDHAAR"
    PAYMENT = "PAYMENT"
    ADJUST = "ADJUST"


class EntrySource(str, Enum):
    PHOTO = "PHOTO"
    VOICE = "VOICE"
    MANUAL = "MANUAL"
    QR = "QR"
    PAY_LINK = "PAY_LINK"
    DEMO_LINK = "DEMO_LINK"


class EntryStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class ScanKind(str, Enum):
    KHATA = "KHATA"
    BILL = "BILL"


class ScanStatus(str, Enum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"
    CONFIRMED = "CONFIRMED"


class PayableStatus(str, Enum):
    OPEN = "OPEN"
    PAID = "PAID"


class PaymentChannel(str, Enum):
    QR = "QR"
    PAY_LINK = "PAY_LINK"
    DEMO_LINK = "DEMO_LINK"


class PaymentStatus(str, Enum):
    MATCHED = "MATCHED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    UNMATCHED = "UNMATCHED"


class PayLinkStatus(str, Enum):
    OPEN = "OPEN"
    PAID = "PAID"
    EXPIRED = "EXPIRED"


class BatchStatus(str, Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    SKIPPED = "SKIPPED"


class ReminderChannel(str, Enum):
    WHATSAPP = "WHATSAPP"
    SIMULATED = "SIMULATED"


class ReminderStatus(str, Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    SCHEDULED = "SCHEDULED"
    SENT = "SENT"
    DELIVERED = "DELIVERED"
    READ = "READ"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


class RequestedBy(str, Enum):
    BATCH = "BATCH"
    VOICE = "VOICE"
    TAP = "TAP"


class Direction(str, Enum):
    IN = "IN"
    OUT = "OUT"


class ReplyIntent(str, Enum):
    PROMISE_TO_PAY = "PROMISE_TO_PAY"
    ALREADY_PAID = "ALREADY_PAID"
    DISPUTE = "DISPUTE"
    STOP = "STOP"
    OTHER = "OTHER"


class ReviewKind(str, Enum):
    ENTRY_CONFIRM = "ENTRY_CONFIRM"
    PAYMENT_MATCH = "PAYMENT_MATCH"
    NAME_PICK = "NAME_PICK"
    REPLY_DISPUTE = "REPLY_DISPUTE"


class ReviewStatus(str, Enum):
    OPEN = "OPEN"
    ANSWERED = "ANSWERED"


class PendingKind(str, Enum):
    ADD_UDHAAR = "ADD_UDHAAR"
    RECORD_PAYMENT = "RECORD_PAYMENT"
    SEND_REMINDER = "SEND_REMINDER"
    APPROVE_BATCH = "APPROVE_BATCH"


class PendingStatus(str, Enum):
    WAITING = "WAITING"
    DONE = "DONE"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"


class Actor(str, Enum):
    AI = "AI"
    SHOPKEEPER = "SHOPKEEPER"
    CUSTOMER = "CUSTOMER"
    SYSTEM = "SYSTEM"


# ---------- Tables ----------


class TableBase(SQLModel):
    id: Optional[int] = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=now_ist, sa_type=ISTDateTime)


class Merchant(TableBase, table=True):
    shop_name: str
    owner_name: str
    phone: str = ""
    city: str = ""
    language: str = "hi-IN"
    upi_vpa: str = ""
    auto_thank_you: bool = True
    reminder_frequency_days: int = 7
    khata_started_on: date


class Customer(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    display_name: str
    name_latin: str
    name_native: str = ""
    greeting_name: str = ""
    aliases: list[str] = Field(default_factory=list, sa_type=JSON)
    upi_names: list[str] = Field(default_factory=list, sa_type=JSON)
    phone: str = ""
    language: str = "hi-IN"
    whatsapp_opt_in: bool = False
    opt_in_at: Optional[datetime] = Field(default=None, sa_type=ISTDateTime)
    reminders_paused: bool = False
    paused_reason: Optional[str] = None
    promise_date: Optional[date] = None
    stopped: bool = False


class LedgerEntry(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    kind: EntryKind
    amount: int
    entry_date: date
    source: EntrySource
    status: EntryStatus = EntryStatus.CONFIRMED
    confidence: float = 1.0
    raw_text: str = ""
    scan_id: Optional[int] = Field(default=None, foreign_key="scan.id")
    payment_id: Optional[int] = Field(default=None, foreign_key="payment.id")


class Scan(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    kind: ScanKind
    image_path: str = ""
    image_sha256: str = Field(default="", index=True)
    status: ScanStatus = ScanStatus.PENDING
    doc_job_id: Optional[str] = None
    ocr_text: Optional[str] = None
    extracted_json: Optional[dict[str, Any]] = Field(default=None, sa_type=JSON)
    used_fixture: bool = False
    error: Optional[str] = None


class Supplier(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    name: str
    gstin: Optional[str] = None
    phone: Optional[str] = None


class Payable(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    supplier_id: int = Field(foreign_key="supplier.id", index=True)
    bill_number: Optional[str] = None
    bill_date: date
    amount: int
    due_date: date
    due_date_assumed: bool = False
    status: PayableStatus = PayableStatus.OPEN
    scan_id: Optional[int] = Field(default=None, foreign_key="scan.id")


class Payment(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    channel: PaymentChannel
    payer_name: str
    payer_vpa: str = ""
    amount: int
    paid_at: datetime = Field(default_factory=now_ist, sa_type=ISTDateTime)
    matched_customer_id: Optional[int] = Field(default=None, foreign_key="customer.id")
    match_score: float = 0.0
    status: PaymentStatus
    pay_link_id: Optional[int] = Field(default=None, foreign_key="paylink.id")


class PayLink(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    token: str = Field(index=True, unique=True)
    amount: int
    status: PayLinkStatus = PayLinkStatus.OPEN
    reminder_id: Optional[int] = None


class ReminderBatch(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    prepared_at: datetime = Field(default_factory=now_ist, sa_type=ISTDateTime)
    status: BatchStatus = BatchStatus.PENDING_APPROVAL
    total_amount: int = 0
    count: int = 0


class Reminder(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    batch_id: Optional[int] = Field(default=None, foreign_key="reminderbatch.id")
    amount: int
    language: str = "hi-IN"
    message_text: str = ""
    channel: ReminderChannel = ReminderChannel.SIMULATED
    status: ReminderStatus = ReminderStatus.DRAFT
    scheduled_for: Optional[datetime] = Field(default=None, sa_type=ISTDateTime)
    sent_at: Optional[datetime] = Field(default=None, sa_type=ISTDateTime)
    wa_message_id: Optional[str] = None
    pay_link_id: Optional[int] = Field(default=None, foreign_key="paylink.id")
    requested_by: RequestedBy = RequestedBy.BATCH


class CustomerMessage(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    customer_id: int = Field(foreign_key="customer.id", index=True)
    direction: Direction
    text: str
    wa_message_id: Optional[str] = None
    intent: Optional[ReplyIntent] = None
    promise_date: Optional[date] = None
    note_for_shopkeeper: Optional[str] = None
    handled: bool = False


class ReviewTask(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    kind: ReviewKind
    question_text: str
    options: list[dict[str, Any]] = Field(default_factory=list, sa_type=JSON)
    payload: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    status: ReviewStatus = ReviewStatus.OPEN
    answer: Optional[str] = None


class PendingAction(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    kind: PendingKind
    params: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
    readback_text: str = ""
    expires_at: datetime = Field(sa_type=ISTDateTime)
    status: PendingStatus = PendingStatus.WAITING


class QrSale(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    sale_date: date = Field(index=True)
    amount: int
    txn_count: int


class LoanScoreSnapshot(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    week_start: date = Field(index=True)
    score: int
    monthly_sales: int = 0
    recovery_rate_pct: int = 0
    paytm_share_pct: int = 0
    khata_weeks: int = 0
    loan_ready: bool = False


class AuditEvent(TableBase, table=True):
    merchant_id: int = Field(foreign_key="merchant.id", index=True)
    actor: Actor
    action: str
    details: dict[str, Any] = Field(default_factory=dict, sa_type=JSON)
