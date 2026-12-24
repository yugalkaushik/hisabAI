"""Reminders (system design 7.5, rules R10 to R15). Deterministic, no AI.

- Selection: who is due tonight (R11).
- Batch: prepared only when the shopkeeper asks, never sent without approval (R12).
- Single reminder by tap or voice: may skip the 7-day rule after a warning (R13).
- Quiet hours 21:00 to 09:00 IST: nothing is sent, reminders are scheduled for 09:00 (R14).
- Every message has the shop name, amount, a pay link and the STOP line (R15).

Demo mode writes messages to the simulated customer phone. Live mode sends approved templates
through the WhatsApp Cloud API.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from sqlmodel import Session, select

from app import copy
from app.clock import IST, now_ist
from app.config import settings
from app.events import publish
from app.models import (
    Actor,
    BatchStatus,
    Customer,
    CustomerMessage,
    Direction,
    Merchant,
    PayLink,
    Reminder,
    ReminderBatch,
    ReminderChannel,
    ReminderStatus,
    RequestedBy,
)
from app.money import group_inr
from app.services import audit
from app.services.khata import all_statuses, customer_status
from app.services.paylinks import create_pay_link, expire, pay_link_url
from app.services.whatsapp import (
    WhatsAppDeliveryError,
    is_demo_recipient,
    send_reminder as send_whatsapp_reminder,
)

MAX_BATCH = 20
MIN_DAYS_BETWEEN_REMINDERS = 7
MIN_AGE_DAYS = 3

NOT_SENT_YET = (ReminderStatus.DRAFT, ReminderStatus.APPROVED, ReminderStatus.SCHEDULED)
log = logging.getLogger(__name__)


def _delivery_available() -> bool:
    return True


def _channel_for(customer: Customer) -> ReminderChannel:
    if settings.DEMO_MODE or settings.SAMPLE_DATA or settings.SIMULATED_REMINDERS:
        return ReminderChannel.SIMULATED
    if settings.whatsapp_test_send_ready and is_demo_recipient(customer.phone):
        return ReminderChannel.WHATSAPP
    if settings.SIMULATED_PAYMENTS:
        return ReminderChannel.SIMULATED
    return ReminderChannel.SIMULATED


# ---------- Selection (R10, R11, R14) ----------


@dataclass(frozen=True)
class Candidate:
    customer: Customer
    amount: int
    days_outstanding: int

    @property
    def score(self) -> int:
        return self.amount * self.days_outstanding


def last_sent_at(session: Session, merchant_id: int) -> dict[int, datetime]:
    """Most recent sent_at per customer."""
    latest: dict[int, datetime] = {}
    rows = session.exec(
        select(Reminder).where(Reminder.merchant_id == merchant_id, Reminder.sent_at.is_not(None))
    )
    for r in rows:
        if r.customer_id not in latest or r.sent_at > latest[r.customer_id]:
            latest[r.customer_id] = r.sent_at
    return latest


def scheduled_customer_ids(session: Session, merchant_id: int) -> set[int]:
    """Customers who already have a reminder waiting for 9 am."""
    return set(session.exec(
        select(Reminder.customer_id).where(Reminder.merchant_id == merchant_id,
                                           Reminder.status == ReminderStatus.SCHEDULED)
    ).all())


def can_receive_reminders(customer: Customer) -> bool:
    """R10: opted in, not stopped, not paused."""
    return customer.whatsapp_opt_in and not customer.stopped and not customer.reminders_paused


def is_quiet_hours(at: datetime | None = None) -> bool:
    """R14: no messages between 21:00 and 09:00 IST."""
    hour = (at or now_ist()).hour
    return hour >= settings.QUIET_HOURS_START or hour < settings.QUIET_HOURS_END


def next_send_time(now: datetime | None = None) -> datetime:
    """09:00 IST after the current quiet hours (today if it is before 9 am, else tomorrow)."""
    now = now or now_ist()
    morning = time(settings.QUIET_HOURS_END, 0)
    day = now.date() if now.hour < settings.QUIET_HOURS_END else now.date() + timedelta(days=1)
    return datetime.combine(day, morning, IST)


def select_batch_candidates(
    session: Session, merchant_id: int, now: datetime | None = None
) -> list[Candidate]:
    """R11: who goes into tonight's batch, ranked by amount x days outstanding, at most 20."""
    now = now or now_ist()
    today = now.date()
    merchant = session.get(Merchant, merchant_id)
    statuses = all_statuses(session, merchant_id)
    sent = last_sent_at(session, merchant_id)
    waiting = scheduled_customer_ids(session, merchant_id)
    customers = session.exec(select(Customer).where(Customer.merchant_id == merchant_id)).all()

    picked: list[Candidate] = []
    for c in customers:
        status = statuses.get(c.id)
        if status is None or status.balance <= 0:
            continue
        if not can_receive_reminders(c) or c.id in waiting:
            continue
        last = sent.get(c.id)
        freq = merchant.reminder_frequency_days if merchant else MIN_DAYS_BETWEEN_REMINDERS
        if last is not None and now - last < timedelta(days=freq):
            continue
        if c.promise_date is not None and today <= c.promise_date:
            continue
        days = status.days_outstanding(today)
        if days < MIN_AGE_DAYS:
            continue
        picked.append(Candidate(customer=c, amount=status.balance, days_outstanding=days))

    picked.sort(key=lambda cand: (-cand.score, cand.customer.id))
    return picked[:MAX_BATCH]


