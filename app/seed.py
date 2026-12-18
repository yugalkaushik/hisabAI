"""Demo data (docs/context.md section 4).

An established shop that has used HisabAI for about 50 days. Every date is relative to
now_ist(), so the demo looks the same on any day. Expected numbers right after seeding are
listed in context.md section 4.7 and checked by tests/test_seed_numbers.py.

Assumptions (also listed in README):
- Background udhaar (the 300 and 520 entries) is dated 4 to 30 days ago and the paired old udhaar
  36 to 50 days ago, both inside the ranges in the docs, so FIFO always clears the paired entry first.
- Background names avoid any first name starting with "R" and anything close to "Golu", so the
  "R KUMAR" question and the "new customer Golu" scan row behave as in the demo script.
"""

import random
import secrets
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app import copy
from app.clock import IST, now_ist
from app.config import settings
from app.db import reset_db
from app.models import (
    Customer,
    CustomerMessage,
    Direction,
    EntryKind,
    EntrySource,
    LedgerEntry,
    Merchant,
    Payable,
    PayLink,
    Payment,
    PaymentChannel,
    PaymentStatus,
    QrSale,
    Reminder,
    ReminderChannel,
    ReminderStatus,
    ReplyIntent,
    RequestedBy,
    Supplier,
)
from app.services.matching import normalize_payer_name
from app.services.paylinks import pay_link_url
from app.services.replies import promise_note

SEED = 42
KHATA_AGE_DAYS = 50

# Diwali dates used for the pre-Diwali sales bump.
DIWALI = {
    2024: date(2024, 11, 1),
    2025: date(2025, 10, 21),
    2026: date(2026, 11, 8),
    2027: date(2027, 10, 29),
    2028: date(2028, 10, 17),
}


@dataclass
class NamedCustomer:
    display_name: str
    name_latin: str
    name_native: str
    greeting_name: str
    aliases: list[str]
    upi_names: list[str]
    opt_in: bool
    # (kind, amount, days_ago, source, payer_name_for_qr)
    history: list[tuple[EntryKind, int, int, EntrySource, str]] = field(default_factory=list)


U, P = EntryKind.UDHAAR, EntryKind.PAYMENT
PHOTO, VOICE, MANUAL, QR = EntrySource.PHOTO, EntrySource.VOICE, EntrySource.MANUAL, EntrySource.QR

NAMED: list[NamedCustomer] = [
    NamedCustomer("Ramesh doodh wala", "Ramesh Kumar", "रमेश दूध वाला", "Ramesh ji",
                  ["doodh wala", "Ramesh dudh"], [], True,
                  [(U, 700, 15, PHOTO, ""), (U, 500, 6, VOICE, "")]),
    NamedCustomer("Ramesh Sharma (2nd floor)", "Ramesh Sharma", "रमेश शर्मा", "Ramesh ji",
                  ["Ramesh 2nd floor"], ["ramesh sharma"], True,
                  [(U, 650, 9, PHOTO, "")]),
    NamedCustomer("Sunita aunty", "Sunita Verma", "सुनीता आंटी", "Sunita ji",
                  ["Sunita", "Verma aunty"], ["sunita verma"], True,
                  [(U, 1480, 20, PHOTO, ""), (P, 500, 8, QR, "SUNITA VERMA")]),
    NamedCustomer("Pappu chai wala", "Pradeep Gupta", "पप्पू चाय वाला", "Pradeep ji",
                  ["Pappu", "Pappu chai"], [], False,
                  [(U, 1200, 40, PHOTO, ""), (U, 1150, 25, PHOTO, "")]),
    NamedCustomer("Arif bhai", "Mohammad Arif", "आरिफ़ भाई", "Arif ji",
                  ["Arif", "Mohd Arif"], ["mohd arif"], True,
                  [(U, 860, 11, VOICE, "")]),
    NamedCustomer("Kavita madam", "Kavita Singh", "कविता मैडम", "Kavita ji",
                  ["Kavita"], [], False,
                  [(U, 450, 7, PHOTO, "")]),
    NamedCustomer("Gupta ji medical", "Anil Gupta", "गुप्ता जी मेडिकल", "Gupta ji",
                  ["Gupta ji", "medical wale"], ["anil gupta"], True,
                  [(U, 3100, 22, PHOTO, "")]),
    NamedCustomer("Neha didi", "Neha Mishra", "नेहा दीदी", "Neha ji",
                  ["Neha"], [], True,
                  [(U, 300, 2, VOICE, "")]),
    NamedCustomer("Raju driver", "Raju Prasad", "राजू ड्राइवर", "Raju ji",
                  ["Raju"], [], True,
                  [(U, 1150, 12, PHOTO, "")]),
    NamedCustomer("Shabana ji", "Shabana Khan", "शबाना जी", "Shabana ji",
                  ["Shabana"], ["shabana khan"], True,
                  [(U, 720, 5, VOICE, "")]),
    NamedCustomer("Deepak bhaiya", "Deepak Yadav", "दीपक भैया", "Deepak ji",
                  ["Deepak"], [], True,
                  [(U, 640, 10, PHOTO, ""), (P, 200, 4, MANUAL, "")]),
    NamedCustomer("Vikas tuition", "Vikas Tiwari", "विकास ट्यूशन", "Vikas ji",
                  ["Vikas"], ["vikas tiwari"], True,
                  [(U, 900, 28, PHOTO, ""), (P, 900, 14, QR, "VIKAS TIWARI")]),
]

