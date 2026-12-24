"""Loan readiness screen and API (system design 7.7, rules R21 to R23, demo step 11)."""

from datetime import date, timedelta

from sqlmodel import Session, select

from app.models import (
    AuditEvent, EntryKind, EntrySource, LedgerEntry, LoanScoreSnapshot, Payable, PaymentChannel, Supplier,
)
from app.services.loan import actionable_guidance, compute_readiness, kfs_rows, record_snapshot, score_trend
from app.services.matching import receive_payment
from app.services.paylinks import create_pay_link
from tests.test_matching import cust, mid

TODAY = date(2026, 12, 18)


def add_bill(session: Session, amount: int, due_in: int = 10) -> None:
    supplier = session.exec(select(Supplier)).first()
    session.add(Payable(merchant_id=mid(session), supplier_id=supplier.id, bill_date=TODAY, amount=amount,
                        due_date=TODAY + timedelta(days=due_in)))
    session.commit()


def add_udhaar(session: Session, name: str, amount: int) -> None:
    session.add(LedgerEntry(merchant_id=mid(session), customer_id=cust(session, name).id, kind=EntryKind.UDHAAR,
                            amount=amount, entry_date=TODAY, source=EntrySource.MANUAL))
    session.commit()


def test_seeded_shop_is_sized_by_sales(session):
    r = compute_readiness(session, mid(session))
    assert (r.from_sales, r.from_cash_gap, r.cap, r.sized_by) == (50_000, 26_410, 1_25_000, "sales")
    assert r.expected_collections_30d == 8_991 and r.suggested_loan == 50_000


def test_big_bills_size_the_loan_by_cash_gap(session):
    add_bill(session, 80_000)
    r = compute_readiness(session, mid(session))
    assert r.payables_due_30d == 1_11_000 and r.cash_gap == 1_02_009
    assert (r.sized_by, r.suggested_loan) == ("cash_gap", 1_20_000)  # 1,22,410 rounded down to 5,000
    add_bill(session, 50_000)
    assert compute_readiness(session, mid(session)).suggested_loan == 1_25_000  # capped at half of monthly sales


def test_bills_due_later_than_30_days_do_not_count(session):
    add_bill(session, 80_000, due_in=45)
    assert compute_readiness(session, mid(session)).payables_due_30d == 31_000


def test_fake_udhaar_never_raises_the_loan(session):
    """R21: self-written khata numbers can only lower the expected gap, never grow the loan."""
    add_bill(session, 80_000)
    before = compute_readiness(session, mid(session)).suggested_loan
    add_udhaar(session, "Pappu chai wala", 50_000)
    after = compute_readiness(session, mid(session))
    assert after.suggested_loan <= before


def test_demo_pay_link_repayment_is_not_paytm_verified(session):
    customer = cust(session, "Ramesh doodh wala")
    link = create_pay_link(session, mid(session), customer.id, 1000)
    before = compute_readiness(session, mid(session))

    result = receive_payment(
        session, mid(session), "SOMEONE ELSE", 1000, PaymentChannel.DEMO_LINK, pay_link_id=link.id,
    )
    after = compute_readiness(session, mid(session))

    assert result.matched and result.customer.id == customer.id
    entry = session.exec(select(LedgerEntry).where(LedgerEntry.payment_id == result.payment.id)).one()
    assert entry.source == EntrySource.DEMO_LINK
    assert after.repaid_30d == before.repaid_30d + 1000
    assert after.repaid_via_paytm_30d == before.repaid_via_paytm_30d


def test_low_recovery_is_not_ready_with_partial_score(session):
    add_udhaar(session, "Pappu chai wala", 30_000)  # outstanding 53,400, recovery 14,600 / 68,000 = 0.21
    r = compute_readiness(session, mid(session))
    recovery = next(c for c in r.checklist if c.key == "recovery")
    assert not recovery.passed and not r.loan_ready
    assert r.score == 93  # 75 + 25 x 0.21 / 0.30


def test_kfs_rows_cover_the_basics():
    labels = [row.label for row in kfs_rows(50_000)]
    assert labels[:4] == ["Lender", "Loan amount", "Tenure", "Annual percentage rate (APR)"]
    assert "Cooling-off period" in labels and "Grievance officer" in labels


def test_loan_page(client):
    page = client.get("/app/loan").text
    for text in ("Loan readiness (not a credit score)", "Loan-ready", "Cash gap in next 30 days", "₹22,009",
                 "Due to suppliers", "Expected collections", "Offer from partner lender (demo)", "₹50,000",
                 "6 months", "Rate shown by lender", "The lender decides", "View KFS (demo)", "Key Fact Statement",
                 "Paytm verified", "Context only"):
        assert text in page, text
    assert page.count(">Demo</span>") == len(kfs_rows(50_000))  # R22: every KFS value marked Demo
    assert "Coming soon" not in page