# ---------- Drafting and delivering one reminder ----------


def _message(merchant: Merchant, customer: Customer, amount: int, link: PayLink) -> str:
    return copy.reminder_text(customer.language, customer.greeting_name or customer.display_name,
                              merchant.shop_name, amount, pay_link_url(link.token))


def draft_reminder(
    session: Session,
    merchant: Merchant,
    customer: Customer,
    amount: int,
    requested_by: RequestedBy,
    batch_id: int | None = None,
) -> Reminder:
    """A DRAFT reminder with its own pay link and the message text from the template (R15)."""
    link = create_pay_link(session, merchant.id, customer.id, amount)
    reminder = Reminder(
        merchant_id=merchant.id, customer_id=customer.id, batch_id=batch_id, amount=amount,
        language=customer.language, message_text=_message(merchant, customer, amount, link),
        channel=_channel_for(customer),
        status=ReminderStatus.DRAFT, pay_link_id=link.id,
        requested_by=requested_by,
    )
    session.add(reminder)
    session.flush()
    link.reminder_id = reminder.id
    session.add(link)
    return reminder


def _refresh_amount(session: Session, merchant: Merchant, customer: Customer, reminder: Reminder) -> int:
    """Use the balance at send time, so a part payment since drafting is not asked for again."""
    balance = customer_status(session, customer.id).balance
    if balance > 0 and balance != reminder.amount:
        link = session.get(PayLink, reminder.pay_link_id)
        link.amount = balance
        reminder.amount = balance
        reminder.message_text = _message(merchant, customer, balance, link)
        session.add_all([link, reminder])
    return balance


def _skip(session: Session, reminder: Reminder) -> None:
    reminder.status = ReminderStatus.SKIPPED
    session.add(reminder)
    if reminder.pay_link_id:
        expire(session, session.get(PayLink, reminder.pay_link_id))


def _fail_delivery(session: Session, reminder: Reminder, reason: str) -> bool:
    reminder.status = ReminderStatus.FAILED
    reminder.scheduled_for = None
    session.add(reminder)
    audit.log(session, reminder.merchant_id, Actor.SYSTEM, "reminder_failed", reminder_id=reminder.id,
              customer_id=reminder.customer_id, channel=reminder.channel.value, reason=reason)
    log.error("Reminder %s delivery failed: %s", reminder.id, reason)
    publish("reminder.failed", customer_id=reminder.customer_id, reminder_id=reminder.id)
    return False


