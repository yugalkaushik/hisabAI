"""Balances and udhaar age (rules R2 and R3). Plain Python, no AI."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date

from sqlmodel import Session, select

from app.models import Customer, EntryKind, EntryStatus, LedgerEntry


@dataclass(frozen=True)
class CustomerStatus:
    customer_id: int
    balance: int
    oldest_unpaid: date | None  # None when nothing is owed

    def days_outstanding(self, today: date) -> int:
        if self.oldest_unpaid is None:
            return 0
        return max(0, (today - self.oldest_unpaid).days)


def summarize_entries(entries: Iterable[LedgerEntry]) -> tuple[int, date | None]:
    """Return (balance, oldest unpaid udhaar date).

    Balance = confirmed UDHAAR - confirmed PAYMENT + ADJUST (R2). NEEDS_REVIEW rows are ignored.
    Payments (and negative adjustments) pay off the oldest udhaar first (FIFO, R3).
    """
    confirmed = sorted(
        (e for e in entries if e.status == EntryStatus.CONFIRMED),
        key=lambda e: (e.entry_date, e.id or 0),
    )
    debits: list[list] = []  # [entry_date, remaining amount]
    credit = 0
    for e in confirmed:
        if e.kind == EntryKind.UDHAAR:
            debits.append([e.entry_date, e.amount])
        elif e.kind == EntryKind.PAYMENT:
            credit += e.amount
        elif e.kind == EntryKind.ADJUST:
            if e.amount >= 0:
                debits.append([e.entry_date, e.amount])
            else:
                credit += -e.amount

    balance = sum(d[1] for d in debits) - credit
    if balance <= 0:
        return balance, None

    for d in debits:
        if credit <= 0:
            break
        take = min(credit, d[1])
        d[1] -= take
        credit -= take
    oldest = next((d[0] for d in debits if d[1] > 0), None)
    return balance, oldest


def all_statuses(session: Session, merchant_id: int) -> dict[int, CustomerStatus]:
    """Status of every customer of the merchant (customers with no entries get balance 0)."""
    grouped: dict[int, list[LedgerEntry]] = defaultdict(list)
    for entry in session.exec(select(LedgerEntry).where(LedgerEntry.merchant_id == merchant_id)):
        grouped[entry.customer_id].append(entry)

    result: dict[int, CustomerStatus] = {}
    for customer_id in session.exec(select(Customer.id).where(Customer.merchant_id == merchant_id)):
        balance, oldest = summarize_entries(grouped.get(customer_id, []))
        result[customer_id] = CustomerStatus(customer_id, balance, oldest)
    return result


def customer_status(session: Session, customer_id: int) -> CustomerStatus:
    entries = session.exec(select(LedgerEntry).where(LedgerEntry.customer_id == customer_id)).all()
    balance, oldest = summarize_entries(entries)
    return CustomerStatus(customer_id, balance, oldest)


def outstanding(statuses: dict[int, CustomerStatus]) -> tuple[int, int]:
    """(total udhaar outstanding, number of customers who owe money)."""
    owing = [s.balance for s in statuses.values() if s.balance > 0]
    return sum(owing), len(owing)
