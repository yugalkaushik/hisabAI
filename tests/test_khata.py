from datetime import date

from app.models import EntryKind, EntrySource, EntryStatus, LedgerEntry
from app.services.khata import summarize_entries

U, P, A = EntryKind.UDHAAR, EntryKind.PAYMENT, EntryKind.ADJUST


def entry(i, kind, amount, d, status=EntryStatus.CONFIRMED):
    return LedgerEntry(
        id=i, merchant_id=1, customer_id=1, kind=kind, amount=amount,
        entry_date=d, source=EntrySource.MANUAL, status=status,
    )


def test_balance_ignores_needs_review_and_applies_adjust():
    rows = [
        entry(1, U, 700, date(2026, 12, 3)),
        entry(2, U, 500, date(2026, 12, 12)),
        entry(3, U, 9999, date(2026, 12, 13), EntryStatus.NEEDS_REVIEW),
        entry(4, P, 300, date(2026, 12, 14)),
        entry(5, A, -50, date(2026, 12, 15)),
        entry(6, A, 20, date(2026, 12, 16)),
    ]
    balance, _ = summarize_entries(rows)
    assert balance == 700 + 500 - 300 - 50 + 20


def test_fifo_age_moves_when_oldest_is_paid():
    rows = [entry(1, U, 700, date(2026, 12, 3)), entry(2, U, 500, date(2026, 12, 12))]
    assert summarize_entries(rows) == (1200, date(2026, 12, 3))

    rows.append(entry(3, P, 1000, date(2026, 12, 18)))  # clears 700, 200 of the 500
    assert summarize_entries(rows) == (200, date(2026, 12, 12))


def test_zero_or_negative_balance_has_no_age():
    rows = [entry(1, U, 900, date(2026, 11, 20)), entry(2, P, 900, date(2026, 12, 4))]
    assert summarize_entries(rows) == (0, None)
