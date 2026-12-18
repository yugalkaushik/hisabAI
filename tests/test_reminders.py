"""Reminders, pay links and the pay page (system design 7.5, rules R10 to R15).

Today is Friday 18 Dec 2026, 18:30 IST (before quiet hours) unless a test moves the clock.
"""

import re
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app import clock
from app.clock import IST
from app.config import settings
from app.models import (
    BatchStatus, CustomerMessage, Direction, EntryKind, EntrySource, LedgerEntry, PayLink, PayLinkStatus,
    Payment, PaymentStatus, Reminder, ReminderBatch, ReminderChannel, ReminderStatus,
)
from app.services.khata import customer_status
from app.services.reminders import (
    BatchClosed, approve_batch, batch_view, next_send_time, open_batch, prepare_batch, request_reminder,
    select_batch_candidates, send_due_scheduled, skip_batch,
)
from app.services.whatsapp import WhatsAppDeliveryError
from tests.test_matching import cust, mid

TONIGHT = {"Ramesh doodh wala": 1200, "Ramesh Sharma (2nd floor)": 650, "Sunita aunty": 980,
           "Arif bhai": 860, "Shabana ji": 720, "Deepak bhaiya": 440}


def at(hh: int, mm: int = 0, days: int = 0) -> datetime:
    return datetime(2026, 12, 18, hh, mm, tzinfo=IST) + timedelta(days=days)


def out_messages(session, customer) -> list[CustomerMessage]:
    return list(session.exec(select(CustomerMessage).where(
        CustomerMessage.customer_id == customer.id, CustomerMessage.direction == Direction.OUT)))


# ---------- Selection rules (R10, R11) ----------

def test_selection_rules(session):
    names = lambda: {c.customer.display_name for c in select_batch_candidates(session, mid(session))}  # noqa: E731
    assert names() == set(TONIGHT)
    # Not chosen: Gupta (reminded 3 days ago), Raju (promise date ahead), Neha (udhaar only 2 days old),
    # Pappu and Kavita (no opt-in), Vikas (nothing due).

    arif = cust(session, "Arif bhai")
    arif.stopped = True
    sunita = cust(session, "Sunita aunty")
    sunita.reminders_paused = True
    raju = cust(session, "Raju driver")
    raju.promise_date = clock.today_ist()  # promise day itself: still waiting
    session.add_all([arif, sunita, raju])
    session.commit()
    assert names() == set(TONIGHT) - {"Arif bhai", "Sunita aunty"}

    raju.promise_date = clock.today_ist() - timedelta(days=1)  # promise passed...
    session.add(raju)
    session.commit()
    assert "Raju driver" not in names()  # ...but his reminder was 6 days ago (7-day rule)
    for r in session.exec(select(Reminder).where(Reminder.customer_id == raju.id)):
        r.sent_at = r.sent_at - timedelta(days=2)
        session.add(r)
    session.commit()
    assert names() == set(TONIGHT) - {"Arif bhai", "Sunita aunty"} | {"Raju driver"}


def test_ranked_by_amount_times_days(session):
    ranked = select_batch_candidates(session, mid(session))
    scores = [c.amount * c.days_outstanding for c in ranked]
    assert scores == sorted(scores, reverse=True)


def test_next_send_time_is_9_am():
    assert next_send_time(at(22, 0)) == at(9, 0, days=1)
    assert next_send_time(at(2, 30)) == at(9, 0)


# ---------- Evening batch (R12) ----------

def test_prepare_builds_drafts_with_pay_links_and_never_sends(session):
    batch = prepare_batch(session, mid(session))
    view = batch_view(session, batch)
    assert {i.customer.display_name: i.amount for i in view.items} == TONIGHT
    assert view.count == 6 and view.total == 4850
    assert view.question == "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850."

    reminders = session.exec(select(Reminder).where(Reminder.batch_id == batch.id)).all()
    assert all(r.status == ReminderStatus.DRAFT and r.sent_at is None for r in reminders)
    ramesh = next(r for r in reminders if r.amount == 1200)
    link = session.get(PayLink, ramesh.pay_link_id)
    # R15: shop name, amount, pay link and the STOP line, greeting name not the nickname.
    text = ramesh.message_text
    assert text.startswith("नमस्ते Ramesh ji, Sharma Kirana Store की तरफ़ से")
    assert "₹1,200" in text and f"/pay/{link.token}" in text and "STOP" in text
    assert "doodh" not in text
    assert out_messages(session, cust(session, "Ramesh doodh wala")) == []


