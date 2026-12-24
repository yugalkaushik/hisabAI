"""Data for the merchant screens. All numbers come from the database (rule R5).

Templates only display what these functions return.
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlmodel import Session, select

from app import copy
from app.clock import now_ist
from app.models import (
    Customer,
    CustomerMessage,
    Direction,
    EntryKind,
    EntrySource,
    EntryStatus,
    LedgerEntry,
    Merchant,
    Payable,
    PayLink,
    PayLinkStatus,
    Payment,
    PaymentStatus,
    PayableStatus,
    BatchStatus,
    Reminder,
    ReminderBatch,
    ReminderChannel,
    ReminderStatus,
    ReviewStatus,
    ReviewTask,
    Supplier,
)
from app.services.khata import all_statuses, customer_status, outstanding
from app.services.loan import (
    Guidance,
    KfsRow,
    LoanReadiness,
    TrendPoint,
    actionable_guidance,
    compute_readiness,
    kfs_rows,
    record_snapshot,
    score_trend,
)
from app.services.reminders import (
    BatchView,
    batch_view,
    can_receive_reminders,
    is_quiet_hours,
    last_sent_at,
    next_send_time,
    open_batch,
    select_batch_candidates,
)

OVERDUE_DAYS = 30
FILTERS = {
    "all": "All",
    "overdue": "Overdue 30+ days",
    "review": "Needs review",
    "nowhatsapp": "No WhatsApp",
}


@dataclass(frozen=True)
class Chip:
    label: str
    tone: str = "neutral"  # neutral, sky, success, warning, danger, muted


@dataclass
class CustomerRow:
    customer: Customer
    balance: int
    days: int
    chips: list[Chip]
    needs_review: bool
    overdue: bool


@dataclass(frozen=True)
class Activity:
    at: datetime
    icon: str
    title: str
    detail: str
    amount: int | None = None
    tone: str = "neutral"  # success for money in, neutral for udhaar
    customer_id: int | None = None


@dataclass
class NextDue:
    supplier: str
    amount: int
    days: int


@dataclass
class HomeData:
    merchant: Merchant
    outstanding: int
    owing_count: int
    supplier_due_30d: int
    next_due: NextDue | None
    collected_today: int
    collected_count: int
    questions: list[ReviewTask]
    loan_score: int
    loan_ready: bool
    repayments_30d: list[int]
    activity: list[Activity] = field(default_factory=list)
    batch: "BatchPanel | None" = None


@dataclass
class TimelineItem:
    entry: LedgerEntry
    running_balance: int


@dataclass
class CustomerDetail:
    customer: Customer
    balance: int
    days: int
    chips: list[Chip]
    timeline: list[TimelineItem]
    messages: list[CustomerMessage]
    last_reminder_days: int | None
    can_remind: bool
    scheduled_reminder: bool = False


def get_merchant(session: Session) -> Merchant:
    return session.exec(select(Merchant)).one()


def days_ago_label(d: date, today: date) -> str:
    n = (today - d).days
    if n <= 0:
        return "aaj"
    if n == 1:
        return "kal"
    return f"{n} din pehle"


def _review_customer_ids(session: Session, merchant_id: int) -> set[int]:
    ids = set(
        session.exec(
            select(LedgerEntry.customer_id).where(
                LedgerEntry.merchant_id == merchant_id, LedgerEntry.status == EntryStatus.NEEDS_REVIEW
            )
        )
    )
    for task in session.exec(
        select(ReviewTask).where(ReviewTask.merchant_id == merchant_id, ReviewTask.status == ReviewStatus.OPEN)
    ):
        cid = task.payload.get("customer_id")
        if isinstance(cid, int):
            ids.add(cid)
    return ids


def _chips(
    customer: Customer, balance: int, days: int, sent: datetime | None, needs_review: bool, now: datetime
) -> list[Chip]:
    today = now.date()
    chips: list[Chip] = []
    if balance > 0:
        chips.append(Chip(f"{days} din", "danger" if days >= OVERDUE_DAYS else "neutral"))
    if customer.promise_date and customer.promise_date >= today:
        chips.append(Chip(f"Promise: {customer.promise_date.strftime('%a')}", "success"))
    if sent is not None and (now - sent).days <= 14:
        chips.append(Chip(f"Reminder {days_ago_label(sent.date(), today)}", "sky"))
    if customer.stopped:
        chips.append(Chip("Reminders stopped", "muted"))
    elif customer.reminders_paused:
        chips.append(Chip("Reminder paused", "warning"))
    elif not customer.whatsapp_opt_in:
        chips.append(Chip("No WhatsApp", "muted"))
    if needs_review:
        chips.append(Chip("Needs review", "warning"))
    return chips


def _matches(customer: Customer, q: str) -> bool:
    q = q.strip().lower()
    if not q:
        return True
    hay = [customer.display_name, customer.name_latin, customer.name_native, *customer.aliases]
    return any(q in (h or "").lower() for h in hay)


def customer_rows(session: Session, merchant_id: int, q: str = "", flt: str = "all") -> list[CustomerRow]:
    now = now_ist()
    today = now.date()
    statuses = all_statuses(session, merchant_id)
    sent = last_sent_at(session, merchant_id)
    review_ids = _review_customer_ids(session, merchant_id)

    rows: list[CustomerRow] = []
    for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id)):
        if not _matches(c, q):
            continue
        st = statuses[c.id]
        days = st.days_outstanding(today)
        needs_review = c.id in review_ids
        overdue = st.balance > 0 and days >= OVERDUE_DAYS
        if flt == "overdue" and not overdue:
            continue
        if flt == "review" and not needs_review:
            continue
        if flt == "nowhatsapp" and can_receive_reminders(c):
            continue
        rows.append(
            CustomerRow(
                customer=c,
                balance=st.balance,
                days=days,
                chips=_chips(c, st.balance, days, sent.get(c.id), needs_review, now),
                needs_review=needs_review,
                overdue=overdue,
            )
        )
    rows.sort(key=lambda r: (r.balance <= 0, -r.balance, r.customer.display_name.lower()))
    return rows


def _activity(session: Session, merchant_id: int, limit: int = 8) -> list[Activity]:
    names = {c.id: c.display_name for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id))}
    items: list[Activity] = []

    entries = session.exec(
        select(LedgerEntry)
        .where(LedgerEntry.merchant_id == merchant_id, LedgerEntry.status == EntryStatus.CONFIRMED)
        .order_by(LedgerEntry.created_at.desc())
        .limit(limit)
    )
    source_icon = {
        EntrySource.PHOTO: "camera",
        EntrySource.VOICE: "mic",
        EntrySource.MANUAL: "banknote",
        EntrySource.QR: "qr-code",
        EntrySource.PAY_LINK: "link",
        EntrySource.DEMO_LINK: "link",
    }
    for e in entries:
        name = names.get(e.customer_id, "")
        if e.kind == EntryKind.PAYMENT:
            how = {"QR": "Paytm QR", "PAY_LINK": "Pay link", "DEMO_LINK": "Demo pay link",
                   "MANUAL": "Cash"}.get(e.source.value, "Jama")
            items.append(Activity(e.created_at, source_icon[e.source], f"{name} ne diye", how, e.amount, "success", e.customer_id))
        else:
            how = {"PHOTO": "Photo se", "VOICE": "Voice se"}.get(e.source.value, "Udhaar")
            items.append(Activity(e.created_at, source_icon[e.source], f"{name} ko udhaar", how, e.amount, "neutral", e.customer_id))

    for r in session.exec(
        select(Reminder)
        .where(Reminder.merchant_id == merchant_id, Reminder.sent_at.is_not(None))
        .order_by(Reminder.sent_at.desc())
        .limit(limit)
    ):
        items.append(Activity(r.sent_at, "bell-ring", f"Reminder: {names.get(r.customer_id, '')}", "WhatsApp", r.amount, "sky", r.customer_id))

    for m in session.exec(
        select(CustomerMessage)
        .where(CustomerMessage.merchant_id == merchant_id, CustomerMessage.direction == Direction.IN)
        .order_by(CustomerMessage.created_at.desc())
        .limit(limit)
    ):
        detail = m.note_for_shopkeeper or f"\"{m.text}\""
        items.append(Activity(m.created_at, "message-circle", f"{names.get(m.customer_id, '')} ka jawab", detail, None, "neutral", m.customer_id))

    items.sort(key=lambda a: a.at, reverse=True)
    return items[:limit]


def home_data(session: Session) -> HomeData:
    merchant = get_merchant(session)
    now = now_ist()
    today = now.date()
    total, count = outstanding(all_statuses(session, merchant.id))

    payables = session.exec(
        select(Payable, Supplier)
        .join(Supplier, Supplier.id == Payable.supplier_id)
        .where(
            Payable.merchant_id == merchant.id,
            Payable.status == PayableStatus.OPEN,
            Payable.due_date <= today + timedelta(days=30),
        )
        .order_by(Payable.due_date)
    ).all()
    due_30 = sum(p.amount for p, _ in payables)
    next_due = None
    if payables:
        p, s = payables[0]
        next_due = NextDue(s.name, p.amount, (p.due_date - today).days)

    payments = session.exec(
        select(LedgerEntry).where(
            LedgerEntry.merchant_id == merchant.id,
            LedgerEntry.kind == EntryKind.PAYMENT,
            LedgerEntry.status == EntryStatus.CONFIRMED,
            LedgerEntry.entry_date > today - timedelta(days=30),
        )
    ).all()
    series = [0] * 30
    for p in payments:
        idx = 29 - (today - p.entry_date).days
        if 0 <= idx < 30:
            series[idx] += p.amount
    todays = [p for p in payments if p.entry_date == today]

    questions = session.exec(
        select(ReviewTask)
        .where(ReviewTask.merchant_id == merchant.id, ReviewTask.status == ReviewStatus.OPEN)
        .order_by(ReviewTask.created_at.desc())
    ).all()
    loan = compute_readiness(session, merchant.id, now)

    return HomeData(
        merchant=merchant,
        outstanding=total,
        owing_count=count,
        supplier_due_30d=due_30,
        next_due=next_due,
        collected_today=sum(p.amount for p in todays),
        collected_count=len({p.customer_id for p in todays}),
        questions=list(questions),
        loan_score=loan.score,
        loan_ready=loan.loan_ready,
        repayments_30d=series,
        activity=_activity(session, merchant.id),
        batch=batch_panel(session, merchant.id),
    )


def customer_detail(session: Session, customer_id: int) -> CustomerDetail | None:
    customer = session.get(Customer, customer_id)
    if customer is None:
        return None
    now = now_ist()
    today = now.date()
    status = customer_status(session, customer_id)
    days = status.days_outstanding(today)

    entries = session.exec(
        select(LedgerEntry).where(LedgerEntry.customer_id == customer_id).order_by(LedgerEntry.entry_date, LedgerEntry.id)
    ).all()
    running = 0
    timeline: list[TimelineItem] = []
    for e in entries:
        if e.status == EntryStatus.CONFIRMED:
            running += -e.amount if e.kind == EntryKind.PAYMENT else e.amount
        timeline.append(TimelineItem(e, running))
    timeline.reverse()

    sent = last_sent_at(session, customer.merchant_id).get(customer_id)
    needs_review = customer_id in _review_customer_ids(session, customer.merchant_id)
    messages = session.exec(
        select(CustomerMessage)
        .where(CustomerMessage.customer_id == customer_id)
        .order_by(CustomerMessage.created_at.desc(), CustomerMessage.id.desc())
        .limit(3)
    ).all()

    return CustomerDetail(
        customer=customer,
        balance=status.balance,
        days=days,
        chips=_chips(customer, status.balance, days, sent, needs_review, now),
        timeline=timeline,
        messages=list(reversed(messages)),
        last_reminder_days=(today - sent.date()).days if sent else None,
        can_remind=status.balance > 0 and can_receive_reminders(customer),
        scheduled_reminder=session.exec(
            select(Reminder).where(Reminder.customer_id == customer_id, Reminder.status == ReminderStatus.SCHEDULED)
        ).first() is not None,
    )


# ---------- Reminders ----------


@dataclass
class BatchPanel:
    """Tonight's batch card: waiting for approval, already handled today, or a button to prepare it."""

    view: BatchView | None
    due_count: int
    due_total: int
    night: bool
    send_at: datetime
    done: str | None = None
    done_total: int = 0