def _deliver(session: Session, reminder: Reminder) -> bool:
    """Deliver through WhatsApp in live mode, or to the simulated phone in demo mode."""
    now = now_ist()
    customer = session.get(Customer, reminder.customer_id)
    if customer is None:
        return _fail_delivery(session, reminder, "Customer no longer exists.")
    if reminder.channel == ReminderChannel.WHATSAPP:
        if not settings.whatsapp_test_send_ready or not is_demo_recipient(customer.phone):
            return _fail_delivery(session, reminder, "Live WhatsApp demo delivery is not fully configured.")
        merchant = session.get(Merchant, reminder.merchant_id)
        link = session.get(PayLink, reminder.pay_link_id)
        if merchant is None or link is None:
            return _fail_delivery(session, reminder, "Reminder merchant or payment link is missing.")
        try:
            message_id = send_whatsapp_reminder(
                phone=customer.phone,
                greeting=customer.greeting_name or customer.display_name,
                shop_name=merchant.shop_name,
                amount=group_inr(reminder.amount),
                payment_url=pay_link_url(link.token),
            )
        except WhatsAppDeliveryError as exc:
            return _fail_delivery(session, reminder, str(exc))
        reminder.wa_message_id = message_id
    else:
        reminder.wa_message_id = None

    reminder.status = ReminderStatus.SENT
    reminder.sent_at = now
    reminder.scheduled_for = None
    session.add(reminder)
    session.add(CustomerMessage(
        merchant_id=reminder.merchant_id, customer_id=reminder.customer_id, direction=Direction.OUT,
        text=reminder.message_text, wa_message_id=reminder.wa_message_id, handled=True, created_at=now,
    ))
    audit.log(session, reminder.merchant_id, Actor.SYSTEM, "reminder_sent", reminder_id=reminder.id,
              customer_id=reminder.customer_id, amount=reminder.amount, channel=reminder.channel.value,
              requested_by=reminder.requested_by.value)
    return True


def _schedule(session: Session, reminder: Reminder, now: datetime) -> None:
    reminder.status = ReminderStatus.SCHEDULED
    reminder.scheduled_for = next_send_time(now)
    session.add(reminder)
    audit.log(session, reminder.merchant_id, Actor.SYSTEM, "reminder_scheduled", reminder_id=reminder.id,
              customer_id=reminder.customer_id, amount=reminder.amount,
              scheduled_for=reminder.scheduled_for.isoformat())


def _still_wanted(session: Session, customer: Customer, since: datetime | None) -> bool:
    """A drafted or scheduled reminder still makes sense: money is due, the customer agrees,
    and no other reminder went to them after it was drafted."""
    if customer_status(session, customer.id).balance <= 0 or not can_receive_reminders(customer):
        return False
    last = last_sent_at(session, customer.merchant_id).get(customer.id)
    return not (since is not None and last is not None and last >= since)


def withdraw_pending(session: Session, customer_id: int) -> int:
    """Take back reminders not sent yet: drafts in tonight's unapproved batch and 9 am ones.

    Used when the customer replies (a promise, STOP, "already paid", a dispute)."""
    pending = session.exec(
        select(Reminder).where(Reminder.customer_id == customer_id, Reminder.status == ReminderStatus.SCHEDULED)
    ).all()
    drafts = session.exec(
        select(Reminder)
        .join(ReminderBatch, ReminderBatch.id == Reminder.batch_id)
        .where(Reminder.customer_id == customer_id, Reminder.status == ReminderStatus.DRAFT,
               ReminderBatch.status == BatchStatus.PENDING_APPROVAL)
    ).all()
    for r in [*pending, *drafts]:
        _skip(session, r)
    return len(pending) + len(drafts)


# ---------- Single reminder by tap or voice (R13, R14) ----------


@dataclass
class SingleOutcome:
    """What happened, or what the shopkeeper must answer first.

    status: sent, scheduled, confirm_recent, confirm_promise, confirm_night,
            nothing_due, no_optin, stopped, paused, already_scheduled, ready (dry run)
    """

    status: str
    message: str
    customer: Customer
    amount: int = 0
    reminder: Reminder | None = None

    @property
    def needs_answer(self) -> bool:
        return self.status.startswith("confirm_")

    @property
    def done(self) -> bool:
        return self.status in ("sent", "scheduled")


