"""Payment to customer matching (system design 7.4, rule R9): "ask once, then remember".

A UPI payer name is matched automatically only if the payment came through a pay link, or the
shopkeeper has confirmed that exact (normalized) name before. Fuzzy scoring is used only to
choose the best options for the one-tap question. A payment waiting for an answer does not
change any balance.
"""

import re
from dataclasses import dataclass
from datetime import datetime

from rapidfuzz import fuzz
from sqlmodel import Session, select

from app import copy
from app.clock import now_ist
from app.events import publish
from app.models import (
    Actor,
    Customer,
    CustomerMessage,
    Direction,
    EntryKind,
    EntrySource,
    LedgerEntry,
    Merchant,
    PayLink,
    PayLinkStatus,
    Payment,
    PaymentChannel,
    PaymentStatus,
    QrSale,
    Reminder,
    ReminderStatus,
    ReviewKind,
    ReviewStatus,
    ReviewTask,
)
from app.money import group_inr
from app.services import audit
from app.services.khata import all_statuses, customer_status
from app.services.reminders import NOT_SENT_YET, can_receive_reminders, is_quiet_hours

HONORIFICS = {"ji", "bhai", "bhaiya", "sir", "shri", "smt", "mr", "mrs", "ms"}
ASK_THRESHOLD = 0.55
INITIAL_MATCH_FLOOR = 0.7
OPTIONS_IN_QUESTION = 2
SALE = "sale"


def normalize_payer_name(name: str) -> str:
    """'  R  KUMAR ji ' -> 'r kumar'. Lowercase, collapse spaces, drop honorifics and punctuation."""
    cleaned = re.sub(r"[^\w\s]", " ", name.lower())
    tokens = [t for t in cleaned.split() if t not in HONORIFICS]
    return " ".join(tokens)


@dataclass(frozen=True)
class Candidate:
    customer: Customer
    score: float
    name_score: float
    amount_score: float
    last_udhaar: datetime | None = None


def name_score(payer: str, customer: Customer) -> float:
    """Best token_set_ratio against name_latin and aliases, with the "R KUMAR" initial rule."""
    names = [customer.name_latin, *customer.aliases]
    best = max((fuzz.token_set_ratio(payer, normalize_payer_name(n)) for n in names if n), default=0) / 100
    payer_tokens = payer.split()
    first_name = normalize_payer_name(customer.name_latin).split()
    if payer_tokens and len(payer_tokens[0]) == 1 and first_name and first_name[0][0] == payer_tokens[0]:
        best = max(best, INITIAL_MATCH_FLOOR)
    return best


def _last_reminder_amounts(session: Session, merchant_id: int) -> dict[int, int]:
    latest: dict[int, Reminder] = {}
    for r in session.exec(select(Reminder).where(Reminder.merchant_id == merchant_id, Reminder.sent_at.is_not(None))):
        if r.customer_id not in latest or r.sent_at > latest[r.customer_id].sent_at:
            latest[r.customer_id] = r
    return {cid: r.amount for cid, r in latest.items()}


def _last_udhaar_dates(session: Session, merchant_id: int) -> dict[int, object]:
    dates: dict[int, object] = {}
    for e in session.exec(
        select(LedgerEntry).where(LedgerEntry.merchant_id == merchant_id, LedgerEntry.kind == EntryKind.UDHAAR)
    ):
        if e.customer_id not in dates or e.entry_date > dates[e.customer_id]:
            dates[e.customer_id] = e.entry_date
    return dates


def score_candidates(session: Session, merchant_id: int, payer: str, amount: int) -> list[Candidate]:
    """Customers with a balance, best first. Ties go to the customer with the more recent udhaar."""
    statuses = all_statuses(session, merchant_id)
    reminded = _last_reminder_amounts(session, merchant_id)
    recent = _last_udhaar_dates(session, merchant_id)
    result: list[Candidate] = []
    for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id)):
        balance = statuses[c.id].balance
        if balance <= 0:
            continue
        ns = name_score(payer, c)
        if amount == balance or amount == reminded.get(c.id):
            ams = 1.0
        elif amount < balance:
            ams = 0.6
        else:
            ams = 0.0
        result.append(Candidate(c, 0.75 * ns + 0.25 * ams, ns, ams, recent.get(c.id)))
    result.sort(key=lambda cand: (-round(cand.score, 6), -(cand.last_udhaar.toordinal() if cand.last_udhaar else 0), cand.customer.id))
    return result