def _handled_today(session: Session, merchant_id: int, today: date) -> tuple[str, int] | None:
    """What happened to the batch prepared today, if the shopkeeper already answered it."""
    batch = session.exec(
        select(ReminderBatch)
        .where(ReminderBatch.merchant_id == merchant_id, ReminderBatch.status != BatchStatus.PENDING_APPROVAL)
        .order_by(ReminderBatch.prepared_at.desc())
    ).first()
    if batch is None or batch.prepared_at.date() != today:
        return None
    reminders = session.exec(select(Reminder).where(Reminder.batch_id == batch.id)).all()
    scheduled = sum(1 for r in reminders if r.status == ReminderStatus.SCHEDULED)
    sent = [r for r in reminders if r.status == ReminderStatus.SENT]
    failed = sum(1 for r in reminders if r.status == ReminderStatus.FAILED)
    if batch.status == BatchStatus.SKIPPED and not failed:
        return copy.display("batch_skipped"), 0
    if failed and sent:
        simulated = any(r.channel == ReminderChannel.SIMULATED for r in sent)
        key = "batch_partial_simulated" if simulated else "batch_partial"
        return copy.display(key, sent=len(sent), scheduled=scheduled, failed=failed), batch.total_amount
    if failed:
        return copy.display("batch_delivery_failed"), 0
    if scheduled:
        return copy.display("batch_scheduled", count=scheduled), batch.total_amount
    if sent and all(r.channel == ReminderChannel.SIMULATED for r in sent):
        return copy.display("batch_done_simulated", count=len(sent)), batch.total_amount
    return copy.display("batch_done", count=batch.count), batch.total_amount