def test_readiness_api(client):
    data = client.get("/api/loan/readiness").json()
    assert data["label"] == "Loan readiness (not a credit score)"
    assert (data["score"], data["loan_ready"], data["suggested_loan"], data["cash_gap"]) == (100, True, 50_000, 22_009)
    assert data["recovery_rate"] == 0.3842 and len(data["monthly_sales_series"]) == 6
    assert data["offer"] == {"lender": "Partner lender (demo)", "amount": 50_000, "tenure_months": 6,
                             "rate": "Rate shown by lender", "note": "The lender decides"}


def test_continue_with_lender_is_demo_and_audited(client, engine):
    r = client.post("/api/loan/continue")
    assert r.status_code == 204 and "Faisla lender karega" in r.headers["HX-Trigger"]
    with Session(engine) as s:
        event = s.exec(select(AuditEvent).where(AuditEvent.action == "loan_offer_continue")).one()
        assert event.details["amount"] == 50_000 and event.details["demo"] is True


def test_no_offer_when_not_ready(client, engine):
    with Session(engine) as s:
        add_udhaar(s, "Pappu chai wala", 70_000)
        customer = cust(s, "Pappu chai wala")
        s.add(LedgerEntry(merchant_id=mid(s), customer_id=customer.id, kind=EntryKind.PAYMENT, amount=17_000,
                          entry_date=TODAY, source=EntrySource.MANUAL))
        s.commit()
    page = client.get("/app/loan").text
    assert "Abhi offer nahi" in page and "Offer from partner lender" not in page
    assert "Aage kya karein" in page
    assert "Reminder bhejein" in page
    assert "pay link" in page.lower()
    assert client.get("/api/loan/readiness").json()["offer"] is None
    assert client.post("/api/loan/continue").status_code == 409


def test_simulate_loan_ready(client):
    r = client.post("/api/loan/simulate", data={"scenario": "ready"})
    assert r.status_code == 204
    data = client.get("/api/loan/readiness").json()
    assert data["loan_ready"] is True
    assert data["suggested_loan"] >= 25_000
    assert data["offer"] is not None


def test_simulate_not_ready_and_clear(client):
    r = client.post("/api/loan/simulate", data={"scenario": "not_ready"})
    assert r.status_code == 204
    assert "HX-Redirect" in r.headers

    r2 = client.post("/api/loan/simulate", data={"scenario": "clear"})
    assert r2.status_code == 204
    assert "cleared" in (r2.headers.get("HX-Trigger", "") + r2.headers.get("HX-Redirect", "")).lower()


def test_score_snapshot_recorded(client, engine):
    with Session(engine) as s:
        r = compute_readiness(s, mid(s))
        record_snapshot(s, mid(s), r)
        snaps = s.exec(select(LoanScoreSnapshot).where(LoanScoreSnapshot.merchant_id == mid(s))).all()
        assert len(snaps) >= 1
        assert snaps[0].score == r.score


def test_score_snapshot_updates_same_week(client, engine):
    with Session(engine) as s:
        r = compute_readiness(s, mid(s))
        record_snapshot(s, mid(s), r)
        record_snapshot(s, mid(s), r)
        snaps = s.exec(select(LoanScoreSnapshot).where(LoanScoreSnapshot.merchant_id == mid(s))).all()
        assert len(snaps) == 1


def test_score_trend_returns_points(client, engine):
    with Session(engine) as s:
        r = compute_readiness(s, mid(s))
        record_snapshot(s, mid(s), r)
        trend = score_trend(s, mid(s))
        assert len(trend) >= 1
        assert trend[0].score == r.score


def test_actionable_guidance_not_ready(client, engine):
    with Session(engine) as s:
        r = compute_readiness(s, mid(s))
        tips = actionable_guidance(r)
        failed_keys = {c.key for c in r.checklist if not c.passed}
        tip_keys = {t.key for t in tips}
        assert tip_keys == failed_keys
        for t in tips:
            assert t.hindi
            assert t.english


def test_actionable_guidance_empty_when_ready(client, engine):
    client.post("/api/loan/simulate", data={"scenario": "ready"})
    with Session(engine) as s:
        r = compute_readiness(s, mid(s))
        tips = actionable_guidance(r)
        assert tips == []


def test_loan_page_shows_trend_after_visit(client):
    client.post("/api/loan/simulate", data={"scenario": "ready"})
    page = client.get("/app/loan").text
    assert "Score trend" in page


def test_loan_page_shows_guidance_when_not_ready(client):
    client.post("/api/loan/simulate", data={"scenario": "not_ready"})
    page = client.get("/app/loan").text
    assert "Aage kya karein" in page
