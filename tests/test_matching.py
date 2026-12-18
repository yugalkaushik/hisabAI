"""Payment matching: "ask once, then remember" (system design 7.4, rule R9)."""

import io
import wave

from sqlmodel import select

from app.models import (
    Customer, CustomerMessage, Direction, EntrySource, LedgerEntry, Merchant, PayLink,
    PayLinkStatus, PaymentChannel, PaymentStatus, Reminder, ReminderStatus, ReviewStatus,
)
from app.services import sarvam_client, tts
from app.services.khata import customer_status
from app.services.matching import (
    AlreadyAnswered, answer_payment_task, normalize_payer_name, receive_payment, score_candidates, soundbox_line,
)


def mid(session) -> int:
    return session.exec(select(Merchant)).one().id


def cust(session, name) -> Customer:
    return session.exec(select(Customer).where(Customer.display_name == name)).one()


def test_normalize_payer_name():
    assert normalize_payer_name("  R  KUMAR ji ") == "r kumar"
    assert normalize_payer_name("Shri. Anil-Gupta") == "anil gupta"


def test_r_kumar_asks_then_remembers(session):
    ramesh = cust(session, "Ramesh doodh wala")
    assert ramesh.upi_names == []

    first = receive_payment(session, mid(session), "R KUMAR", 500)
    assert first.payment.status == PaymentStatus.NEEDS_REVIEW
    task = first.review_task
    assert task.question_text == "₹500 R KUMAR se aaya. Kya ye Ramesh doodh wala hai?"
    assert [o["label"] for o in task.options] == ["Ramesh doodh wala", "Ramesh Sharma (2nd floor)", "Normal sale"]
    assert customer_status(session, ramesh.id).balance == 1200  # no change until answered

    answer_payment_task(session, task, f"customer:{ramesh.id}")
    session.refresh(ramesh)
    assert customer_status(session, ramesh.id).balance == 700
    assert "r kumar" in ramesh.upi_names
    assert task.status == ReviewStatus.ANSWERED

    second = receive_payment(session, mid(session), "R KUMAR", 500)
    assert second.payment.status == PaymentStatus.MATCHED and second.customer.id == ramesh.id
    assert second.review_task is None
    assert customer_status(session, ramesh.id).balance == 200


def test_tie_goes_to_more_recent_udhaar(session):
    names = [c.customer.display_name for c in score_candidates(session, mid(session), "r kumar", 500)[:3]]
    # Ramesh Sharma (udhaar 9 days ago) and Raju driver (12 days ago) score the same.
    assert names == ["Ramesh doodh wala", "Ramesh Sharma (2nd floor)", "Raju driver"]


def test_answer_twice_is_rejected(session):
    task = receive_payment(session, mid(session), "R KUMAR", 500).review_task
    answer_payment_task(session, task, "sale")
    try:
        answer_payment_task(session, task, "sale")
        raise AssertionError("expected AlreadyAnswered")
    except AlreadyAnswered:
        pass


def test_normal_sale_changes_nothing(session):
    task = receive_payment(session, mid(session), "R KUMAR", 500).review_task
    answer_payment_task(session, task, "sale")
    ramesh = cust(session, "Ramesh doodh wala")
    assert customer_status(session, ramesh.id).balance == 1200 and ramesh.upi_names == []


def test_known_upi_name_auto_matches_and_thanks(session):
    sunita = cust(session, "Sunita aunty")
    result = receive_payment(session, mid(session), "SUNITA VERMA", 980)
    assert result.matched and result.customer.id == sunita.id
    assert customer_status(session, sunita.id).balance == 0
    entry = session.exec(select(LedgerEntry).where(LedgerEntry.payment_id == result.payment.id)).one()
    assert entry.source == EntrySource.QR
    thanks = session.exec(select(CustomerMessage).where(
        CustomerMessage.customer_id == sunita.id, CustomerMessage.direction == Direction.OUT)).all()
    assert thanks[-1].text == "धन्यवाद Sunita ji! ₹980 मिल गए। - Sharma Kirana Store"


def test_unknown_payer_is_a_normal_sale(session):
    result = receive_payment(session, mid(session), "XYZ TRADERS", 2000)
    assert result.payment.status == PaymentStatus.UNMATCHED and result.review_task is None