def _skip_drafts_in_open_batches(session: Session, customer_id: int) -> None:
    """A customer reminded on their own is taken out of tonight's unapproved batch."""
    drafts = session.exec(
        select(Reminder)
        .join(ReminderBatch, ReminderBatch.id == Reminder.batch_id)
        .where(Reminder.customer_id == customer_id, Reminder.status == ReminderStatus.DRAFT,
               ReminderBatch.status == BatchStatus.PENDING_APPROVAL)
    ).all()
    for r in drafts:
        _skip(session, r)


def request_reminder(
    session: Session,
    merchant_id: int,
    customer_id: int,
    *,
    force: bool = False,
    schedule: bool = False,
    requested_by: RequestedBy = RequestedBy.TAP,
    dry_run: bool = False,
) -> SingleOutcome:
    """Send one reminder now, schedule it for 9 am, or say what must be confirmed first.

    force: the shopkeeper already said "phir bhi bhejo" to the 7-day or promise warning.
    schedule: the shopkeeper agreed to send at 9 am because it is quiet hours.
    Opt-in is always required (R10). Commits when something was sent or scheduled.
    dry_run: check everything but send nothing; status "ready" means it would go now.
    """
    merchant = session.get(Merchant, merchant_id)
    customer = session.get(Customer, customer_id)
    if customer is None or customer.merchant_id != merchant_id:
        raise LookupError("customer not found")
    name = customer.display_name
    balance = customer_status(session, customer.id).balance
    now = now_ist()

    def outcome(status: str, message: str, **extra) -> SingleOutcome:
        return SingleOutcome(status, message, customer, balance, **extra)

    if balance <= 0:
        return outcome("nothing_due", copy.display("balance_zero", name=name))
    if customer.stopped:
        return outcome("stopped", copy.display("remind_stopped", name=name))
    if not customer.whatsapp_opt_in:
        return outcome("no_optin", copy.display("remind_no_optin", name=name))
    if customer.reminders_paused:
        return outcome("paused", copy.display("remind_paused", name=name))
    if not _delivery_available():
        return outcome("delivery_unavailable", copy.display("remind_delivery_unavailable"))
    if customer.id in scheduled_customer_ids(session, merchant_id):
        return outcome("already_scheduled", copy.display("remind_already_scheduled", name=name))

    if not force:
        last = last_sent_at(session, merchant_id).get(customer.id)
        merchant = session.get(Merchant, merchant_id)
        freq = merchant.reminder_frequency_days if merchant else MIN_DAYS_BETWEEN_REMINDERS
        if last is not None and now - last < timedelta(days=freq):
            days = (now.date() - last.date()).days
            if days == 0:
                return outcome("confirm_recent", copy.display("remind_recent_today", name=name))
            return outcome("confirm_recent", copy.display("remind_recent", name=name, days=days))
        if customer.promise_date is not None and now.date() <= customer.promise_date:
            when = customer.promise_date.strftime("%A, %d %b").replace(" 0", " ")
            return outcome("confirm_promise", copy.display("remind_promise", name=name, date=when))

    night = is_quiet_hours(now)
    if night and not schedule:
        return outcome("confirm_night", copy.display("remind_night"))

    if dry_run:
        return outcome("ready", copy.display("remind_readback", name=name, amount=group_inr(balance)))

    _skip_drafts_in_open_batches(session, customer.id)
    reminder = draft_reminder(session, merchant, customer, balance, requested_by)
    if night:
        _schedule(session, reminder, now)
        session.commit()
        publish("khata.updated", customer_id=customer.id)
        return outcome("scheduled", copy.display("remind_scheduled", name=name), reminder=reminder)

    if not _deliver(session, reminder):
        session.commit()
        return outcome("delivery_failed", copy.display("remind_delivery_failed", name=name), reminder=reminder)
    session.commit()
    publish("reminder.sent", customer_id=customer.id, reminder_id=reminder.id)
    publish("khata.updated", customer_id=customer.id)
    message_key = "remind_done" if reminder.channel == ReminderChannel.SIMULATED else "remind_sent"
    return outcome("sent", copy.display(message_key), reminder=reminder)


# ---------- Evening batch (R11, R12) ----------


class BatchClosed(Exception):
    """The batch was already approved or skipped."""


@dataclass(frozen=True)
class BatchItem:
    reminder: Reminder
    customer: Customer
    amount: int
    days: int


