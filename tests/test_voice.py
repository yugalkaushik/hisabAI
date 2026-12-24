"""Voice: intent parsing (context.md section 6) and voice turns (system design 7.3).

Sarvam is never called: the rule parser stands in for the AI, and tests that need the AI or
speech to text replace those functions with stubs.
"""

from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app import clock
from app.models import (
    AuditEvent, Customer, CustomerMessage, Direction, EntrySource, LedgerEntry, Merchant, PendingAction,
    PendingStatus, Reminder, ReminderChannel, ReminderStatus,
)
from app.services import intents, sarvam_client, voice
from app.services.intents import IntentType, SummaryType, parse_amount, parse_intent, parse_rules
from app.services.khata import customer_status
from app.services.reminders import send_due_scheduled
from tests.test_matching import cust, mid


@pytest.fixture(autouse=True)
def fresh_conversation():
    voice.reset_state()
    yield
    voice.reset_state()


# ---------- Numbers and phrases ----------

@pytest.mark.parametrize("text, value", [
    ("300", 300), ("₹1,500", 1500), ("teen sau", 300), ("dedh hazaar", 1500), ("तीन सौ", 300),
    ("dhai sau", 250), ("sava sau", 125), ("paune do sau", 175), ("do hazaar paanch sau", 2500),
    ("डेढ़ हज़ार", 1500), ("5 hazaar", 5000), ("reminder bhej do", None), ("likh do", None),
])
def test_parse_amount(text, value):
    assert parse_amount(text) == value


PHRASES = [
    ("Ramesh ko 300 aur likh do", "ADD_UDHAAR", "Ramesh", 300, None, []),
    ("रमेश को तीन सौ उधार लिख दो", "ADD_UDHAAR", "रमेश", 300, None, []),
    ("Ramesh ka kitna udhaar hai?", "ASK_BALANCE", "Ramesh", None, None, []),
    ("Uska kitna baaki hai?", "ASK_BALANCE", None, None, None, []),
    ("Reminder bhej do", "SEND_REMINDER", None, None, None, []),
    ("Arif ko reminder bhejo", "SEND_REMINDER", "Arif", None, None, []),
    ("Sunita aunty ne 500 diye", "RECORD_PAYMENT", "Sunita aunty", 500, None, []),
    ("Dedh hazaar Gupta ji ke naam likho", "ADD_UDHAAR", "Gupta ji", 1500, None, []),
    ("Kul kitna udhaar hai?", "ASK_SUMMARY", None, None, "TOTAL_UDHAAR", []),
    ("Aaj kitna udhaar wapas aaya?", "ASK_SUMMARY", None, None, "TODAY_COLLECTION", []),
    ("Sabse zyada kiska baaki hai?", "ASK_SUMMARY", None, None, "TOP_DEBTORS", []),
    ("Supplier ko kitna dena hai?", "ASK_SUMMARY", None, None, "SUPPLIER_DUES", []),
    ("Aaj ke reminder taiyaar karo", "PREPARE_BATCH", None, None, None, []),
    ("Haan", "CONFIRM", None, None, None, []),
    ("haan sab bhej do", "CONFIRM", None, None, None, []),
    ("Sabko reminder bhejein", "CONFIRM", None, None, None, []),
    ("haan, sabko reminder bhej dijiye", "CONFIRM", None, None, None, []),
    ("sahi hai", "CONFIRM", None, None, None, []),
    ("Ramesh ko mat bhejo, baaki bhej do", "CONFIRM", None, None, None, ["Ramesh"]),
    ("Nahi", "CANCEL", None, None, None, []),
    ("cancel karo", "CANCEL", None, None, None, []),
    ("How much does Ramesh owe?", "ASK_BALANCE", "Ramesh", None, None, []),
    ("Add 300 for Ramesh", "ADD_UDHAAR", "Ramesh", 300, None, []),
    ("Send him a reminder", "SEND_REMINDER", None, None, None, []),
    ("ரமேஷ்க்கு எவ்வளவு பாக்கி?", "ASK_BALANCE", "ரமேஷ்", None, None, []),
    ("செல்விக்கு 200 ரூபாய் கடன் எழுது", "ADD_UDHAAR", "செல்வி", 200, None, []),
    ("நினைவூட்டல் அனுப்பு", "SEND_REMINDER", None, None, None, []),
    ("ஆமாம்", "CONFIRM", None, None, None, []),
    ("இல்லை", "CANCEL", None, None, None, []),
    ("loan kitna milega", "ASK_LOAN", None, None, None, []),
    ("mera karza status", "ASK_LOAN", None, None, None, []),
    ("loan chahiye", "ASK_LOAN", None, None, None, []),
]