def soundbox_line(amount: int, matched: bool) -> dict:
    """Rule R17: the Soundbox says the amount received, never a balance or a name."""
    key = "matched" if matched else "other"
    line = copy.SOUNDBOX[key]
    return {
        "amount": amount,
        "display": line["display"].format(amount=group_inr(amount)),
        "speak": line["speak_hi"].format(amount=group_inr(amount)),
        "matched": matched,
    }


def _send_thank_you(session: Session, merchant: Merchant, customer: Customer, amount: int) -> bool:
    if not merchant.auto_thank_you or not can_receive_reminders(customer) or is_quiet_hours():
        return False
    text = copy.thank_you_text(customer.language, customer.greeting_name or customer.display_name,
                               merchant.shop_name, amount)
    session.add(CustomerMessage(merchant_id=merchant.id, customer_id=customer.id, direction=Direction.OUT,
                                text=text, handled=True, created_at=now_ist()))
    return True


def apply_match(session: Session, payment: Payment, customer: Customer, actor: Actor) -> LedgerEntry:
    """Record a matched payment in the khata (step 7 of system design 7.4). Commits."""
    merchant = session.get(Merchant, payment.merchant_id)
    payment.matched_customer_id = customer.id
    payment.status = PaymentStatus.MATCHED
    entry = LedgerEntry(
        merchant_id=payment.merchant_id,
        customer_id=customer.id,
        kind=EntryKind.PAYMENT,
        amount=payment.amount,
        entry_date=payment.paid_at.date(),
        source={
            PaymentChannel.QR: EntrySource.QR,
            PaymentChannel.PAY_LINK: EntrySource.PAY_LINK,
            PaymentChannel.DEMO_LINK: EntrySource.DEMO_LINK,
        }[payment.channel],
        raw_text=payment.payer_name,
        payment_id=payment.id,
    )
    session.add(entry)

    # Remember this payer name for next time (assign a new list so the JSON change is saved).
    normalized = normalize_payer_name(payment.payer_name)
    if normalized and normalized not in customer.upi_names:
        customer.upi_names = [*customer.upi_names, normalized]
    session.add(customer)
    session.add(payment)
    session.flush()

    balance = customer_status(session, customer.id).balance
    # A link is paid when this payment covers it or nothing is due any more. A part payment
    # through a link leaves it open, and the pay page then asks only for what is left.
    for link in session.exec(
        select(PayLink).where(PayLink.customer_id == customer.id, PayLink.status == PayLinkStatus.OPEN)
    ):
        if balance <= 0 or payment.amount >= link.amount:
            link.status = PayLinkStatus.PAID
            session.add(link)
    if balance <= 0:
        for r in session.exec(select(Reminder).where(Reminder.customer_id == customer.id, Reminder.status.in_(NOT_SENT_YET))):
            r.status = ReminderStatus.SKIPPED
            session.add(r)

    thanked = _send_thank_you(session, merchant, customer, payment.amount)
    audit.log(session, payment.merchant_id, actor, "payment_matched", payment_id=payment.id,
              customer_id=customer.id, payer_name=payment.payer_name, amount=payment.amount, balance_after=balance)
    session.commit()
    publish("khata.updated", customer_id=customer.id)
    if thanked:
        publish("customer.message", customer_id=customer.id)
    return entry


@dataclass
class MatchResult:
    payment: Payment
    customer: Customer | None
    review_task: ReviewTask | None

    @property
    def matched(self) -> bool:
        return self.payment.status == PaymentStatus.MATCHED


def record_qr_sale(session: Session, merchant_id: int, amount: int, day) -> None:
    """Every payment to the shop's QR counts in that day's Paytm QR sales (used for loan readiness)."""
    row = session.exec(select(QrSale).where(QrSale.merchant_id == merchant_id, QrSale.sale_date == day)).first()
    if row is None:
        row = QrSale(merchant_id=merchant_id, sale_date=day, amount=0, txn_count=0)
    row.amount += amount
    row.txn_count += 1
    session.add(row)