# (nickname shown in khata, real name, nickname in Devanagari)
BACKGROUND: list[tuple[str, str, str]] = [
    ("Sonu", "Sandeep Pandey", "सोनू"),
    ("Monu", "Manoj Tripathi", "मोनू"),
    ("Bablu", "Brijesh Chauhan", "बबलू"),
    ("Guddi", "Geeta Saxena", "गुड्डी"),
    ("Lalit", "Lalit Srivastava", "ललित"),
    ("Anita", "Anita Dubey", "अनीता"),
    ("Sanjay", "Sanjay Awasthi", "संजय"),
    ("Pinky", "Priya Bajpai", "पिंकी"),
    ("Chintu", "Chandan Nigam", "चिंटू"),
    ("Bunty", "Bhupendra Shukla", "बंटी"),
    ("Munna", "Mukesh Pathak", "मुन्ना"),
    ("Chhotu", "Chetan Dixit", "छोटू"),
    ("Dolly", "Divya Kashyap", "डॉली"),
    ("Pintu", "Pankaj Agnihotri", "पिंटू"),
    ("Sweety", "Swati Chauhan", "स्वीटी"),
    ("Tinku", "Tarun Pandey", "टिंकू"),
    ("Lucky", "Lokesh Tripathi", "लकी"),
    ("Babli", "Babita Saxena", "बबली"),
    ("Bittu", "Bharat Srivastava", "बिट्टू"),
    ("Nikki", "Nisha Dubey", "निक्की"),
    ("Happy", "Harish Awasthi", "हैप्पी"),
    ("Mithu", "Mohit Bajpai", "मिट्ठू"),
    ("Jolly", "Jyoti Nigam", "जॉली"),
    ("Kallu", "Kamlesh Shukla", "कल्लू"),
    ("Ammu", "Amit Pathak", "अम्मू"),
    ("Titu", "Tushar Dixit", "टीटू"),
    ("Dabbu", "Dinesh Kashyap", "डब्बू"),
    ("Sheetal", "Sheetal Agnihotri", "शीतल"),
    ("Usha", "Usha Pandey", "उषा"),
    ("Kishu", "Kishore Tripathi", "किशु"),
]

# Past repayments on background customers (context.md 4.4): QR 4,800 + cash 8,200 = 13,000.
BACKGROUND_QR_PAYMENTS = [400, 500, 600, 700, 450, 650, 800, 700]
BACKGROUND_CASH_PAYMENTS = [500, 600, 700, 800, 550, 650, 750, 900, 600, 700, 800, 650]