def batch_panel(session: Session, merchant_id: int) -> BatchPanel:
    now = now_ist()
    batch = open_batch(session, merchant_id, now)
    view = batch_view(session, batch) if batch else None
    if view is not None and not view.count:
        view = None
    due = [] if view else select_batch_candidates(session, merchant_id, now)
    handled = None if view else _handled_today(session, merchant_id, now.date())
    return BatchPanel(
        view=view,
        due_count=len(due),
        due_total=sum(c.amount for c in due),
        night=is_quiet_hours(now),
        send_at=next_send_time(now),
        done=handled[0] if handled else None,
        done_total=handled[1] if handled else 0,
    )


@dataclass(frozen=True)
class HistoryItem:
    reminder: Reminder
    customer: Customer
    label: str
    tone: str
    at: datetime


@dataclass(frozen=True)
class ReplyItem:
    message: CustomerMessage
    customer: Customer


@dataclass
class RemindersPage:
    panel: BatchPanel
    history: list[HistoryItem]
    replies: list[ReplyItem]


def _history_status(r: Reminder, link: PayLink | None, paid_on_link: int) -> tuple[str, str]:
    if link is not None and link.status == PayLinkStatus.PAID:
        return "Paid", "success"
    if paid_on_link > 0:
        return "Part paid", "success"
    if r.status == ReminderStatus.SCHEDULED:
        return "9 am", "warning"
    labels = {
        ReminderStatus.SENT: ("Sent", "sky"),
        ReminderStatus.DELIVERED: ("Delivered", "sky"),
        ReminderStatus.READ: ("Read", "sky"),
        ReminderStatus.FAILED: ("Failed", "danger"),
    }
    return labels.get(r.status, (r.status.value.title(), "neutral"))