def test_pay_link_auto_matches_and_part_payment_keeps_link_open(session):
    gupta = cust(session, "Gupta ji medical")
    link = session.exec(select(PayLink).where(PayLink.customer_id == gupta.id)).one()
    result = receive_payment(session, mid(session), "SOMEONE ELSE", 1000, PaymentChannel.PAY_LINK, pay_link_id=link.id)
    assert result.matched and result.customer.id == gupta.id
    assert customer_status(session, gupta.id).balance == 2100
    session.refresh(link)
    assert link.status == PayLinkStatus.OPEN  # part payment: the rest can still be paid on the link

    receive_payment(session, mid(session), "SOMEONE ELSE", 2100, PaymentChannel.PAY_LINK, pay_link_id=link.id)
    session.refresh(link)
    assert link.status == PayLinkStatus.PAID
    assert customer_status(session, gupta.id).balance == 0


def test_paid_in_full_skips_pending_reminders(session):
    shabana = cust(session, "Shabana ji")
    draft = Reminder(merchant_id=mid(session), customer_id=shabana.id, amount=720, status=ReminderStatus.DRAFT)
    session.add(draft)
    session.commit()
    receive_payment(session, mid(session), "SHABANA KHAN", 720)
    session.refresh(draft)
    assert draft.status == ReminderStatus.SKIPPED


def test_soundbox_never_says_a_balance():
    assert soundbox_line(1000, True)["display"] == "₹1,000 mila, khata update ho gaya"
    assert soundbox_line(300, False)["speak"] == "₹300 मिला।"


# ---------- HTTP ----------

def test_simulate_and_answer_over_http(client, engine):
    r = client.post("/api/payments/simulate", json={"payer_name": "r kumar", "amount": 500})
    body = r.json()
    assert body["status"] == "NEEDS_REVIEW" and body["question"].startswith("₹500 R KUMAR se aaya")

    home = client.get("/app").text
    assert "AI is not sure" in home and "Kya ye Ramesh doodh wala hai?" in home
    assert "Kya ye Ramesh doodh wala hai?" in client.get("/app/review").text

    from sqlmodel import Session
    with Session(engine) as s:
        ramesh_id = cust(s, "Ramesh doodh wala").id
    done = client.post(f"/api/review/{body['review_task_id']}/answer", data={"value": f"customer:{ramesh_id}"})
    assert done.status_code == 200 and "Ramesh doodh wala ke khate mein jama" in done.text
    assert client.post(f"/api/review/{body['review_task_id']}/answer", data={"value": "sale"}).status_code == 409
    assert "No questions right now" in client.get("/app/review").text


def test_simulate_validates_input(client):
    assert client.post("/api/payments/simulate", json={"payer_name": "", "amount": 500}).status_code == 422
    assert client.post("/api/payments/simulate", json={"payer_name": "A", "amount": 0}).status_code == 422
    assert client.post("/api/payments/simulate", json={"payer_name": "A", "amount": 200001}).status_code == 422


# ---------- TTS cache (Sarvam is stubbed: no real audio calls) ----------

def _wav(frames: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(frames)
    return out.getvalue()


def test_tts_is_cached_and_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(tts, "CACHE_DIR", tmp_path)
    calls = []

    def fake_tts(text, lang):
        calls.append(text)
        return _wav(b"\x00\x01" * 10)

    monkeypatch.setattr(sarvam_client, "text_to_speech", fake_tts)
    url1 = tts.speak_url("₹500 मिला।")
    url2 = tts.speak_url("₹500 मिला।")
    assert url1 == url2 and url1.startswith("/static/audio/cache/") and len(calls) == 1

    def failing(text, lang):
        raise sarvam_client.AIUnavailable("down")

    monkeypatch.setattr(sarvam_client, "text_to_speech", failing)
    assert tts.speak_url("नया वाक्य") is None  # the browser voice is used instead


def test_join_wavs_concatenates_frames():
    joined = sarvam_client._join_wavs([_wav(b"\x01\x00" * 5), _wav(b"\x02\x00" * 7)])
    with wave.open(io.BytesIO(joined)) as w:
        assert w.getnframes() == 12


def test_live_ai_is_off_in_tests():
    try:
        sarvam_client.text_to_speech("test")
        raise AssertionError("expected AIUnavailable")
    except sarvam_client.AIUnavailable:
        pass
