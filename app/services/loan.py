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
    LoanScoreSnapshot,
    Merchant,
    Payable,
    PayableStatus,
    QrSale,
)
from app.money import format_inr, format_inr_short, group_inr, round_down_to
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
    # How the suggested line was sized (all from Python, shown on the loan screen)
    from_cash_gap: int = 0  # cash_gap x 1.2
    from_sales: int = 0  # monthly_sales x 0.2
    cap: int = 0  # min(monthly_sales x 0.5, 2,00,000)
    sized_by: str = "sales"  # "sales" or "cash_gap": which of the two was larger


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

    from_gap = cash_gap * 1.2
    from_sales = monthly_sales * 0.2
    raw = max(from_gap, from_sales)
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
        from_cash_gap=int(from_gap),
        from_sales=int(from_sales),
        cap=int(cap),
        sized_by="cash_gap" if from_gap > from_sales else "sales",
    )


# ---------- Score trend (weekly snapshots) ----------


@dataclass(frozen=True)
class TrendPoint:
    week_label: str
    score: int
    loan_ready: bool


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def record_snapshot(session: Session, merchant_id: int, r: LoanReadiness, now: datetime | None = None) -> None:
    today = (now or now_ist()).date()
    week = _week_start(today)
    existing = session.exec(
        select(LoanScoreSnapshot).where(
            LoanScoreSnapshot.merchant_id == merchant_id, LoanScoreSnapshot.week_start == week
        )
    ).first()
    if existing:
        existing.score = r.score
        existing.monthly_sales = r.monthly_sales
        existing.recovery_rate_pct = round(r.recovery_rate * 100)
        existing.paytm_share_pct = round(r.paytm_share * 100)
        existing.khata_weeks = next((int(c.detail.split()[0]) for c in r.checklist if c.key == "khata_active"), 0)
        existing.loan_ready = r.loan_ready
        session.add(existing)
    else:
        session.add(LoanScoreSnapshot(
            merchant_id=merchant_id,
            week_start=week,
            score=r.score,
            monthly_sales=r.monthly_sales,
            recovery_rate_pct=round(r.recovery_rate * 100),
            paytm_share_pct=round(r.paytm_share * 100),
            khata_weeks=next((int(c.detail.split()[0]) for c in r.checklist if c.key == "khata_active"), 0),
            loan_ready=r.loan_ready,
        ))
    session.commit()


def score_trend(session: Session, merchant_id: int, weeks: int = 8) -> list[TrendPoint]:
    today = now_ist().date()
    cutoff = _week_start(today) - timedelta(weeks=weeks)
    rows = session.exec(
        select(LoanScoreSnapshot)
        .where(LoanScoreSnapshot.merchant_id == merchant_id, LoanScoreSnapshot.week_start >= cutoff)
        .order_by(LoanScoreSnapshot.week_start)
    ).all()
    return [TrendPoint(r.week_start.strftime("%d %b"), r.score, r.loan_ready) for r in rows]


# ---------- Actionable guidance ----------


@dataclass(frozen=True)
class Guidance:
    key: str
    hindi: str
    english: str


def actionable_guidance(r: LoanReadiness) -> list[Guidance]:
    tips: list[Guidance] = []
    for c in r.checklist:
        if c.passed:
            continue
        if c.key == "sales_history":
            gap = 3 - r.months_of_sales
            if r.monthly_sales == 0:
                tips.append(Guidance(
                    "sales_history",
                    "Paytm QR par sale shuru karein. 3 mahine ki history chahiye.",
                    "Start accepting Paytm QR payments. 3 months of history needed.",
                ))
            else:
                tips.append(Guidance(
                    "sales_history",
                    f"Abhi {r.months_of_sales} mahine ki QR sale hai. {gap} mahine aur chahiye.",
                    f"You have {r.months_of_sales} months of QR sales. {gap} more months needed.",
                ))
        elif c.key == "khata_active":
            weeks_now = int(c.detail.split()[0])
            gap = 4 - weeks_now
            tips.append(Guidance(
                "khata_active",
                f"Khata {weeks_now} hafte se active hai. {gap} hafte aur chalayein.",
                f"Khata active for {weeks_now} weeks. Keep using it for {gap} more weeks.",
            ))
        elif c.key == "recovery":
            current_pct = round(r.recovery_rate * 100)
            if r.udhaar_outstanding > 0:
                needed_repay = max(0, int(0.30 * (r.repaid_30d + r.udhaar_outstanding) - r.repaid_30d))
                tips.append(Guidance(
                    "recovery",
                    f"Recovery rate {current_pct}% hai, 30% chahiye. "
                    f"Agle 30 din mein {format_inr_short(needed_repay)} aur wapas aana chahiye. Reminder bhejein!",
                    f"Recovery rate is {current_pct}%, need 30%. "
                    f"Collect {format_inr_short(needed_repay)} more in the next 30 days. Send reminders!",
                ))
            else:
                tips.append(Guidance(
                    "recovery",
                    f"Recovery rate {current_pct}% hai, 30% chahiye. Customers ko reminder bhejein.",
                    f"Recovery rate is {current_pct}%, need 30%. Send reminders to customers.",
                ))
        elif c.key == "paytm_share":
            current_pct = round(r.paytm_share * 100)
            if r.repaid_30d > 0:
                needed_paytm = max(0, int(0.20 * r.repaid_30d - r.repaid_via_paytm_30d))
                tips.append(Guidance(
                    "paytm_share",
                    f"Paytm se {current_pct}% payment aayi, 20% chahiye. "
                    f"{format_inr_short(needed_paytm)} aur Paytm QR ya pay link se aani chahiye.",
                    f"Paytm share is {current_pct}%, need 20%. "
                    f"Get {format_inr_short(needed_paytm)} more via Paytm QR or pay links.",
                ))
            else:
                tips.append(Guidance(
                    "paytm_share",
                    f"Paytm se koi payment nahi aayi. Reminder mein pay link bhejein, customer Paytm se pay karega.",
                    f"No payments via Paytm yet. Send reminders with pay links so customers pay through Paytm.",
                ))
    return tips


# ---------- Offer and Key Fact Statement (demo, R22) ----------

LENDER_NAME = "Partner lender (demo)"
DEMO = "Demo"


@dataclass(frozen=True)
class KfsRow:
    label: str
    value: str


def kfs_rows(amount: int) -> list[KfsRow]:
    """The demo Key Fact Statement. The lender sets the real values; the screen marks every one "Demo"."""
    return [
        KfsRow("Lender", "Partner NBFC"),
        KfsRow("Loan amount", f"{format_inr(amount)}"),
        KfsRow("Tenure", f"{TENURE_MONTHS} months"),
        KfsRow("Annual percentage rate (APR)", "Shown by lender"),
        KfsRow("Processing fee", "Shown by lender"),
        KfsRow("Total amount to repay", "Shown by lender"),
        KfsRow("Repayment", "Daily or monthly, UPI Autopay to the lender"),
        KfsRow("Money goes to", "Shop's own bank account, directly from the lender"),
        KfsRow("Cooling-off period", "Cancel without penalty within the period the lender states"),
        KfsRow("Grievance officer", "Named by lender"),
    ]
