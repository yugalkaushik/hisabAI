from sqlmodel import Session, select

from app.config import settings
from app.models import (
    Customer,
    CustomerMessage,
    Direction,
    EntryKind,
    EntrySource,
    LedgerEntry,
    Merchant,
    Payable,
    QrSale,
    ReminderChannel,
    Supplier,
)
from app.seed import seed_shop, seed_showcase, seed_startup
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
        assert names.count("Ramesh Kumar") == 1
        assert names.count("Sunita Verma") == 1
        assert names.count("Arif Khan") == 1
        assert names.count("Neha Sharma") == 1
        assert names.count("Vikas Yadav") == 1
        assert names.count("Kavita Singh") == 1
        assert len(names) == 7
        assert len(session.exec(select(QrSale)).all()) == 6
        assert len(session.exec(select(Supplier)).all()) == 1
        assert len(session.exec(select(Payable)).all()) == 1
        assert len(session.exec(select(LedgerEntry)).all()) == 10

        readiness = compute_readiness(session, merchant.id, fixed_now)
        assert readiness.loan_ready and readiness.suggested_loan == 50_000
        candidates = select_batch_candidates(session, merchant.id)
        assert {(item.customer.display_name, item.amount) for item in candidates} == {
            ("Ramesh Kumar", 1000),
            ("Sunita Verma", 400),
            ("Neha Sharma", 950),
        }


def test_startup_showcase_flag_adds_records_without_replacing_customers(
    engine, fixed_now, monkeypatch
):
    monkeypatch.setattr(settings, "SAMPLE_DATA", False)
    monkeypatch.setattr(settings, "SHOWCASE_DATA", True)
    with Session(engine) as session:
        merchant = seed_shop(session, fixed_now)
        session.add(
            Customer(
                merchant_id=merchant.id,
                display_name="My Customer",
                name_latin="My Customer",
            )
        )
        session.commit()

        seed_startup(session, fixed_now)
        seed_startup(session, fixed_now)

    with Session(engine) as session:
        names = [customer.display_name for customer in session.exec(select(Customer)).all()]
        assert names.count("My Customer") == 1
        assert names.count("Ramesh Kumar") == 1
        assert len(names) == 7
        assert len(session.exec(select(QrSale)).all()) == 6


def test_showcase_reminder_is_delivered_to_simulated_phone(engine, fixed_now):
    with Session(engine) as session:
        merchant = seed_shop(session, fixed_now)
        seed_showcase(session, fixed_now)
        customer = session.exec(select(Customer).where(Customer.display_name == "Ramesh Kumar")).one()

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


def test_simulated_reminders_never_use_whatsapp_credentials(engine, fixed_now, monkeypatch):
    with Session(engine) as session:
        merchant = seed_shop(session, fixed_now)
        seed_showcase(session, fixed_now)
        customer = session.exec(select(Customer).where(Customer.display_name == "Ramesh Kumar")).one()

        monkeypatch.setattr(settings, "DEMO_MODE", False)
        monkeypatch.setattr(settings, "SAMPLE_DATA", False)
        monkeypatch.setattr(settings, "SIMULATED_PAYMENTS", True)
        monkeypatch.setattr(settings, "SIMULATED_REMINDERS", True)
        monkeypatch.setattr(settings, "DEMO_CUSTOMER_PHONE", customer.phone)
        monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "test-token")
        monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123456")
        monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", "test_template")
        monkeypatch.setattr(settings, "BASE_URL", "https://example.test")

        def unexpected_whatsapp_send(*args, **kwargs):
            raise AssertionError("simulated reminder attempted live WhatsApp delivery")

        monkeypatch.setattr("app.services.whatsapp.httpx.post", unexpected_whatsapp_send)
        outcome = request_reminder(session, merchant.id, customer.id)

        assert outcome.status == "sent"
        assert outcome.reminder.channel == ReminderChannel.SIMULATED
        assert settings.whatsapp_mode == "simulated"


def test_showcase_renames_old_prefixed_records_without_replacing_them(engine, fixed_now):
    with Session(engine) as session:
        merchant = seed_shop(session, fixed_now)
        old_names = (
            ("Demo Ramesh", "Ramesh Demo"),
            ("Demo Sunita", "Sunita Demo"),
            ("Demo Arif", "Arif Demo"),
        )
        old_customers = {}
        for display_name, name_latin in old_names:
            customer = Customer(
                merchant_id=merchant.id,
                display_name=display_name,
                name_latin=name_latin,
            )
            session.add(customer)
            session.flush()
            old_customers[display_name] = customer.id
        session.add(
            LedgerEntry(
                merchant_id=merchant.id,
                customer_id=old_customers["Demo Ramesh"],
                kind=EntryKind.UDHAAR,
                amount=900,
                entry_date=fixed_now.date(),
                source=EntrySource.MANUAL,
            )
        )
        supplier = Supplier(merchant_id=merchant.id, name="Demo Supplier")
        session.add(supplier)
        session.flush()
        session.add(
            Payable(
                merchant_id=merchant.id,
                supplier_id=supplier.id,
                bill_number="DEMO-001",
                bill_date=fixed_now.date(),
                amount=31_000,
                due_date=fixed_now.date(),
            )
        )
        session.commit()

        seed_showcase(session, fixed_now)

        renamed = {
            customer.display_name: customer.id
            for customer in session.exec(select(Customer)).all()
        }
        assert renamed["Ramesh Kumar"] == old_customers["Demo Ramesh"]
        assert renamed["Sunita Verma"] == old_customers["Demo Sunita"]
        assert renamed["Arif Khan"] == old_customers["Demo Arif"]
        assert not any(name.startswith("Demo ") for name in renamed)
        assert session.exec(select(Supplier)).one().name == "Agarwal Traders"