@dataclass
class BatchView:
    batch: ReminderBatch
    items: list[BatchItem]

    @property
    def count(self) -> int:
        return len(self.items)

    @property
    def total(self) -> int:
        return sum(i.amount for i in self.items)

    @property
    def question(self) -> str:
        return copy.display("batch_ready", count=self.count, total=group_inr(self.total))


def open_batch(session: Session, merchant_id: int, now: datetime | None = None) -> ReminderBatch | None:
    """Tonight's batch that is waiting for approval, if any (only one prepared today counts)."""
    today = (now or now_ist()).date()
    batch = session.exec(
        select(ReminderBatch)
        .where(ReminderBatch.merchant_id == merchant_id, ReminderBatch.status == BatchStatus.PENDING_APPROVAL)
        .order_by(ReminderBatch.prepared_at.desc())
    ).first()
    if batch is None or batch.prepared_at.date() != today:
        return None
    return batch


def batch_view(session: Session, batch: ReminderBatch) -> BatchView:
    """The batch as the shopkeeper sees it now: current balances, people who no longer need it left out."""
    today = now_ist().date()
    statuses = all_statuses(session, batch.merchant_id)
    items: list[BatchItem] = []
    drafts = session.exec(
        select(Reminder).where(Reminder.batch_id == batch.id, Reminder.status == ReminderStatus.DRAFT)
    ).all()
    for r in drafts:
        customer = session.get(Customer, r.customer_id)
        status = statuses.get(customer.id)
        if status is None or status.balance <= 0 or not can_receive_reminders(customer):
            continue
        items.append(BatchItem(r, customer, status.balance, status.days_outstanding(today)))
    items.sort(key=lambda i: (-i.amount * i.days, i.customer.id))
    return BatchView(batch, items)


def _close_batch(session: Session, batch: ReminderBatch, status: BatchStatus) -> None:
    for r in session.exec(select(Reminder).where(Reminder.batch_id == batch.id, Reminder.status == ReminderStatus.DRAFT)):
        _skip(session, r)
    batch.status = status
    session.add(batch)


def prepare_batch(session: Session, merchant_id: int) -> ReminderBatch | None:
    """Build tonight's batch of DRAFT reminders, each with a pay link. None if no one is due.

    An older batch that was never approved is replaced. Commits and emits batch.ready.
    """
    merchant = session.get(Merchant, merchant_id)
    for old in session.exec(
        select(ReminderBatch).where(ReminderBatch.merchant_id == merchant_id,
                                    ReminderBatch.status == BatchStatus.PENDING_APPROVAL)
    ):
        _close_batch(session, old, BatchStatus.SKIPPED)

    candidates = select_batch_candidates(session, merchant_id)
    if not candidates:
        audit.log(session, merchant_id, Actor.SHOPKEEPER, "batch_prepared", count=0, total=0)
        session.commit()
        return None

    batch = ReminderBatch(merchant_id=merchant_id, prepared_at=now_ist(), count=len(candidates),
                          total_amount=sum(c.amount for c in candidates))
    session.add(batch)
    session.flush()
    for c in candidates:
        draft_reminder(session, merchant, c.customer, c.amount, RequestedBy.BATCH, batch.id)
    audit.log(session, merchant_id, Actor.SHOPKEEPER, "batch_prepared", batch_id=batch.id, count=batch.count,
              total=batch.total_amount, customers=[c.customer.display_name for c in candidates])
    session.commit()
    publish("batch.ready", batch_id=batch.id, count=batch.count, total=batch.total_amount)
    return batch


@dataclass
class BatchResult:
    batch: ReminderBatch
    sent: list[Reminder] = field(default_factory=list)
    scheduled: list[Reminder] = field(default_factory=list)
    skipped: list[Reminder] = field(default_factory=list)
    failed: list[Reminder] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.sent) + len(self.scheduled)

    @property
    def total(self) -> int:
        return sum(r.amount for r in self.sent + self.scheduled)

    @property
    def message(self) -> str:
        if self.failed:
            if not self.sent and not self.scheduled:
                return copy.display("batch_delivery_failed")
            simulated = any(r.channel == ReminderChannel.SIMULATED for r in self.sent)
            key = "batch_partial_simulated" if simulated else "batch_partial"
            return copy.display(key, sent=len(self.sent), scheduled=len(self.scheduled), failed=len(self.failed))
        if self.scheduled:
            return copy.display("batch_scheduled", count=len(self.scheduled))
        if not self.sent:
            return copy.display("batch_skipped")
        if all(r.channel == ReminderChannel.SIMULATED for r in self.sent):
            return copy.display("batch_done_simulated", count=len(self.sent))
        return copy.display("batch_done", count=len(self.sent))


