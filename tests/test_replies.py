"""Customer replies (system design 7.6, rule R16, docs/context.md 7.4). Today is Friday 18 Dec 2026."""

from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.config import settings
from app.models import (
    CustomerMessage,
    Direction,
    ReminderStatus,
    ReplyIntent,
    ReviewKind,
    ReviewStatus,
    ReviewTask,
)
from app.services import replies, sarvam_client
from app.services.khata import customer_status
from app.services.reminders import batch_view, prepare_batch, request_reminder, select_batch_candidates
from app.services.sarvam_client import AIUnavailable
from tests.conftest import DEMO_NOW
from tests.test_matching import cust, mid

TODAY = date(2026, 12, 18)


# ---------- Dates, worked out in Python ----------

@pytest.mark.parametrize("text, expected", [
    ("Monday ko dunga", date(2026, 12, 21)),
    ("monday ko de dungi", date(2026, 12, 21)),
    ("सोमवार को दूंगा", date(2026, 12, 21)),
    ("Somvar tak", date(2026, 12, 21)),
    ("Friday ko pakka", date(2026, 12, 25)),
    ("kal de dunga", date(2026, 12, 19)),
    ("कल दूंगा", date(2026, 12, 19)),
    ("parso", date(2026, 12, 20)),
    ("4 din mein de dunga", date(2026, 12, 22)),
    ("do din ruko", date(2026, 12, 20)),
    ("४ दिन में", date(2026, 12, 22)),
    ("agle hafte", date(2026, 12, 25)),
    ("2 hafte mein", date(2027, 1, 1)),
    ("1 tarikh ko salary aayegi tab", date(2027, 1, 1)),
    ("15th ko", date(2027, 1, 15)),
    ("aaj shaam ko", date(2026, 12, 18)),
    ("salary aane pe dunga", None),
    ("theek hai", None),
])
def test_promise_dates(text, expected):
    assert replies.find_promise_date(text, TODAY) == expected


@pytest.mark.parametrize("text, intent", [
    ("STOP", ReplyIntent.STOP),
    ("stop.", ReplyIntent.STOP),
    ("reminder band karo", ReplyIntent.STOP),
    ("mujhe message mat bhejo", ReplyIntent.STOP),
    ("maine de diya", ReplyIntent.ALREADY_PAID),
    ("kal hi de diya tha bhai", ReplyIntent.ALREADY_PAID),
    ("Paytm pe bhej diya", ReplyIntent.ALREADY_PAID),
    ("मैंने दे दिया", ReplyIntent.ALREADY_PAID),
    ("ye amount galat hai", ReplyIntent.DISPUTE),
    ("itna nahi tha", ReplyIntent.DISPUTE),
    ("Monday ko dunga", ReplyIntent.PROMISE_TO_PAY),
    ("4 din mein de dunga", ReplyIntent.PROMISE_TO_PAY),
    ("jaldi de dunga", ReplyIntent.OTHER),
    ("ok", ReplyIntent.OTHER),
])
def test_rules_without_ai(text, intent):
    assert replies.classify(text, TODAY).intent == intent


def test_monday_gives_21_dec():
    """System design 14: "Monday ko dunga" on Friday 18 Dec 2026 gives 2026-12-21."""
    result = replies.classify("Monday ko dunga", TODAY)
    assert (result.intent, result.promise_date) == (ReplyIntent.PROMISE_TO_PAY, date(2026, 12, 21))


# ---------- With the AI (stubbed) ----------