@pytest.mark.parametrize("text, intent, name, amount, summary, exclude", PHRASES)
def test_rules_parse_every_phrase_in_the_docs(text, intent, name, amount, summary, exclude):
    got = parse_rules(text)
    assert got.intent.value == intent
    assert got.customer_name == name
    assert got.amount == amount
    assert (got.summary_type.value if got.summary_type else None) == summary
    assert got.exclude_customer_names == exclude


def test_ai_parser_is_used_and_validated(monkeypatch):
    monkeypatch.setattr(sarvam_client, "chat_json", lambda *a, **k: {
        "intent": "ADD_UDHAAR", "customer_name": "Ramesh", "amount": 300, "summary_type": None,
        "exclude_customer_names": []})
    got = parse_intent("Ramesh ke khate mein teen sau daal do", ["Ramesh doodh wala"], None, None)
    assert got.intent == IntentType.ADD_UDHAAR and got.amount == 300 and got.source == "ai"


def test_ai_cannot_invent_an_amount(monkeypatch):
    monkeypatch.setattr(sarvam_client, "chat_json", lambda *a, **k: {
        "intent": "ADD_UDHAAR", "customer_name": "Ramesh", "amount": 999, "summary_type": None,
        "exclude_customer_names": []})
    assert parse_intent("Ramesh ke khate mein daal do", [], None, None).amount is None


def test_ai_failure_or_bad_json_falls_back_to_rules(monkeypatch):
    def down(*a, **k):
        raise sarvam_client.AIUnavailable("timeout")

    monkeypatch.setattr(sarvam_client, "chat_json", down)
    assert parse_intent("Sabse zyada kiska baaki hai?", [], None, None).summary_type == SummaryType.TOP_DEBTORS
    monkeypatch.setattr(sarvam_client, "chat_json", lambda *a, **k: {"intent": "FLY", "amount": "lots"})
    assert parse_intent("Ramesh ka kitna udhaar hai?", [], None, None).intent == IntentType.ASK_BALANCE