def reminders_page(session: Session, merchant_id: int, limit: int = 30) -> RemindersPage:
    customers = {c.id: c for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id))}
    shown = (ReminderStatus.SCHEDULED, ReminderStatus.SENT, ReminderStatus.DELIVERED,
             ReminderStatus.READ, ReminderStatus.FAILED)
    reminders = session.exec(
        select(Reminder).where(Reminder.merchant_id == merchant_id, Reminder.status.in_(shown))
    ).all()
    paid_by_link: dict[int, int] = {}
    for p in session.exec(select(Payment).where(Payment.merchant_id == merchant_id, Payment.pay_link_id.is_not(None),
                                               Payment.status == PaymentStatus.MATCHED)):
        paid_by_link[p.pay_link_id] = paid_by_link.get(p.pay_link_id, 0) + p.amount
    history: list[HistoryItem] = []
    for r in reminders:
        link = session.get(PayLink, r.pay_link_id) if r.pay_link_id else None
        label, tone = _history_status(r, link, paid_by_link.get(r.pay_link_id, 0))
        at = r.sent_at or r.scheduled_for or r.created_at
        history.append(HistoryItem(r, customers[r.customer_id], label, tone, at))
    history.sort(key=lambda h: (h.at, h.reminder.id), reverse=True)

    replies = session.exec(
        select(CustomerMessage)
        .where(CustomerMessage.merchant_id == merchant_id, CustomerMessage.direction == Direction.IN)
        .order_by(CustomerMessage.created_at.desc(), CustomerMessage.id.desc())
        .limit(10)
    ).all()
    return RemindersPage(
        panel=batch_panel(session, merchant_id),
        history=history[:limit],
        replies=[ReplyItem(m, customers[m.customer_id]) for m in replies],
    )