@pytest.fixture
def live_ai(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    calls: list[list[dict]] = []

    def stub(answer):
        def chat_json(messages, schema, name, max_tokens=300, timeout=8):
            calls.append(messages)
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(sarvam_client, "chat_json", chat_json)
    stub.calls = calls
    return stub


def test_ai_gets_today_and_python_date_wins(live_ai):
    live_ai({"intent": "PROMISE_TO_PAY", "promise_date": "2026-12-22", "note_for_shopkeeper": "Monday ko denge"})
    result = replies.classify("Monday ko dunga", TODAY)
    assert result.used_ai and result.promise_date == date(2026, 12, 21)
    assert "Friday, 2026-12-18" in live_ai.calls[0][0]["content"]


def test_ai_date_used_when_python_finds_none(live_ai):
    live_ai({"intent": "PROMISE_TO_PAY", "promise_date": "2026-12-31", "note_for_shopkeeper": "Saal ke end tak"})
    assert replies.classify("saal khatam hone se pehle", TODAY).promise_date == date(2026, 12, 31)


@pytest.mark.parametrize("bad_date", ["2027-06-01", "2026-12-10", None, "next week"])
def test_promise_needs_a_date_within_60_days(live_ai, bad_date):
    live_ai({"intent": "PROMISE_TO_PAY", "promise_date": bad_date, "note_for_shopkeeper": "baad mein denge"})
    result = replies.classify("baad mein de denge", TODAY)
    assert (result.intent, result.promise_date) == (ReplyIntent.OTHER, None)


def test_ai_failure_falls_back_to_rules(live_ai):
    live_ai(AIUnavailable("timeout"))
    result = replies.classify("kal de dunga", TODAY)
    assert (result.intent, result.promise_date, result.used_ai) == (ReplyIntent.PROMISE_TO_PAY, date(2026, 12, 19), False)
    assert result.error


def test_odd_ai_values_are_cleaned(live_ai):
    live_ai({"intent": "maybe", "promise_date": "2026-12-21", "note_for_shopkeeper": "  Puch rahe   hain kitna hai "})
    result = replies.classify("kitna hua?", TODAY)
    assert (result.intent, result.promise_date, result.ai_note) == (ReplyIntent.OTHER, None, "Puch rahe hain kitna hai")


def test_plain_stop_skips_the_ai(live_ai):
    live_ai(AssertionError("AI should not be called"))
    assert replies.classify(" STOP ", TODAY).intent == ReplyIntent.STOP and not live_ai.calls


# ---------- What the app does (HTTP, background task included) ----------

def reply(client, customer_id: int, text: str):
    r = client.post(f"/api/customer/{customer_id}/reply", data={"text": text})
    assert r.status_code == 200
    return r


def last_in(s: Session, customer_id: int) -> CustomerMessage:
    return s.exec(select(CustomerMessage).where(CustomerMessage.customer_id == customer_id,
                                                CustomerMessage.direction == Direction.IN)
                  .order_by(CustomerMessage.id.desc())).first()


def open_reply_tasks(s: Session) -> list[ReviewTask]:
    return list(s.exec(select(ReviewTask).where(ReviewTask.kind == ReviewKind.REPLY_DISPUTE,
                                                ReviewTask.status == ReviewStatus.OPEN)))


def test_promise_saves_date_and_holds_reminders(client, engine):
    with Session(engine) as s:
        sunita = cust(s, "Sunita aunty").id
        batch = prepare_batch(s, mid(s))
        assert any(r.customer.id == sunita for r in batch_view(s, batch).items)
    reply(client, sunita, "Monday ko dunga")
    with Session(engine) as s:
        c, msg = cust(s, "Sunita aunty"), last_in(s, sunita)
        assert c.promise_date == date(2026, 12, 21) and not c.reminders_paused
        assert msg.intent == ReplyIntent.PROMISE_TO_PAY and msg.handled
        assert msg.note_for_shopkeeper == "Sunita aunty: Monday (21 Dec) ko denge. Reminder tab tak band."
        # Her draft leaves tonight's batch, and the rule keeps her out until the day after.
        assert all(r.customer.id != sunita for r in batch_view(s, batch).items)
        ids = lambda days: {x.customer.id for x in select_batch_candidates(s, mid(s), DEMO_NOW + timedelta(days=days))}
        assert sunita not in ids(3) and sunita in ids(4)
        assert request_reminder(s, mid(s), sunita, dry_run=True).status == "confirm_promise"
    page = client.get(f"/app/khata/{sunita}").text
    assert "Promise: Mon" in page and "ko denge" in page


def test_already_paid_pauses_and_asks(client, engine):
    with Session(engine) as s:
        arif = cust(s, "Arif bhai").id
        owed = customer_status(s, arif).balance
    reply(client, arif, "maine kal hi de diya tha")
    with Session(engine) as s:
        c = cust(s, "Arif bhai")
        assert c.reminders_paused and c.paused_reason == "ALREADY_PAID"
        assert not last_in(s, arif).handled
        [task] = open_reply_tasks(s)
        assert task.question_text == "Arif bhai keh rahe hain unhone de diya. Check karein?"
        assert task.payload["balance"] == owed and [o["value"] for o in task.options] == ["settled", "resume", "later"]
        assert request_reminder(s, mid(s), arif, dry_run=True).status == "paused"
    assert "Customer ka jawab" in client.get("/app/review").text and "Haan, mil gaya" in client.get("/app").text

    done = client.post(f"/api/review/{task.id}/answer", data={"value": "settled"}, headers={"HX-Request": "true"})
    assert done.status_code == 200 and "Hisaab saaf" in done.text
    with Session(engine) as s:
        c = cust(s, "Arif bhai")
        assert customer_status(s, arif).balance == 0 and not c.reminders_paused
        assert last_in(s, arif).handled and not open_reply_tasks(s)
    assert client.post(f"/api/review/{task.id}/answer", data={"value": "resume"}).status_code == 409


def test_dispute_then_amount_is_right(client, engine):
    with Session(engine) as s:
        shabana = cust(s, "Shabana ji").id
        owed = customer_status(s, shabana).balance
    reply(client, shabana, "itna nahi tha, galat hai")
    with Session(engine) as s:
        [task] = open_reply_tasks(s)
        assert task.question_text == "Shabana ji ko amount par shak hai. Check karein?"
    assert client.post(f"/api/review/{task.id}/answer", data={"value": "settled"}).status_code == 422
    assert client.post(f"/api/review/{task.id}/answer", data={"value": "resume"}).status_code == 200
    with Session(engine) as s:
        assert not cust(s, "Shabana ji").reminders_paused and customer_status(s, shabana).balance == owed


def test_dispute_later_keeps_reminders_paused(client, engine):
    with Session(engine) as s:
        deepak = cust(s, "Deepak bhaiya").id
    reply(client, deepak, "ye galat hai")
    reply(client, deepak, "maine nahi liya ye saman")  # a second reply replaces the first question
    with Session(engine) as s:
        [task] = open_reply_tasks(s)
    client.post(f"/api/review/{task.id}/answer", data={"value": "later"})
    with Session(engine) as s:
        assert cust(s, "Deepak bhaiya").reminders_paused and not open_reply_tasks(s)


def test_stop_turns_off_for_good_and_confirms_once(client, engine):
    with Session(engine) as s:
        sunita = cust(s, "Sunita aunty").id
    reply(client, sunita, "STOP")
    reply(client, sunita, "stop")
    with Session(engine) as s:
        c = cust(s, "Sunita aunty")
        assert c.stopped and not c.whatsapp_opt_in
        confirms = s.exec(select(CustomerMessage).where(CustomerMessage.customer_id == sunita,
                                                        CustomerMessage.direction == Direction.OUT,
                                                        CustomerMessage.text.contains("रिमाइंडर नहीं भेजे"))).all()
        assert len(confirms) == 1
        assert last_in(s, sunita).note_for_shopkeeper == "Sunita aunty ne reminder band karwa diye."
        assert request_reminder(s, mid(s), sunita, dry_run=True).status == "stopped"
        assert sunita not in {x.customer.id for x in select_batch_candidates(s, mid(s), DEMO_NOW)}
    assert "रिमाइंडर नहीं भेजे" in client.get(f"/customer/{sunita}/chat").text


def test_other_is_shown_as_a_message(client, engine):
    with Session(engine) as s:
        sunita = cust(s, "Sunita aunty").id
    reply(client, sunita, "Theek hai bhaiya")
    with Session(engine) as s:
        c, msg = cust(s, "Sunita aunty"), last_in(s, sunita)
        assert msg.intent == ReplyIntent.OTHER and msg.handled and msg.note_for_shopkeeper is None
        assert c.promise_date is None and not c.reminders_paused and not c.stopped
    assert '"Theek hai bhaiya"' in client.get("/app/reminders").text


def test_a_failing_reply_is_kept_as_a_plain_message(client, engine, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("bug")
    monkeypatch.setattr(replies, "apply_reply", boom)
    with Session(engine) as s:
        sunita = cust(s, "Sunita aunty").id
    reply(client, sunita, "Monday ko dunga")
    with Session(engine) as s:
        msg = last_in(s, sunita)
        assert msg.text == "Monday ko dunga" and msg.intent is None
