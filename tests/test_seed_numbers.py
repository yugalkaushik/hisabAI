"""The numbers in docs/context.md section 4.7, right after seeding."""

from sqlmodel import select

from app.models import Customer, Merchant
from app.services.khata import all_statuses, outstanding
from app.services.loan import compute_readiness
from app.services.reminders import select_batch_candidates


def merchant_id(session) -> int:
    return session.exec(select(Merchant)).one().id


def test_udhaar_outstanding(session):
    total, count = outstanding(all_statuses(session, merchant_id(session)))
    assert total == 23_400
    assert count == 41


def test_customers(session):
    customers = session.exec(select(Customer)).all()
    assert len(customers) == 42
    assert sum(c.whatsapp_opt_in for c in customers) == 10
    names = {c.display_name for c in customers}
    assert "Golu" not in names  # Golu must appear as a new customer in the photo demo


def test_loan_readiness_numbers(session):
    r = compute_readiness(session, merchant_id(session))
    assert r.repaid_30d == 14_600
    assert r.repaid_via_paytm_30d == 6_200
    assert round(r.paytm_share * 100) == 42
    assert round(r.recovery_rate, 2) == 0.38
    assert r.payables_due_30d == 31_000
    assert r.cash_gap == 22_009  # "about 22,000"
    assert r.monthly_sales == 2_50_000
    assert r.months_of_sales == 6
    assert r.suggested_loan == 50_000
    assert r.loan_ready
    assert r.score == 100
    assert all(item.passed for item in r.checklist)


def test_tonight_batch(session):
    batch = select_batch_candidates(session, merchant_id(session))
    got = {c.customer.display_name: c.amount for c in batch}
    assert got == {
        "Ramesh doodh wala": 1200,
        "Ramesh Sharma (2nd floor)": 650,
        "Sunita aunty": 980,
        "Arif bhai": 860,
        "Shabana ji": 720,
        "Deepak bhaiya": 440,
    }
    assert sum(got.values()) == 4_850


def test_ramesh_doodh_wala_age(session, fixed_now):
    ramesh = session.exec(select(Customer).where(Customer.display_name == "Ramesh doodh wala")).one()
    status = all_statuses(session, merchant_id(session))[ramesh.id]
    assert status.balance == 1200
    assert status.days_outstanding(fixed_now.date()) == 15