def test_approve_with_one_removed(session):
    batch = prepare_batch(session, mid(session))
    ramesh = cust(session, "Ramesh doodh wala")
    result = approve_batch(session, batch, [ramesh.id])
    assert len(result.sent) == 5 and result.total == 4850 - 1200
    assert result.message == "5 reminder app chat mein dikhaye. WhatsApp par nahi bheje."
    assert batch.status == BatchStatus.APPROVED and batch.count == 5

    skipped = session.exec(select(Reminder).where(Reminder.customer_id == ramesh.id, Reminder.batch_id == batch.id)).one()
    assert skipped.status == ReminderStatus.SKIPPED
    assert session.get(PayLink, skipped.pay_link_id).status == PayLinkStatus.EXPIRED
    assert out_messages(session, ramesh) == []

    sunita = cust(session, "Sunita aunty")
    [msg] = out_messages(session, sunita)
    assert "₹980" in msg.text
    # Everyone was just reminded: tonight's list is now empty (7-day rule).
    assert {c.customer.display_name for c in select_batch_candidates(session, mid(session))} == {"Ramesh doodh wala"}
    with pytest.raises(BatchClosed):
        approve_batch(session, batch)


def test_skip_sends_nothing(session):
    batch = prepare_batch(session, mid(session))
    skip_batch(session, batch)
    assert batch.status == BatchStatus.SKIPPED
    statuses = {r.status for r in session.exec(select(Reminder).where(Reminder.batch_id == batch.id))}
    assert statuses == {ReminderStatus.SKIPPED}
    assert open_batch(session, mid(session)) is None


def test_batch_uses_balance_at_send_time(session):
    batch = prepare_batch(session, mid(session))
    ramesh = cust(session, "Ramesh doodh wala")
    # Ramesh pays 700 in cash before approval: the reminder asks only for 500.
    session.add(LedgerEntry(merchant_id=mid(session), customer_id=ramesh.id, kind=EntryKind.PAYMENT, amount=700,
                            entry_date=clock.today_ist(), source=EntrySource.MANUAL))
    session.commit()
    result = approve_batch(session, batch)
    sent = next(r for r in result.sent if r.customer_id == ramesh.id)
    assert sent.amount == 500 and "₹500" in sent.message_text
    assert session.get(PayLink, sent.pay_link_id).amount == 500


def test_batch_at_night_is_scheduled_for_9_am(session):
    batch = prepare_batch(session, mid(session))
    clock.set_fake_now(at(22, 15))
    result = approve_batch(session, batch)
    assert len(result.scheduled) == 6 and not result.sent
    assert result.message == "6 reminder kal subah 9 baje jayenge."
    assert all(r.scheduled_for == at(9, 0, days=1) for r in result.scheduled)
    assert out_messages(session, cust(session, "Sunita aunty")) == []

    # Waiting for 9 am counts as reminded: no second batch, no second single reminder.
    assert select_batch_candidates(session, mid(session)) == []
    assert prepare_batch(session, mid(session)) is None
    again = request_reminder(session, mid(session), cust(session, "Sunita aunty").id, force=True, schedule=True)
    assert again.status == "already_scheduled" and again.message == \
        "Sunita aunty ka reminder kal subah 9 baje ke liye schedule hai. Abhi nahi bheja."

    clock.set_fake_now(at(8, 59, days=1))
    assert send_due_scheduled(session) == 0  # still quiet hours
    clock.set_fake_now(at(9, 1, days=1))
    assert send_due_scheduled(session) == 6
    assert len(out_messages(session, cust(session, "Sunita aunty"))) == 1


# ---------- Single reminder (R10, R13, R14) ----------

def test_single_reminder_sends_with_link(session):
    ramesh = cust(session, "Ramesh doodh wala")
    outcome = request_reminder(session, mid(session), ramesh.id)
    assert outcome.status == "sent" and outcome.message == "Reminder app chat mein dikhaya. WhatsApp par nahi bheja."
    [msg] = out_messages(session, ramesh)
    assert "₹1,200" in msg.text and "/pay/" in msg.text
    assert outcome.reminder.sent_at is not None