# ---------- Bills (supplier dues) ----------

BILLS_WINDOW_DAYS = 30


@dataclass
class BillRow:
    payable: Payable
    supplier: str
    days: int  # days until due, negative when overdue
    when: str  # "aaj", "kal", "3 din mein", "2 din pehle"
    from_photo: bool


@dataclass
class BillsPage:
    due_30d: int
    due_30d_count: int
    overdue: int
    soon: list[BillRow]  # open, due within 30 days (overdue first)
    later: list[BillRow]  # open, due after 30 days
    paid: list[BillRow]  # recently paid


def _due_label(days: int) -> str:
    if days == 0:
        return "aaj"
    if days == 1:
        return "kal"
    if days > 1:
        return f"{days} din mein"
    return "kal tha" if days == -1 else f"{-days} din pehle tha"


def bills_page(session: Session, merchant_id: int, paid_limit: int = 5) -> BillsPage:
    today = now_ist().date()
    rows = session.exec(
        select(Payable, Supplier)
        .join(Supplier, Supplier.id == Payable.supplier_id)
        .where(Payable.merchant_id == merchant_id)
        .order_by(Payable.due_date, Payable.id)
    ).all()
    soon: list[BillRow] = []
    later: list[BillRow] = []
    paid: list[BillRow] = []
    for p, s in rows:
        days = (p.due_date - today).days
        row = BillRow(p, s.name, days, _due_label(days), p.scan_id is not None)
        if p.status == PayableStatus.PAID:
            paid.append(row)
        elif days <= BILLS_WINDOW_DAYS:
            soon.append(row)
        else:
            later.append(row)
    paid.sort(key=lambda r: r.payable.created_at, reverse=True)
    return BillsPage(
        due_30d=sum(r.payable.amount for r in soon),
        due_30d_count=len(soon),
        overdue=sum(r.payable.amount for r in soon if r.days < 0),
        soon=soon,
        later=later,
        paid=paid[:paid_limit],
    )


# ---------- Loan readiness ----------


@dataclass(frozen=True)
class SalesBar:
    month: str
    amount: int
    pct: int  # bar height, 0 to 100, relative to the best month
    in_average: bool  # one of the last 3 full months used for monthly_sales


@dataclass
class LoanPage:
    r: LoanReadiness
    bars: list[SalesBar]
    due_pct: int
    expected_pct: int
    kfs: list[KfsRow]
    to_improve: list[str]
    guidance: list[Guidance]
    trend: list[TrendPoint]
    score_delta: int | None


def loan_page(session: Session, merchant_id: int) -> LoanPage:
    r = compute_readiness(session, merchant_id)
    record_snapshot(session, merchant_id, r)
    trend = score_trend(session, merchant_id)
    score_delta = None
    if len(trend) >= 2:
        score_delta = trend[-1].score - trend[-2].score

    best = max((amount for _, amount in r.monthly_sales_series), default=0)
    n = len(r.monthly_sales_series)
    bars = [
        SalesBar(month, amount, round(amount * 100 / best) if best else 0, i >= n - 3)
        for i, (month, amount) in enumerate(r.monthly_sales_series)
    ]
    widest = max(r.payables_due_30d, r.expected_collections_30d, 1)
    return LoanPage(
        r=r,
        bars=bars,
        due_pct=round(r.payables_due_30d * 100 / widest),
        expected_pct=round(r.expected_collections_30d * 100 / widest),
        kfs=kfs_rows(r.suggested_loan),
        to_improve=[],
        guidance=actionable_guidance(r),
        trend=trend,
        score_delta=score_delta,
    )
