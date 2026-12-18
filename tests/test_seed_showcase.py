from sqlmodel import Session, select

from app.models import (
    Customer,
    CustomerMessage,
    Direction,
    LedgerEntry,
    Merchant,
    Payable,
    QrSale,
    ReminderChannel,
    Supplier,
)
from app.seed import seed_shop, seed_showcase
from app.services.loan import compute_readiness
from app.services.reminders import request_reminder, select_batch_candidates


def test_showcase_seed_is_additive_repeatable_and_ready(engine, fixed_now):
    with Session(engine) as session:
        merchant = seed_shop(session, fixed_now)
        own_customer = Customer(
            merchant_id=merchant.id,
            display_name="My Customer",
            name_latin="My Customer",
        )
        session.add(own_customer)
        session.commit()

        seed_showcase(session, fixed_now)
        seed_showcase(session, fixed_now)

    with Session(engine) as session:
        merchant = session.exec(select(Merchant)).one()
        names = [c.display_name for c in session.exec(select(Customer)).all()]
        assert names.count("My Customer") == 1
        assert names.count("Demo Ramesh") == 1
        assert names.count("Demo Sunita") == 1
        assert names.count("Demo Arif") == 1
        assert len(session.exec(select(QrSale)).all()) == 6
        assert len(session.exec(select(Supplier)).all()) == 1
        assert len(session.exec(select(Payable)).all()) == 1
        assert len(session.exec(select(LedgerEntry)).all()) == 6

        readiness = compute_readiness(session, merchant.id, fixed_now)
        assert readiness.loan_ready and readiness.suggested_loan == 50_000
        candidates = select_batch_candidates(session, merchant.id)
        assert [(item.customer.display_name, item.amount) for item in candidates] == [("Demo Ramesh", 1000)]


def test_showcase_reminder_is_delivered_to_simulated_phone(engine, fixed_now):
    with Session(engine) as session:
        merchant = seed_shop(session, fixed_now)
        seed_showcase(session, fixed_now)
        customer = session.exec(select(Customer).where(Customer.display_name == "Demo Ramesh")).one()

        outcome = request_reminder(session, merchant.id, customer.id)

        assert outcome.status == "sent"
        assert outcome.reminder.channel == ReminderChannel.SIMULATED
        message = session.exec(
            select(CustomerMessage).where(
                CustomerMessage.customer_id == customer.id,
                CustomerMessage.direction == Direction.OUT,
            )
        ).one()
        assert "Ramesh ji" in message.text and "1,000" in message.text and "STOP" in message.text