def approve_batch(
    session: Session, batch: ReminderBatch, exclude_customer_ids: list[int] | None = None
) -> BatchResult:
    """The shopkeeper approved all or selected reminders. Commits.

    At night the reminders are scheduled for 9 am instead of sent (R14).
    """
    if batch.status != BatchStatus.PENDING_APPROVAL:
        raise BatchClosed()
    exclude = set(exclude_customer_ids or [])
    merchant = session.get(Merchant, batch.merchant_id)
    now = now_ist()
    night = is_quiet_hours(now)
    result = BatchResult(batch)

    drafts = session.exec(
        select(Reminder).where(Reminder.batch_id == batch.id, Reminder.status == ReminderStatus.DRAFT)
    ).all()
    for r in drafts:
        customer = session.get(Customer, r.customer_id)
        if r.customer_id in exclude or not _still_wanted(session, customer, batch.prepared_at):
            _skip(session, r)
            result.skipped.append(r)
            continue
        _refresh_amount(session, merchant, customer, r)
        if night:
            if _delivery_available():
                _schedule(session, r, now)
                result.scheduled.append(r)
            else:
                _fail_delivery(session, r, "WhatsApp API is not fully configured.")
                result.failed.append(r)
        else:
            if _deliver(session, r):
                result.sent.append(r)
            else:
                result.failed.append(r)

    batch.status = BatchStatus.APPROVED if result.count else BatchStatus.SKIPPED
    batch.count = result.count
    batch.total_amount = result.total
    session.add(batch)
    audit.log(session, batch.merchant_id, Actor.SHOPKEEPER, "batch_approved", batch_id=batch.id,
              sent=len(result.sent), scheduled=len(result.scheduled), removed=sorted(exclude),
              total=result.total)
    session.commit()

    for r in result.sent:
        publish("reminder.sent", customer_id=r.customer_id, reminder_id=r.id, batch_id=batch.id)
    publish("batch.sent", batch_id=batch.id, count=result.count, total=result.total,
            scheduled=bool(result.scheduled), customer_ids=[r.customer_id for r in result.sent])
    publish("khata.updated")
    return result


def skip_batch(session: Session, batch: ReminderBatch) -> None:
    """"Aaj nahi": nothing is sent tonight. Commits."""
    if batch.status != BatchStatus.PENDING_APPROVAL:
        raise BatchClosed()
    _close_batch(session, batch, BatchStatus.SKIPPED)
    audit.log(session, batch.merchant_id, Actor.SHOPKEEPER, "batch_skipped", batch_id=batch.id)
    session.commit()
    publish("batch.skipped", batch_id=batch.id)
    publish("khata.updated")


# ---------- Scheduled reminders (sent at 9 am) ----------


def send_due_scheduled(session: Session, now: datetime | None = None) -> int:
    """Send reminders scheduled for a time that has come, unless it is still quiet hours. Commits."""
    now = now or now_ist()
    if is_quiet_hours(now):
        return 0
    due = session.exec(
        select(Reminder).where(Reminder.status == ReminderStatus.SCHEDULED, Reminder.scheduled_for <= now)
    ).all()
    sent: list[Reminder] = []
    for r in due:
        customer = session.get(Customer, r.customer_id)
        if not _still_wanted(session, customer, r.created_at):
            _skip(session, r)
            continue
        _refresh_amount(session, session.get(Merchant, r.merchant_id), customer, r)
        if _deliver(session, r):
            sent.append(r)
    if due:
        session.commit()
    for r in sent:
        publish("reminder.sent", customer_id=r.customer_id, reminder_id=r.id)
    if sent:
        publish("khata.updated")
    return len(sent)