SUPPLIERS = [
    # (name, amount, due in days, bill number)
    ("Agarwal Traders", 12_400, 3, "AT-2291"),
    ("Shree Dairy", 8_600, 6, "SD-1187"),
    ("Lucknow Oil Depot", 10_000, 12, "LOD-604"),
]

LAST_FULL_MONTHS_TOTAL = 2_50_000


def _at(d: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(d, time(hh, mm), IST)


def _fake_phone(n: int) -> str:
    return f"+919000000{n:03d}"


def _vpa(name_latin: str) -> str:
    first, *rest = name_latin.lower().split()
    return f"{first}.{rest[0][0] if rest else 'x'}@demo"


def _add_qr_payment(
    session: Session, merchant: Merchant, customer: Customer, amount: int, on: date, payer: str
) -> Payment:
    payment = Payment(
        merchant_id=merchant.id,
        channel=PaymentChannel.QR,
        payer_name=payer,
        payer_vpa=_vpa(customer.name_latin),
        amount=amount,
        paid_at=_at(on, 18, 15),
        matched_customer_id=customer.id,
        match_score=1.0,
        status=PaymentStatus.MATCHED,
        created_at=_at(on, 18, 15),
    )
    session.add(payment)
    session.flush()
    return payment


def _seed_named(session: Session, merchant: Merchant, today: date) -> dict[str, Customer]:
    by_name: dict[str, Customer] = {}
    for index, spec in enumerate(NAMED, start=1):
        phone = _fake_phone(index)
        if index == 1 and settings.DEMO_CUSTOMER_PHONE:
            phone = settings.DEMO_CUSTOMER_PHONE
        customer = Customer(
            merchant_id=merchant.id,
            display_name=spec.display_name,
            name_latin=spec.name_latin,
            name_native=spec.name_native,
            greeting_name=spec.greeting_name,
            aliases=list(spec.aliases),
            upi_names=list(spec.upi_names),
            phone=phone,
            language="hi-IN",
            whatsapp_opt_in=spec.opt_in,
            opt_in_at=_at(merchant.khata_started_on, 11) if spec.opt_in else None,
            created_at=_at(merchant.khata_started_on, 10),
        )
        session.add(customer)
        session.flush()
        by_name[spec.display_name] = customer

        for kind, amount, days_ago, source, payer in spec.history:
            on = today - timedelta(days=days_ago)
            payment_id = None
            if source == QR:
                payment_id = _add_qr_payment(session, merchant, customer, amount, on, payer).id
            session.add(
                LedgerEntry(
                    merchant_id=merchant.id,
                    customer_id=customer.id,
                    kind=kind,
                    amount=amount,
                    entry_date=on,
                    source=source,
                    raw_text="cash" if source == MANUAL else "",
                    payment_id=payment_id,
                    created_at=_at(on, 11, 30),
                )
            )
    return by_name


def _seed_background(session: Session, merchant: Merchant, today: date, rng: random.Random) -> None:
    customers: list[Customer] = []
    for offset, (nick, real, native) in enumerate(BACKGROUND):
        first = real.split()[0]
        customer = Customer(
            merchant_id=merchant.id,
            display_name=nick,
            name_latin=real,
            name_native=native,
            greeting_name=f"{first} ji",
            aliases=[first] if first != nick else [],
            upi_names=[],
            phone=_fake_phone(13 + offset),
            whatsapp_opt_in=False,
            created_at=_at(merchant.khata_started_on, 10),
        )
        session.add(customer)
        customers.append(customer)
    session.flush()

    # Current udhaar: 20 x 300 and 10 x 520 = 11,200.
    for i, customer in enumerate(customers):
        amount = 300 if i < 20 else 520
        on = today - timedelta(days=rng.randint(4, 30))
        session.add(
            LedgerEntry(
                merchant_id=merchant.id, customer_id=customer.id, kind=EntryKind.UDHAAR,
                amount=amount, entry_date=on, source=PHOTO, created_at=_at(on, 12),
            )
        )

    # Past repayments, each paired with an older udhaar of the same amount.
    payers = rng.sample(customers, 20)
    amounts = [(a, True) for a in BACKGROUND_QR_PAYMENTS] + [(a, False) for a in BACKGROUND_CASH_PAYMENTS]
    for customer, (amount, via_qr) in zip(payers, amounts):
        old = today - timedelta(days=rng.randint(36, 50))
        paid_on = today - timedelta(days=rng.randint(1, 29))
        session.add(
            LedgerEntry(
                merchant_id=merchant.id, customer_id=customer.id, kind=EntryKind.UDHAAR,
                amount=amount, entry_date=old, source=PHOTO, created_at=_at(old, 12),
            )
        )
        payment_id = None
        if via_qr:
            payer = customer.name_latin.upper()
            payment_id = _add_qr_payment(session, merchant, customer, amount, paid_on, payer).id
            customer.upi_names = sorted({*customer.upi_names, normalize_payer_name(payer)})
        session.add(
            LedgerEntry(
                merchant_id=merchant.id, customer_id=customer.id, kind=EntryKind.PAYMENT,
                amount=amount, entry_date=paid_on, source=QR if via_qr else MANUAL,
                raw_text="" if via_qr else "cash", payment_id=payment_id, created_at=_at(paid_on, 18),
            )
        )


def _seed_reminder_history(
    session: Session, merchant: Merchant, customers: dict[str, Customer], today: date
) -> None:
    def sent_reminder(customer: Customer, amount: int, days_ago: int) -> Reminder:
        sent_at = _at(today - timedelta(days=days_ago), 19, 30)
        link = PayLink(
            merchant_id=merchant.id, customer_id=customer.id, token=secrets.token_urlsafe(16),
            amount=amount, created_at=sent_at,
        )
        session.add(link)
        session.flush()
        text = copy.reminder_text(customer.language, customer.greeting_name, merchant.shop_name,
                                  amount, pay_link_url(link.token))
        reminder = Reminder(
            merchant_id=merchant.id, customer_id=customer.id, amount=amount, language=customer.language,
            message_text=text, channel=ReminderChannel.SIMULATED, status=ReminderStatus.SENT,
            sent_at=sent_at, pay_link_id=link.id, requested_by=RequestedBy.TAP, created_at=sent_at,
        )
        session.add(reminder)
        session.flush()
        link.reminder_id = reminder.id
        session.add(
            CustomerMessage(
                merchant_id=merchant.id, customer_id=customer.id, direction=Direction.OUT,
                text=text, handled=True, created_at=sent_at,
            )
        )
        return reminder

    sent_reminder(customers["Gupta ji medical"], 3100, days_ago=3)

    raju = customers["Raju driver"]
    sent_reminder(raju, 1150, days_ago=6)
    promise = today + timedelta(days=4)
    raju.promise_date = promise
    note = promise_note(raju.display_name, promise)
    session.add(
        CustomerMessage(
            merchant_id=merchant.id, customer_id=raju.id, direction=Direction.IN,
            text="4 din mein de dunga", intent=ReplyIntent.PROMISE_TO_PAY, promise_date=promise,
            note_for_shopkeeper=note, handled=True, created_at=_at(today - timedelta(days=6), 20, 5),
        )
    )


def _seed_suppliers(session: Session, merchant: Merchant, today: date) -> None:
    for name, amount, due_in, bill_no in SUPPLIERS:
        supplier = Supplier(merchant_id=merchant.id, name=name)
        session.add(supplier)
        session.flush()
        due = today + timedelta(days=due_in)
        bill_date = due - timedelta(days=15)
        session.add(
            Payable(
                merchant_id=merchant.id, supplier_id=supplier.id, bill_number=bill_no,
                bill_date=bill_date, amount=amount, due_date=due, created_at=_at(bill_date, 16),
            )
        )


def _month_starts(today: date, months_back: int) -> list[date]:
    """First day of each of the last `months_back` full months plus the current month, oldest first."""
    starts = []
    y, m = today.year, today.month
    for _ in range(months_back + 1):
        starts.insert(0, date(y, m, 1))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return starts


def _raw_day(d: date, rng: random.Random) -> int:
    base = rng.randint(10_000, 12_000) if d.weekday() == 6 else rng.randint(6_000, 9_000)
    diwali = DIWALI.get(d.year)
    if diwali and diwali - timedelta(days=10) <= d < diwali:
        base = int(base * 1.4)
    return base


def _scale_to(raw: list[int], target: int) -> list[int]:
    """Scale day values so they add up to exactly `target`, in steps of 10 rupees."""
    total = sum(raw)
    scaled = [int(round(r * target / total / 10)) * 10 for r in raw]
    scaled[scaled.index(max(scaled))] += target - sum(scaled)
    return scaled


def _seed_qr_sales(session: Session, merchant: Merchant, today: date, rng: random.Random) -> None:
    starts = _month_starts(today, 6)
    for i, start in enumerate(starts):
        current = i == len(starts) - 1
        last_day = today - timedelta(days=1) if current else date(
            start.year, start.month, monthrange(start.year, start.month)[1]
        )
        days = [start + timedelta(days=n) for n in range((last_day - start).days + 1)]
        if not days:
            continue
        raw = [_raw_day(d, rng) for d in days]
        if current:
            amounts = [round(r / 10) * 10 for r in raw]
        elif i >= len(starts) - 4:  # the last 3 full months
            amounts = _scale_to(raw, LAST_FULL_MONTHS_TOTAL)
        else:
            amounts = _scale_to(raw, rng.randint(2_200, 2_400) * 100)
        for d, amount in zip(days, amounts):
            session.add(
                QrSale(merchant_id=merchant.id, sale_date=d, amount=amount, txn_count=rng.randint(8, 25))
            )


def seed_demo(session: Session, now: datetime | None = None) -> Merchant:
    """Insert the full demo dataset into an empty database."""
    now = now or now_ist()
    today = now.date()
    rng = random.Random(SEED)

    merchant = Merchant(
        shop_name="Sharma Kirana Store",
        owner_name="Rajesh Sharma",
        phone="+919000000000",
        city="Lucknow",
        language="hi-IN",
        upi_vpa="sharmakirana@demo",
        auto_thank_you=True,
        khata_started_on=today - timedelta(days=KHATA_AGE_DAYS),
        created_at=_at(today - timedelta(days=KHATA_AGE_DAYS), 10),
    )
    session.add(merchant)
    session.flush()

    named = _seed_named(session, merchant, today)
    _seed_background(session, merchant, today, rng)
    _seed_reminder_history(session, merchant, named, today)
    _seed_suppliers(session, merchant, today)
    _seed_qr_sales(session, merchant, today, rng)
    session.commit()
    session.refresh(merchant)
    return merchant


def seed_shop(session: Session, now: datetime | None = None) -> Merchant:
    """Only the shop itself, from .env. No customers, sales or suppliers: the shopkeeper adds them."""
    now = now or now_ist()
    merchant = Merchant(
        shop_name=settings.SHOP_NAME.strip() or "Meri Dukaan",
        owner_name=settings.OWNER_NAME.strip(),
        city=settings.SHOP_CITY.strip(),
        language="hi-IN",
        auto_thank_you=True,
        khata_started_on=now.date(),
        created_at=now,
    )
    session.add(merchant)
    session.commit()
    session.refresh(merchant)
    return merchant


def seed_initial(session: Session, now: datetime | None = None) -> Merchant:
    """What an empty database starts with: the sample shop only when SAMPLE_DATA=true."""
    return seed_demo(session, now) if settings.SAMPLE_DATA else seed_shop(session, now)


def seed_startup(session: Session, now: datetime | None = None) -> Merchant:
    """Initialize an empty shop and optionally add the repeatable showcase records."""
    merchant = session.exec(select(Merchant).order_by(Merchant.id)).first()
    if merchant is None:
        merchant = seed_initial(session, now)
    if settings.SHOWCASE_DATA:
        merchant = seed_showcase(session, now)
    return merchant


def seed_showcase(session: Session, now: datetime | None = None) -> Merchant:
    """Add a small, repeatable showcase dataset without removing existing shop data."""
    now = now or now_ist()
    today = now.date()
    merchant = session.exec(select(Merchant).order_by(Merchant.id)).first()
    if merchant is None:
        merchant = seed_shop(session, now)

    merchant.khata_started_on = min(merchant.khata_started_on, today - timedelta(days=KHATA_AGE_DAYS))
    session.add(merchant)

    specs = [
        NamedCustomer(
            "Ramesh Kumar", "Ramesh Kumar", "रमेश कुमार", "Ramesh ji",
            ["Ramesh", "Ramesh Kumar"], ["ramesh kumar"], True,
            [(U, 2500, 14, PHOTO, ""), (P, 1000, 10, QR, "RAMESH KUMAR")],
        ),
        NamedCustomer(
            "Sunita Verma", "Sunita Verma", "सुनीता वर्मा", "Sunita ji",
            ["Sunita", "Sunita Verma"], ["sunita verma"], True,
            [(U, 1000, 12, PHOTO, ""), (P, 600, 8, MANUAL, "")],
        ),
        NamedCustomer(
            "Arif Khan", "Arif Khan", "आरिफ़ ख़ान", "Arif ji",
            ["Arif", "Arif Khan"], ["arif khan"], False,
            [(U, 500, 2, VOICE, "")],
        ),
        NamedCustomer(
            "Neha Sharma", "Neha Sharma", "नेहा शर्मा", "Neha ji",
            ["Neha", "Neha Sharma"], ["neha sharma"], True,
            [(U, 1200, 15, PHOTO, ""), (P, 250, 12, MANUAL, "")],
        ),
        NamedCustomer(
            "Vikas Yadav", "Vikas Yadav", "विकास यादव", "Vikas ji",
            ["Vikas", "Vikas Yadav"], ["vikas yadav"], False,
            [(U, 850, 10, VOICE, "")],
        ),
        NamedCustomer(
            "Kavita Singh", "Kavita Singh", "कविता सिंह", "Kavita ji",
            ["Kavita", "Kavita Singh"], ["kavita singh"], False,
            [(U, 700, 6, PHOTO, "")],
        ),
    ]
    existing = {
        customer.display_name: customer
        for customer in session.exec(select(Customer).where(Customer.merchant_id == merchant.id))
    }
    legacy_names = {
        "Demo Ramesh": (specs[0], "Ramesh Demo"),
        "Demo Sunita": (specs[1], "Sunita Demo"),
        "Demo Arif": (specs[2], "Arif Demo"),
    }
    for old_name, (spec, old_latin_name) in legacy_names.items():
        customer = existing.get(old_name)
        if customer is None or customer.name_latin != old_latin_name:
            continue
        if spec.display_name in existing:
            raise ValueError(f"Cannot rename showcase customer {old_name}: {spec.display_name} already exists.")
        customer.display_name = spec.display_name
        customer.name_latin = spec.name_latin
        customer.name_native = spec.name_native
        customer.greeting_name = spec.greeting_name
        customer.aliases = list(spec.aliases)
        customer.upi_names = list(spec.upi_names)
        customer.whatsapp_opt_in = spec.opt_in
        if spec.opt_in and customer.opt_in_at is None:
            customer.opt_in_at = _at(merchant.khata_started_on, 11)
        if old_name == "Demo Ramesh" and settings.DEMO_CUSTOMER_PHONE:
            customer.phone = settings.DEMO_CUSTOMER_PHONE
        session.add(customer)
        existing.pop(old_name)
        existing[spec.display_name] = customer
        if old_name == "Demo Ramesh":
            payments = session.exec(select(Payment).where(Payment.matched_customer_id == customer.id)).all()
            for payment in payments:
                if payment.payer_name == "RAMESH DEMO":
                    payment.payer_name = "RAMESH KUMAR"
                    payment.payer_vpa = _vpa(customer.name_latin)
                    session.add(payment)

    showcase_customers: dict[str, Customer] = {}
    for index, spec in enumerate(specs, start=901):
        customer = existing.get(spec.display_name)
        if customer is None:
            phone = settings.DEMO_CUSTOMER_PHONE if spec.display_name == "Ramesh Kumar" else ""
            customer = Customer(
                merchant_id=merchant.id,
                display_name=spec.display_name,
                name_latin=spec.name_latin,
                name_native=spec.name_native,
                greeting_name=spec.greeting_name,
                aliases=list(spec.aliases),
                upi_names=list(spec.upi_names),
                phone=phone or _fake_phone(index),
                language="hi-IN",
                whatsapp_opt_in=spec.opt_in,
                opt_in_at=_at(merchant.khata_started_on, 11) if spec.opt_in else None,
                created_at=_at(merchant.khata_started_on, 10),
            )
            session.add(customer)
            session.flush()
            for kind, amount, days_ago, source, payer in spec.history:
                on = today - timedelta(days=days_ago)
                payment_id = None
                if source == QR:
                    payment_id = _add_qr_payment(session, merchant, customer, amount, on, payer).id
                session.add(
                    LedgerEntry(
                        merchant_id=merchant.id,
                        customer_id=customer.id,
                        kind=kind,
                        amount=amount,
                        entry_date=on,
                        source=source,
                        raw_text="cash" if source == MANUAL else "",
                        payment_id=payment_id,
                        created_at=_at(on, 11, 30),
                    )
                )
        elif spec.display_name == "Ramesh Kumar" and settings.DEMO_CUSTOMER_PHONE:
            customer.phone = settings.DEMO_CUSTOMER_PHONE
            session.add(customer)
        showcase_customers[spec.display_name] = customer

    ramesh = showcase_customers["Ramesh Kumar"]
    extra_payment = session.exec(
        select(LedgerEntry).where(
            LedgerEntry.merchant_id == merchant.id,
            LedgerEntry.customer_id == ramesh.id,
            LedgerEntry.raw_text == "showcase:paytm-repayment",
        )
    ).first()
    if extra_payment is None:
        paid_on = today - timedelta(days=5)
        payment = _add_qr_payment(session, merchant, ramesh, 500, paid_on, "RAMESH KUMAR")
        session.add(
            LedgerEntry(
                merchant_id=merchant.id,
                customer_id=ramesh.id,
                kind=P,
                amount=500,
                entry_date=paid_on,
                source=QR,
                raw_text="showcase:paytm-repayment",
                payment_id=payment.id,
                created_at=_at(paid_on, 18),
            )
        )

    for index, start in enumerate(_month_starts(today, 6)[:-1]):
        sale_date = start + timedelta(days=14)
        existing_sale = session.exec(
            select(QrSale).where(QrSale.merchant_id == merchant.id, QrSale.sale_date == sale_date)
        ).first()
        if existing_sale is None:
            session.add(
                QrSale(
                    merchant_id=merchant.id,
                    sale_date=sale_date,
                    amount=250_000 if index >= 3 else 230_000,
                    txn_count=20,
                )
            )

    supplier = session.exec(
        select(Supplier).where(Supplier.merchant_id == merchant.id, Supplier.name == "Demo Supplier")
    ).first()
    named_supplier = session.exec(
        select(Supplier).where(Supplier.merchant_id == merchant.id, Supplier.name == "Agarwal Traders")
    ).first()
    if supplier is not None and named_supplier is None:
        supplier.name = "Agarwal Traders"
        session.add(supplier)
        named_supplier = supplier
    supplier = named_supplier
    if supplier is None:
        supplier = Supplier(merchant_id=merchant.id, name="Demo Supplier")
        session.add(supplier)
        session.flush()

    bill = session.exec(
        select(Payable).where(Payable.merchant_id == merchant.id, Payable.bill_number == "DEMO-001")
    ).first()
    if bill is None:
        session.add(
            Payable(
                merchant_id=merchant.id,
                supplier_id=supplier.id,
                bill_number="DEMO-001",
                bill_date=today - timedelta(days=10),
                amount=31_000,
                due_date=today + timedelta(days=3),
            )
        )

    session.commit()
    session.refresh(merchant)
    return merchant


def reset_and_seed(engine: Engine, now: datetime | None = None) -> None:
    """Drop everything and start again (used by 'Reset')."""
    reset_db(engine)
    with Session(engine) as session:
        seed_initial(session, now)
