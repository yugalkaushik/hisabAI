"""Loan readiness and cash gap (system design 7.7, rules R21 to R23). Deterministic, no AI.

Loan sizing uses only Paytm-verified numbers (QR sales, udhaar repaid through Paytm) and
supplier bills. Self-written khata numbers feed context only.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlmodel import Session, select

from app.clock import now_ist
from app.models import (
    EntryKind,
    EntrySource,
    EntryStatus,
    LedgerEntry,
    Merchant,
    Payable,
    PayableStatus,
    QrSale,
)
from app.money import round_down_to
from app.services.khata import all_statuses, outstanding

MIN_LOAN = 25_000
MAX_LOAN = 2_00_000
LOAN_STEP = 5_000
TENURE_MONTHS = 6


@dataclass(frozen=True)
class CheckItem:
    key: str
    label: str
    passed: bool
    progress: float  # 0 to 1, for partial credit
    detail: str


@dataclass(frozen=True)
class LoanReadiness:
    monthly_sales: int
    months_of_sales: int
    udhaar_outstanding: int
    repaid_30d: int
    repaid_via_paytm_30d: int
    paytm_share: float
    recovery_rate: float
    payables_due_30d: int
    expected_collections_30d: int
    cash_gap: int
    suggested_loan: int
    score: int
    loan_ready: bool
    checklist: list[CheckItem] = field(default_factory=list)
    monthly_sales_series: list[tuple[str, int]] = field(default_factory=list)


def _month_start(d: date, months_back: int) -> date:
    y, m = d.year, d.month - months_back
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


def full_month_sales(session: Session, merchant_id: int, today: date, months: int = 6) -> list[tuple[date, int]]:
    """Totals for the last `months` full calendar months, oldest first."""
    rows = session.exec(select(QrSale).where(QrSale.merchant_id == merchant_id)).all()
    result = []
    for back in range(months, 0, -1):
        start = _month_start(today, back)
        end = _month_start(today, back - 1)
        total = sum(r.amount for r in rows if start <= r.sale_date < end)
        result.append((start, total))
    return result


def compute_readiness(session: Session, merchant_id: int, now: datetime | None = None) -> LoanReadiness:
    today = (now or now_ist()).date()
    merchant = session.get(Merchant, merchant_id)

    # Sales (Paytm verified)
    series = full_month_sales(session, merchant_id, today, months=6)
    last3 = [total for _, total in series[-3:]]
    monthly_sales = int(sum(last3) / 3) if last3 else 0
    months_of_sales = sum(1 for _, total in series if total > 0)

    # Udhaar
    total_out, _ = outstanding(all_statuses(session, merchant_id))
    since = today - timedelta(days=30)
    payments = session.exec(
        select(LedgerEntry).where(
            LedgerEntry.merchant_id == merchant_id,
            LedgerEntry.kind == EntryKind.PAYMENT,
            LedgerEntry.status == EntryStatus.CONFIRMED,
            LedgerEntry.entry_date >= since,
        )
    ).all()
    repaid_30d = sum(p.amount for p in payments)
    repaid_paytm = sum(p.amount for p in payments if p.source in (EntrySource.QR, EntrySource.PAY_LINK))
    denominator = repaid_30d + total_out
    recovery_rate = repaid_30d / denominator if denominator else 0.0
    paytm_share = repaid_paytm / repaid_30d if repaid_30d else 0.0

    # Supplier bills
    payables = session.exec(
        select(Payable).where(
            Payable.merchant_id == merchant_id,
            Payable.status == PayableStatus.OPEN,
            Payable.due_date <= today + timedelta(days=30),
        )
    ).all()
    payables_due = sum(p.amount for p in payables)

    expected = round(total_out * recovery_rate)
    cash_gap = max(0, payables_due - expected)

    raw = max(cash_gap * 1.2, monthly_sales * 0.2)
    cap = min(monthly_sales * 0.5, MAX_LOAN)
    suggested = round_down_to(raw, LOAN_STEP)
    suggested = int(max(MIN_LOAN, min(suggested, cap))) if cap >= MIN_LOAN else 0

    khata_weeks = (today - merchant.khata_started_on).days / 7 if merchant else 0
    checklist = [
        CheckItem(
            "sales_history",
            "At least 3 months of Paytm QR sales",
            months_of_sales >= 3,
            min(1.0, months_of_sales / 3),
            f"{months_of_sales} months",
        ),
        CheckItem(
            "khata_active",
            "Khata active for at least 4 weeks",
            khata_weeks >= 4,
            min(1.0, khata_weeks / 4),
            f"{int(khata_weeks)} weeks",
        ),
        CheckItem(
            "recovery",
            "Udhaar recovery rate at least 30%",
            recovery_rate >= 0.30,
            min(1.0, recovery_rate / 0.30),
            f"{round(recovery_rate * 100)}%",
        ),
        CheckItem(
            "paytm_share",
            "At least 20% of repaid udhaar came through Paytm",
            paytm_share >= 0.20,
            min(1.0, paytm_share / 0.20),
            f"{round(paytm_share * 100)}%",
        ),
    ]
    score = round(sum(item.progress * 25 for item in checklist))

    return LoanReadiness(
        monthly_sales=monthly_sales,
        months_of_sales=months_of_sales,
        udhaar_outstanding=total_out,
        repaid_30d=repaid_30d,
        repaid_via_paytm_30d=repaid_paytm,
        paytm_share=paytm_share,
        recovery_rate=recovery_rate,
        payables_due_30d=payables_due,
        expected_collections_30d=expected,
        cash_gap=cash_gap,
        suggested_loan=suggested,
        score=score,
        loan_ready=all(item.passed for item in checklist),
        checklist=checklist,
        monthly_sales_series=[(start.strftime("%b"), total) for start, total in series],
    )