def test_plain_yes_needs_no_ai_call(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("should not call the AI")

    monkeypatch.setattr(sarvam_client, "chat_json", boom)
    assert parse_intent("haan", [], None, "a yes or no").intent == IntentType.CONFIRM


def test_amount_out_of_range_is_dropped():
    assert intents.Intent(intent="ADD_UDHAAR", amount=500000).amount is None


def test_detect_language():
    assert voice.detect_language("Ramesh ka kitna udhaar hai?") == "hi-IN"
    assert voice.detect_language("रमेश का कितना") == "hi-IN"
    assert voice.detect_language("How much does Shabana owe?") == "en-IN"
    assert voice.detect_language("ரமேஷ்க்கு எவ்வளவு") == "ta-IN"


# ---------- Voice turns ----------

def turn(session, text):
    lang = voice.detect_language(text, None, voice.conversation_language(mid(session), "hi-IN"))
    return voice.handle_text(session, mid(session), text, lang)


def test_demo_steps_3_and_4(session):
    ask = turn(session, "Ramesh ko 300 aur likh do")
    assert ask.text == "Ramesh doodh wala ya Ramesh Sharma (2nd floor)?"
    assert ask.speak == "रमेश दूध वाला या रमेश शर्मा?"
    assert [o["label"] for o in ask.card["options"]] == ["Ramesh doodh wala", "Ramesh Sharma (2nd floor)"]

    ramesh = cust(session, "Ramesh doodh wala")
    readback = voice.pick_customer(session, mid(session), ramesh.id, "hi-IN")
    assert readback.text == "Ramesh doodh wala, ₹300 udhaar. Sahi hai?"
    assert readback.card["type"] == "confirm" and readback.card["lines"] == ["Abhi baaki ₹1,200", "Uske baad ₹1,500"]
    assert customer_status(session, ramesh.id).balance == 1200  # nothing written before "haan" (R7)

    done = turn(session, "haan")
    assert done.text == "Likh diya. Ab Ramesh doodh wala ka ₹1,500 baaki hai."
    entry = session.exec(select(LedgerEntry).where(LedgerEntry.customer_id == ramesh.id)
                         .order_by(LedgerEntry.id.desc())).first()
    assert entry.source == EntrySource.VOICE and entry.amount == 300

    balance = turn(session, "Ramesh ka kitna udhaar hai?")  # the last customer settles "which Ramesh"
    assert balance.text == "Ramesh doodh wala ka ₹1,500 baaki hai, 15 din se."
    assert balance.speak == "रमेश दूध वाला का ₹1,500 बाकी है, 15 दिन से।"


def test_saying_the_choice_works_too(session):
    turn(session, "Ramesh ko 300 aur likh do")
    assert turn(session, "doodh wala").text == "Ramesh doodh wala, ₹300 udhaar. Sahi hai?"


def test_demo_step_5_reminder_by_voice(session):
    ramesh = cust(session, "Ramesh doodh wala")
    assert turn(session, "Ramesh doodh wala ka kitna baaki hai").card["amount"] == 1200
    ask = turn(session, "Reminder bhej do")  # "use last customer"
    assert ask.text == "Ramesh doodh wala ko ₹1,200 ka reminder bhej doon?"
    assert session.exec(select(CustomerMessage).where(CustomerMessage.customer_id == ramesh.id)).all() == []
    assert turn(session, "haan").text == "Reminder app chat mein dikhaya. WhatsApp par nahi bheja."
    [msg] = session.exec(select(CustomerMessage).where(CustomerMessage.customer_id == ramesh.id,
                                                       CustomerMessage.direction == Direction.OUT)).all()
    assert "₹1,200" in msg.text and "/pay/" in msg.text


def test_reminder_warnings_by_voice(session):
    assert turn(session, "Gupta ji ko reminder bhejo").text == \
        "Gupta ji medical ko 3 din pehle reminder gaya tha. Phir bhi bhej doon?"
    assert turn(session, "nahi").text == "Theek hai, rehne diya."
    assert "haan nahi kaha" in turn(session, "Kavita madam ko reminder bhejo").text  # no opt-in: no question

    clock.set_fake_now(clock.now_ist().replace(hour=22))
    assert turn(session, "Arif ko reminder bhejo").text == "Abhi raat hai. Kal subah 9 baje bhej doon?"
    scheduled = turn(session, "haan")
    assert scheduled.text == "Arif bhai ka reminder kal subah 9 baje ke liye schedule kiya. Abhi nahi bheja."
    assert scheduled.card == {"type": "scheduled", "text": "Schedule hua. Abhi nahi bheja."}
    [reminder] = session.exec(select(Reminder).where(Reminder.customer_id == cust(session, "Arif bhai").id)).all()
    assert reminder.status == ReminderStatus.SCHEDULED and reminder.channel == ReminderChannel.SIMULATED
    assert session.exec(select(CustomerMessage).where(CustomerMessage.customer_id == reminder.customer_id)).all() == []

    next_morning = (clock.now_ist() + timedelta(days=1)).replace(hour=9, minute=1)
    clock.set_fake_now(next_morning)
    assert send_due_scheduled(session) == 1
    assert reminder.status == ReminderStatus.SENT
    assert session.exec(select(CustomerMessage).where(
        CustomerMessage.customer_id == reminder.customer_id, CustomerMessage.direction == Direction.OUT
    )).one().text == reminder.message_text


def test_payment_by_voice_and_cancel(session):
    sunita = cust(session, "Sunita aunty")
    assert turn(session, "Sunita aunty ne 500 diye").text == "Sunita aunty ne ₹500 diye. Sahi hai?"
    assert turn(session, "nahi").text == "Theek hai, rehne diya."
    assert customer_status(session, sunita.id).balance == 980
    turn(session, "Sunita aunty ne 500 diye")
    assert turn(session, "haan").text == "Jama kar liya. Ab Sunita aunty ka ₹480 baaki hai."


def test_pending_action_expires_after_2_minutes(session):
    turn(session, "Sunita aunty ne 500 diye")
    clock.set_fake_now(clock.now_ist() + timedelta(minutes=3))
    assert turn(session, "haan").text == "Ye baat purani ho gayi. Phir se boliye."
    assert session.exec(select(PendingAction)).one().status == PendingStatus.EXPIRED
    assert customer_status(session, cust(session, "Sunita aunty").id).balance == 980


def test_asks_for_the_amount(session):
    assert turn(session, "Pappu ko likh do").text == "Pappu chai wala ke liye kitne rupaye?"
    assert turn(session, "dhai sau").text == "Pappu chai wala, ₹250 udhaar. Sahi hai?"


def test_batch_by_voice_with_one_left_out(session):
    ask = turn(session, "Aaj ke reminder taiyaar karo")
    assert ask.text == "Aaj 6 logon ko reminder bhej doon? Kul ₹4,850."
    assert len(ask.card["lines"]) == 6
    done = turn(session, "Arif ko mat bhejo, baaki bhej do")
    assert done.text == "5 reminder app chat mein dikhaye. WhatsApp par nahi bheje. Arif bhai ko nahi bheja."


def test_haan_approves_a_batch_prepared_by_tap(session):
    from app.services.reminders import prepare_batch

    prepare_batch(session, mid(session))
    assert turn(session, "haan, sab bhej do").text == \
        "6 reminder app chat mein dikhaye. WhatsApp par nahi bheje."
    assert turn(session, "haan").text == "Abhi haan karne ke liye kuch nahi hai."


def test_summaries_come_from_the_database(session):
    assert turn(session, "Kul kitna udhaar hai?").text == "Kul ₹23,400 udhaar baaki hai, 41 logon par."
    assert turn(session, "Aaj kitna udhaar wapas aaya?").text == "Aaj ₹0 wapas aaya, 0 logon se."
    top = turn(session, "Sabse zyada kiska baaki hai?")
    assert top.text == "Sabse zyada baaki: Gupta ji medical ₹3,100, Pappu chai wala ₹2,350, Ramesh doodh wala ₹1,200."
    supplier = turn(session, "Supplier ko kitna dena hai?").text
    assert supplier.startswith("Agle 30 din mein suppliers ko ₹31,000 dena hai. Sabse pehle Agarwal Traders ko ₹12,400")


def test_unknown_customer_and_unknown_words(session):
    reply = turn(session, "Selvi ko 200 likh do")
    assert reply.text == "Selvi naam ka koi customer nahi mila. Naya customer bana dun?"
    assert reply.card == {"type": "new_customer", "name": "Selvi", "name_native": "", "amount": 200,
                          "kind": "UDHAAR", "with_entry": True}
    assert turn(session, "kuch bhi").text.startswith("Maaf kijiye, samajh nahi aaya.")


def test_english_and_tamil_replies(session):
    assert turn(session, "How much does Shabana owe?").text == "Shabana ji owes ₹720, for 5 days."
    # Tamil needs the AI to write the reply; without it the English line is used.
    tamil = voice.handle_text(session, mid(session), "Shabana ka kitna baaki hai", "ta-IN")
    assert tamil.text == "Shabana ji owes ₹720, for 5 days." and tamil.lang == "en-IN"


def test_tamil_reply_must_keep_the_numbers(session, monkeypatch):
    monkeypatch.setattr(sarvam_client, "chat_text", lambda *a, **k: "ஷபானா ஜி ₹720 பாக்கி, 5 நாட்களாக.")
    assert voice.handle_text(session, mid(session), "Shabana ka kitna baaki hai", "ta-IN").lang == "ta-IN"
    monkeypatch.setattr(sarvam_client, "chat_text", lambda *a, **k: "ஷபானா ஜி ₹700 பாக்கி.")
    assert voice.handle_text(session, mid(session), "Shabana ka kitna baaki hai", "ta-IN").lang == "en-IN"


def test_transcript_goes_to_the_audit_log(session):
    turn(session, "Kul kitna udhaar hai?")
    actions = [e.action for e in session.exec(select(AuditEvent))]
    assert "voice_turn" in actions and "voice_intent" in actions


# ---------- HTTP ----------

def test_turn_with_text_over_http(client):
    r = client.post("/api/voice/turn", data={"text": "Kul kitna udhaar hai?"})
    body = r.json()
    assert body["reply"]["text"] == "Kul ₹23,400 udhaar baaki hai, 41 logon par."
    assert body["reply"]["audio_url"] is None  # no Sarvam in tests: the browser voice speaks it
    assert body["transcript"] == "Kul kitna udhaar hai?" and body["language"] == "hi-IN"


def test_confirm_and_pick_over_http(client, engine):
    ask = client.post("/api/voice/turn", data={"text": "Ramesh ko 300 aur likh do"}).json()
    ramesh_id = ask["card"]["options"][0]["customer_id"]
    readback = client.post("/api/voice/pick", json={"customer_id": ramesh_id}).json()
    assert readback["card"]["type"] == "confirm"
    done = client.post("/api/voice/confirm", json={"pending_action_id": readback["card"]["id"], "answer": "yes"}).json()
    assert done["reply"]["text"] == "Likh diya. Ab Ramesh doodh wala ka ₹1,500 baaki hai."
    again = client.post("/api/voice/confirm", json={"pending_action_id": readback["card"]["id"], "answer": "yes"}).json()
    assert again["reply"]["text"] == "Ye baat purani ho gayi. Phir se boliye."
    with Session(engine) as s:
        assert customer_status(s, ramesh_id).balance == 1500  # written once
    assert client.post("/api/voice/confirm", json={"pending_action_id": 1, "answer": "maybe"}).status_code == 422
    assert client.post("/api/voice/pick", json={"customer_id": 99999}).status_code == 404


def test_audio_without_live_ai_asks_to_type(client):
    r = client.post("/api/voice/turn", files={"audio": ("turn.webm", b"\x1aE\xdf\xa3" + b"\x00" * 500, "audio/webm")})
    assert r.status_code == 503 and r.json()["error"] == "stt_unavailable"


def test_audio_is_transcribed_with_customer_names(client, monkeypatch):
    seen = {}

    def fake_stt(data, filename, mime, language, keyterms):
        seen.update(filename=filename, mime=mime, keyterms=keyterms)
        return "Ramesh doodh wala ka kitna baaki hai", "hi-IN"

    monkeypatch.setattr(sarvam_client, "speech_to_text", fake_stt)
    r = client.post("/api/voice/turn", files={"audio": ("turn.webm", b"\x1aE\xdf\xa3" + b"\x00" * 500, "audio/webm")})
    body = r.json()
    assert body["transcript"] == "Ramesh doodh wala ka kitna baaki hai"
    assert body["reply"]["text"] == "Ramesh doodh wala ka ₹1,200 baaki hai, 15 din se."
    assert seen["mime"] == "audio/webm" and "Ramesh doodh wala" in seen["keyterms"]


def test_bad_audio_and_empty_turns(client):
    assert client.post("/api/voice/turn", files={"audio": ("x.txt", b"hello" * 100, "text/plain")}).status_code == 415
    assert client.post("/api/voice/turn", data={}).status_code == 422
    big = b"\x00" * (3 * 1024 * 1024 + 10)
    assert client.post("/api/voice/turn", files={"audio": ("t.webm", big, "audio/webm")}).status_code == 413


def test_demo_reset_forgets_the_conversation(client):
    client.post("/api/voice/turn", data={"text": "Ramesh doodh wala ka kitna baaki hai"})
    assert voice.state_for(1).last_customer_id is not None
    client.post("/api/demo/reset")
    assert voice.state_for(1).last_customer_id is None


def test_loan_voice_command(session):
    merchant = session.exec(select(Merchant)).one()
    reply = voice.handle_text(session, merchant.id, "loan kitna milega", "hi-IN")
    assert reply.intent == "ASK_LOAN"
    assert reply.card is not None
    assert reply.card["type"] == "loan"
    assert "score" in reply.card
    assert reply.card["navigate"] == "/app/loan"


def test_demo_reset_only_resets_the_request_database(client, engine):
    with Session(engine) as session:
        merchant = session.exec(select(Merchant)).one()
        session.add(
            Customer(
                merchant_id=merchant.id,
                display_name="Reset isolation marker",
                name_latin="Reset isolation marker",
            )
        )
        session.commit()

    response = client.post("/api/demo/reset")

    assert response.status_code == 200
    with Session(engine) as session:
        assert session.exec(
            select(Customer).where(Customer.display_name == "Reset isolation marker")
        ).first() is None
        assert len(session.exec(select(Customer)).all()) == 42