def test_live_single_reminder_uses_whatsapp_and_records_message_id(session, monkeypatch):
    import app.services.reminders as reminders

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SAMPLE_DATA", False)
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "test-token")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123456")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", "payment_reminder")
    monkeypatch.setattr(settings, "BASE_URL", "https://shop.example")
    monkeypatch.setattr(settings, "SIMULATED_PAYMENTS", True)
    captured = {}

    def fake_send(**kwargs):
        captured.update(kwargs)
        return "wamid.test-message"

    monkeypatch.setattr(reminders, "send_whatsapp_reminder", fake_send)
    customer = cust(session, "Ramesh doodh wala")
    monkeypatch.setattr(settings, "DEMO_CUSTOMER_PHONE", customer.phone)
    outcome = request_reminder(session, mid(session), customer.id)

    assert outcome.status == "sent" and outcome.reminder.channel == ReminderChannel.WHATSAPP
    assert outcome.message == "Reminder WhatsApp par bhej diya."
    assert captured["phone"] == customer.phone
    assert captured["amount"] == "1,200" and captured["payment_url"].startswith("https://shop.example/pay/")
    [message] = out_messages(session, customer)
    assert message.wa_message_id == "wamid.test-message"


def test_live_whatsapp_failure_is_not_reported_as_sent(session, monkeypatch):
    import app.services.reminders as reminders

    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SAMPLE_DATA", False)
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "test-token")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123456")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", "payment_reminder")
    monkeypatch.setattr(settings, "BASE_URL", "https://shop.example")
    monkeypatch.setattr(settings, "SIMULATED_PAYMENTS", True)

    def fail_send(**kwargs):
        raise WhatsAppDeliveryError("WhatsApp rejected the reminder (HTTP 400).")

    monkeypatch.setattr(reminders, "send_whatsapp_reminder", fail_send)
    customer = cust(session, "Ramesh doodh wala")
    monkeypatch.setattr(settings, "DEMO_CUSTOMER_PHONE", customer.phone)
    outcome = request_reminder(session, mid(session), customer.id)

    assert outcome.status == "delivery_failed"
    assert outcome.reminder.status == ReminderStatus.FAILED
    assert "nahi gaya" in outcome.message
    assert out_messages(session, customer) == []