def receive_payment(
    session: Session,
    merchant_id: int,
    payer_name: str,
    amount: int,
    channel: PaymentChannel = PaymentChannel.QR,
    payer_vpa: str = "",
    pay_link_id: int | None = None,
) -> MatchResult:
    """Save a payment and match it to a customer, or ask the shopkeeper. Commits."""
    payment = Payment(
        merchant_id=merchant_id, channel=channel, payer_name=payer_name.strip(), payer_vpa=payer_vpa.strip(),
        amount=amount, paid_at=now_ist(), status=PaymentStatus.UNMATCHED, pay_link_id=pay_link_id,
    )
    session.add(payment)
    if channel == PaymentChannel.QR:
        record_qr_sale(session, merchant_id, amount, payment.paid_at.date())
    session.flush()
    audit.log(session, merchant_id, Actor.SYSTEM, "payment_received", payment_id=payment.id,
              payer_name=payment.payer_name, amount=amount, channel=channel.value)

    # Link payments already identify the customer.
    if channel in (PaymentChannel.PAY_LINK, PaymentChannel.DEMO_LINK) and pay_link_id is not None:
        link = session.get(PayLink, pay_link_id)
        customer = session.get(Customer, link.customer_id) if link else None
        if customer is not None:
            payment.match_score = 1.0
            apply_match(session, payment, customer, Actor.SYSTEM)
            return MatchResult(payment, customer, None)

    # 2 and 3. A name the shopkeeper confirmed before, for exactly one customer.
    payer = normalize_payer_name(payment.payer_name)
    known = [c for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id)) if payer in c.upi_names]
    if payer and len(known) == 1:
        payment.match_score = 1.0
        apply_match(session, payment, known[0], Actor.SYSTEM)
        return MatchResult(payment, known[0], None)

    # 4 to 6. Score candidates and ask, or treat it as a normal sale.
    candidates = score_candidates(session, merchant_id, payer, amount) if payer else []
    best = candidates[0] if candidates else None
    if best is None or best.score < ASK_THRESHOLD:
        payment.status = PaymentStatus.UNMATCHED
        payment.match_score = best.score if best else 0.0
        session.add(payment)
        session.commit()
        return MatchResult(payment, None, None)

    top = candidates[:OPTIONS_IN_QUESTION]
    payment.status = PaymentStatus.NEEDS_REVIEW
    payment.match_score = best.score
    task = ReviewTask(
        merchant_id=merchant_id,
        kind=ReviewKind.PAYMENT_MATCH,
        question_text=f"₹{group_inr(amount)} {payment.payer_name} se aaya. Kya ye {best.customer.display_name} hai?",
        options=[{"label": c.customer.display_name, "value": f"customer:{c.customer.id}"} for c in top]
        + [{"label": "Normal sale", "value": SALE}],
        payload={"payment_id": payment.id, "customer_id": best.customer.id,
                 "scores": {str(c.customer.id): round(c.score, 3) for c in top}},
    )
    session.add_all([payment, task])
    session.flush()
    audit.log(session, merchant_id, Actor.AI, "payment_match_suggested", payment_id=payment.id,
              review_task_id=task.id, options=[c.customer.display_name for c in top],
              scores=[round(c.score, 3) for c in top])
    session.commit()
    publish("review.created", task_id=task.id, question=task.question_text)
    return MatchResult(payment, None, task)


class AlreadyAnswered(Exception):
    pass


def answer_payment_task(session: Session, task: ReviewTask, value: str) -> Customer | None:
    """The shopkeeper's one-tap answer. Returns the matched customer, or None for a normal sale."""
    if task.status != ReviewStatus.OPEN:
        raise AlreadyAnswered()
    payment = session.get(Payment, task.payload["payment_id"])
    allowed = {o["value"] for o in task.options}
    if value not in allowed:
        raise ValueError(f"not an option: {value}")
    task.status = ReviewStatus.ANSWERED
    task.answer = value
    session.add(task)

    if value == SALE:
        payment.status = PaymentStatus.UNMATCHED
        session.add(payment)
        audit.log(session, task.merchant_id, Actor.SHOPKEEPER, "payment_marked_sale", payment_id=payment.id,
                  review_task_id=task.id)
        session.commit()
        publish("khata.updated")
        return None

    customer = session.get(Customer, int(value.split(":", 1)[1]))
    audit.log(session, task.merchant_id, Actor.SHOPKEEPER, "payment_match_confirmed", payment_id=payment.id,
              review_task_id=task.id, customer_id=customer.id)
    apply_match(session, payment, customer, Actor.SHOPKEEPER)
    return customer