def test_live_only_without_whatsapp_setup_does_not_simulate(session, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SAMPLE_DATA", False)
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", "")
    customer = cust(session, "Ramesh doodh wala")

    outcome = request_reminder(session, mid(session), customer.id)

    assert outcome.status == "delivery_unavailable" and outcome.reminder is None
    assert out_messages(session, customer) == []


def test_single_reminder_warns_about_7_day_rule(session):
    gupta = cust(session, "Gupta ji medical")
    first = request_reminder(session, mid(session), gupta.id)
    assert first.status == "confirm_recent"
    assert first.message == "Gupta ji medical ko 3 din pehle reminder gaya tha. Phir bhi bhej doon?"
    assert len(out_messages(session, gupta)) == 1  # only the old one

    again = request_reminder(session, mid(session), gupta.id, force=True)
    assert again.status == "sent" and len(out_messages(session, gupta)) == 2
    assert request_reminder(session, mid(session), gupta.id).message.endswith("ko aaj hi reminder gaya tha. Phir bhi bhej doon?")


def test_single_reminder_respects_promise_and_opt_in(session):
    raju = cust(session, "Raju driver")
    raju_msg = request_reminder(session, mid(session), raju.id).message
    assert "6 din pehle" in raju_msg  # 7-day rule is checked first
    raju.promise_date = clock.today_ist() + timedelta(days=4)
    for r in session.exec(select(Reminder).where(Reminder.customer_id == raju.id)):
        r.sent_at = r.sent_at - timedelta(days=10)
        session.add(r)
    session.commit()
    assert request_reminder(session, mid(session), raju.id).status == "confirm_promise"

    kavita = cust(session, "Kavita madam")
    no = request_reminder(session, mid(session), kavita.id, force=True)
    assert no.status == "no_optin" and "share kar sakte" in no.message  # force never skips opt-in
    assert request_reminder(session, mid(session), cust(session, "Vikas tuition").id).status == "nothing_due"


def test_single_reminder_at_night_offers_9_am(session):
    clock.set_fake_now(at(21, 30))
    arif = cust(session, "Arif bhai")
    ask = request_reminder(session, mid(session), arif.id)
    assert ask.status == "confirm_night" and ask.message == "Abhi raat hai. Kal subah 9 baje bhej doon?"
    done = request_reminder(session, mid(session), arif.id, schedule=True)
    assert done.status == "scheduled" and done.reminder.scheduled_for == at(9, 0, days=1)
    assert out_messages(session, arif) == []


def test_single_reminder_takes_customer_out_of_open_batch(session):
    batch = prepare_batch(session, mid(session))
    request_reminder(session, mid(session), cust(session, "Sunita aunty").id)
    view = batch_view(session, batch)
    assert "Sunita aunty" not in {i.customer.display_name for i in view.items} and view.count == 5


# ---------- Pay page (HTTP) ----------

def _token_for(client, engine, name: str) -> tuple[str, int]:
    with Session(engine) as s:
        customer_id = cust(s, name).id
    client.post("/api/reminders/send", json={"customer_id": customer_id})
    with Session(engine) as s:
        link = s.exec(select(PayLink).where(PayLink.customer_id == customer_id).order_by(PayLink.id.desc())).first()
        return link.token, customer_id


def test_pay_page_part_then_rest(client, engine):
    token, customer_id = _token_for(client, engine, "Ramesh doodh wala")
    page = client.get(f"/pay/{token}").text
    assert "Pay" in page and "Sharma Kirana Store" in page and "Demo payment. No real money moves." in page
    assert 'x-data="{ amount: 1200' in page

    done = client.post(f"/pay/{token}", data={"amount": 1000})
    assert done.status_code == 200 and "₹1,000" in done.text and "Still pending with the shop" in done.text
    with Session(engine) as s:
        assert customer_status(s, customer_id).balance == 200
        payment = s.exec(select(Payment).order_by(Payment.id.desc())).first()
        assert payment.status == PaymentStatus.MATCHED and payment.payer_name == "RAMESH KUMAR"
        entry = s.exec(select(LedgerEntry).where(LedgerEntry.payment_id == payment.id)).one()
        assert entry.source == EntrySource.DEMO_LINK
        thanks = s.exec(select(CustomerMessage).where(CustomerMessage.customer_id == customer_id)
                        .order_by(CustomerMessage.id.desc())).first()
        assert thanks.text == "धन्यवाद Ramesh ji! ₹1,000 मिल गए। - Sharma Kirana Store"

    assert 'x-data="{ amount: 200' in client.get(f"/pay/{token}").text  # only what is left
    assert "Part paid" in client.get("/app/reminders").text
    assert client.post(f"/pay/{token}", data={"amount": 201}).status_code == 422
    assert client.post(f"/pay/{token}", data={"amount": 0}).status_code == 422
    assert client.post(f"/pay/{token}", data={"amount": 200}).status_code == 200
    assert "Nothing to pay" in client.get(f"/pay/{token}").text
    assert ">Paid<" in client.get("/app/reminders").text
    assert client.post(f"/pay/{token}", data={"amount": 1}).status_code == 409


def test_simulated_pay_link_updates_ledger_without_sample_data(client, engine, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SAMPLE_DATA", False)
    monkeypatch.setattr(settings, "SIMULATED_PAYMENTS", True)

    token, customer_id = _token_for(client, engine, "Ramesh doodh wala")
    page = client.get(f"/pay/{token}")
    assert page.status_code == 200 and "Demo payment. No real money moves." in page.text

    result = client.post(f"/pay/{token}", data={"amount": 1200})
    assert result.status_code == 200 and "₹1,200" in result.text
    with Session(engine) as session:
        assert customer_status(session, customer_id).balance == 0
        payment = session.exec(select(Payment).order_by(Payment.id.desc())).first()
        assert payment.status == PaymentStatus.MATCHED


def test_pay_page_unknown_and_expired(client, engine):
    assert client.get("/pay/not-a-token").status_code == 404
    client.post("/api/reminders/prepare", json={})
    with Session(engine) as s:
        batch = s.exec(select(ReminderBatch)).one()
    client.post(f"/api/reminders/batch/{batch.id}/skip")
    with Session(engine) as s:
        link = s.exec(select(PayLink).where(PayLink.status == PayLinkStatus.EXPIRED)).first()
    assert "This link has expired" in client.get(f"/pay/{link.token}").text
    assert client.post(f"/pay/{link.token}", data={"amount": 100}).status_code == 410


# ---------- Reminder routes and screens (HTTP) ----------

def test_batch_over_http(client, engine):
    home = client.get("/app").text
    assert "Prepare tonight&#39;s reminders" in home or "Prepare tonight's reminders" in home
    assert "6</span> log due hain" in home

    r = client.post("/api/reminders/prepare", json={})
    body = r.json()
    assert body["count"] == 6 and body["total"] == 4850
    home = client.get("/app").text
    assert "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850." in home
    for label in ("Sabko reminder bhejein", "Pehle list dekh lein", "Aaj rehne dein"):
        assert label in home

    with Session(engine) as s:
        ramesh_id = cust(s, "Ramesh doodh wala").id
    done = client.post(f"/api/reminders/batch/{body['batch_id']}/approve",
                       data={"exclude_customer_ids": [str(ramesh_id)]}, headers={"HX-Request": "true"})
    assert done.status_code == 200
    assert "5 reminder app chat mein dikhaye." in done.headers["HX-Trigger"]
    assert client.post(f"/api/reminders/batch/{body['batch_id']}/approve", json={}).status_code == 409

    page = client.get("/app/reminders").text
    assert "5 reminder app chat mein dikhaye." in page and "Sunita aunty" in page and "History" in page
    assert "4 din mein de dunga" in page  # Raju's reply with its note


def test_prepare_partial_and_bad_input(client):
    r = client.post("/api/reminders/prepare", headers={"HX-Request": "true"})
    assert 'id="batch-panel"' in r.text and "Sabko reminder bhejein" in r.text
    assert client.post("/api/reminders/batch/999/approve", json={}).status_code == 404
    assert client.post("/api/reminders/batch/1/approve", json={"exclude_customer_ids": ["x"]}).status_code == 422
    assert client.post("/api/reminders/send", json={"customer_id": 99999}).status_code == 404
    assert client.post("/api/reminders/send", json={"customer_id": "abc"}).status_code == 422


def test_send_reminder_box_flow(client, engine):
    with Session(engine) as s:
        gupta_id = cust(s, "Gupta ji medical").id
    hx = {"HX-Request": "true"}
    ask = client.post("/api/reminders/send", data={"customer_id": gupta_id}, headers=hx)
    assert "3 din pehle reminder gaya tha. Phir bhi bhej doon?" in ask.text
    assert "Haan, reminder bhejein" in ask.text
    assert re.search(r'"force": true', ask.text)
    sent = client.post("/api/reminders/send", data={"customer_id": gupta_id, "force": "true"}, headers=hx)
    assert "Reminder app chat mein dikhaya." in sent.text and "toast" in sent.headers["HX-Trigger"]
    assert "Last reminder aaj" in client.get(f"/app/khata/{gupta_id}").text


# ---------- Demo script, steps 3 to 8 (docs/context.md section 8), without the photo scan ----------

def test_demo_steps_reminder_pay_ask_batch(client, engine):
    from app.models import Merchant

    with Session(engine) as s:
        ramesh_id = cust(s, "Ramesh doodh wala").id
        # Step 3 (voice comes in milestone 6): Ramesh gets ₹300 more udhaar.
        s.add(LedgerEntry(merchant_id=s.exec(select(Merchant)).one().id, customer_id=ramesh_id,
                          kind=EntryKind.UDHAAR, amount=300, entry_date=clock.today_ist(), source=EntrySource.VOICE))
        s.commit()

    # Step 5: reminder for ₹1,500 with a pay link.
    assert client.post("/api/reminders/send", json={"customer_id": ramesh_id}).json()["status"] == "sent"
    with Session(engine) as s:
        link = s.exec(select(PayLink).where(PayLink.customer_id == ramesh_id)).one()
        assert link.amount == 1500
    # Step 6: the customer pays ₹1,000 of it.
    assert client.post(f"/pay/{link.token}", data={"amount": 1000}).status_code == 200
    # Step 7: "R KUMAR" ₹500 by QR asks first, then the khata is settled.
    asked = client.post("/api/payments/simulate", json={"payer_name": "R KUMAR", "amount": 500}).json()
    assert asked["question"] == "₹500 R KUMAR se aaya. Kya ye Ramesh doodh wala hai?"
    client.post(f"/api/review/{asked['review_task_id']}/answer", data={"value": f"customer:{ramesh_id}"})
    with Session(engine) as s:
        assert customer_status(s, ramesh_id).balance == 0
        assert s.get(PayLink, link.id).status == PayLinkStatus.PAID
    # Step 8: tonight's batch no longer has Ramesh doodh wala.
    batch = client.post("/api/reminders/prepare", json={}).json()
    got = {c["name"]: c["amount"] for c in batch["customers"]}
    assert got == {"Ramesh Sharma (2nd floor)": 650, "Sunita aunty": 980, "Arif bhai": 860,
                   "Shabana ji": 720, "Deepak bhaiya": 440}
    sent = client.post(f"/api/reminders/batch/{batch['batch_id']}/approve", json={}).json()
    assert sent["sent"] == 5 and sent["total"] == 3650
