"""No made-up data by default (SAMPLE_DATA=false), and adding customers by voice card or by hand."""

from collections.abc import Iterator
from datetime import date

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine, select

from app.config import settings
from app.models import (
    AuditEvent,
    Customer,
    EntryKind,
    EntrySource,
    LedgerEntry,
    Merchant,
    PaymentChannel,
    QrSale,
    Scan,
    ScanStatus,
)
from app.seed import reset_and_seed, seed_initial
from app.services import customers, sarvam_client, vision, voice
from app.services.khata import customer_status
from app.services.matching import receive_payment
from tests.test_matching import cust, mid
from tests.test_scans import photo

TODAY = date(2026, 12, 18)


# ---------- An empty shop ----------

@pytest.fixture
def empty_engine(fixed_now, monkeypatch):
    monkeypatch.setattr(settings, "SAMPLE_DATA", False)
    monkeypatch.setattr(settings, "SHOP_NAME", "Firdous General Store")
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(eng)
    with Session(eng) as s:
        seed_initial(s, fixed_now)
    return eng


@pytest.fixture
def empty_client(empty_engine) -> Iterator:
    from fastapi.testclient import TestClient

    from app.db import get_session
    from app.main import app

    def override():
        with Session(empty_engine) as s:
            yield s

    app.dependency_overrides[get_session] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_starts_with_only_the_shop(empty_engine):
    with Session(empty_engine) as s:
        merchant = s.exec(select(Merchant)).one()
        assert merchant.shop_name == "Firdous General Store" and merchant.khata_started_on == TODAY
        assert s.exec(select(Customer)).all() == [] and s.exec(select(QrSale)).all() == []


def test_every_screen_works_empty(empty_client):
    for url in ("/", "/app", "/app/khata", "/app/reminders", "/app/bills", "/app/loan", "/app/review",
                "/app/scan", "/app/khata/new"):
        assert empty_client.get(url).status_code == 200, url
    assert "Khata abhi khaali hai" in empty_client.get("/app/khata").text
    stage = empty_client.get("/").text
    assert "Abhi koi customer nahi" in stage and 'src="about:blank"' in stage and "Ramesh" not in stage
    loan = empty_client.get("/api/loan/readiness").json()
    assert (loan["loan_ready"], loan["offer"], loan["months_of_sales"]) == (False, None, 0)
    assert "Abhi offer nahi" in empty_client.get("/app/loan").text


def test_reset_keeps_it_empty(empty_engine, fixed_now):
    reset_and_seed(empty_engine, fixed_now)
    with Session(empty_engine) as s:
        assert s.exec(select(Customer)).all() == [] and s.exec(select(Merchant)).one()


def test_demo_data_endpoints_are_disabled_for_a_live_shop(empty_client):
    assert empty_client.get("/health").json()["ai_mode"] == "unavailable"
    assert empty_client.post("/api/demo/reset").status_code == 404
    assert empty_client.post("/api/payments/simulate", json={
        "payer_name": "TEST PAYER", "amount": 100,
    }).status_code == 404
    assert empty_client.get("/pay/test-token").status_code == 404


def test_photo_is_never_filled_with_sample_rows(empty_client, empty_engine, tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "UPLOAD_DIR", tmp_path)
    sid = empty_client.post("/api/scan/khata", files={"image": ("page.jpg", photo(), "image/jpeg")}).json()["scan_id"]
    with Session(empty_engine) as s:
        scan = s.get(Scan, sid)
        assert scan.status == ScanStatus.FAILED and scan.extracted_json is None
        assert s.exec(select(LedgerEntry)).all() == []
    assert "AI abhi band hai" in empty_client.get(f"/app/scan/{sid}").text


def test_qr_payments_count_as_qr_sales(empty_engine):
    with Session(empty_engine) as s:
        m = mid(s)
        receive_payment(s, m, "SOME BUYER", 300, PaymentChannel.QR)
        receive_payment(s, m, "ANOTHER", 200, PaymentChannel.QR)
        sale = s.exec(select(QrSale)).one()
        assert (sale.sale_date, sale.amount, sale.txn_count) == (TODAY, 500, 2)


# ---------- Names ----------

@pytest.mark.parametrize("hindi, latin", [
    ("सागर", "sagar"), ("सुनीता आंटी", "sunita aanti"), ("पप्पू", "pappu"), ("ज़ाकिर", "zakir"),
    ("प्रिया", "priya"), ("मोहन लाल", "mohan lal"), ("अंकित", "ankit"),
])
def test_rules_transliteration(hindi, latin):
    assert customers.rules_to_latin(hindi) == latin


def test_to_latin_uses_sarvam_when_live(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(sarvam_client, "transliterate", lambda text, s, t: "saagar")
    assert customers.to_latin("सागर") == "Saagar"
    assert customers.to_latin("Sagar bhai") == "Sagar bhai"  # already Latin: kept as typed


def test_to_latin_falls_back_to_rules(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")

    def down(*args):
        raise sarvam_client.AIUnavailable("timeout")
    monkeypatch.setattr(sarvam_client, "transliterate", down)
    assert customers.to_latin("सागर") == "Sagar"


@pytest.mark.parametrize("raw, ok", [
    ("9876543210", "+919876543210"), ("+91 98765 43210", "+919876543210"), ("09876543210", "+919876543210"),
    ("919876543210", "+919876543210"),
])
def test_phone_numbers(raw, ok):
    assert customers.normalize_phone(raw) == ok


@pytest.mark.parametrize("raw", ["12345", "5876543210", "98765432100"])
def test_bad_phone_numbers(raw):
    with pytest.raises(ValueError):
        customers.normalize_phone(raw)


# ---------- The voice card and the form ----------

def test_voice_offers_a_new_customer(empty_engine):
    with Session(empty_engine) as s:
        reply = voice.handle_text(s, mid(s), "Sagar ko 500 udhaar likh do", "hi-IN")
        assert reply.text == "Sagar naam ka koi customer nahi mila. Naya customer bana dun?"
        assert reply.card["type"] == "new_customer" and reply.card["name"] == "Sagar"
        assert (reply.card["amount"], reply.card["kind"]) == (500, "UDHAAR")
        assert s.exec(select(Customer)).all() == []  # nothing is written until the card is saved


def test_voice_card_for_a_hindi_name(empty_engine, monkeypatch):
    from app.services.intents import Intent, IntentType
    card = voice._offer_new_customer(Intent(intent=IntentType.ADD_UDHAAR, customer_name="सागर", amount=500),
                                     "hi-IN").card
    assert (card["name"], card["name_native"], card["amount"]) == ("Sagar", "सागर", 500)


def test_save_from_voice_card(empty_client, empty_engine):
    r = empty_client.post("/api/customers", json={
        "name": "Sagar", "name_native": "सागर", "phone": "98765 43210", "amount": "500", "kind": "UDHAAR",
        "whatsapp_opt_in": True, "source": "VOICE", "from_voice": True})
    assert r.status_code == 201
    data = r.json()
    assert (data["name"], data["balance"], data["phone"]) == ("Sagar", 500, "+919876543210")
    assert data["message"] == "Sagar jud gaye. ₹500 udhaar likh diya."
    with Session(empty_engine) as s:
        c = s.get(Customer, data["customer_id"])
        assert (c.name_native, c.greeting_name, c.whatsapp_opt_in) == ("सागर", "Sagar ji", True)
        entry = s.exec(select(LedgerEntry)).one()
        assert (entry.kind, entry.amount, entry.source) == (EntryKind.UDHAAR, 500, EntrySource.VOICE)
        assert customer_status(s, c.id).balance == 500
        assert {e.action for e in s.exec(select(AuditEvent))} >= {"customer_created", "entry_added"}
        assert voice.state_for(mid(s)).last_customer_id == c.id  # "ab reminder bhej do" works next
    # The new customer is now found by voice.
    with Session(empty_engine) as s:
        assert voice.handle_text(s, mid(s), "Sagar ka kitna baaki hai", "hi-IN").card["amount"] == 500


def test_name_only_is_enough(empty_client):
    r = empty_client.post("/api/customers", json={"name": "Meena", "amount": "", "phone": ""})
    assert r.status_code == 201 and r.json()["entry"] is None and r.json()["balance"] == 0


def test_hindi_typed_name_gets_both_spellings(empty_client, empty_engine):
    cid = empty_client.post("/api/customers", json={"name": "सागर"}).json()["customer_id"]
    with Session(empty_engine) as s:
        c = s.get(Customer, cid)
        assert (c.display_name, c.name_native) == ("Sagar", "सागर")


@pytest.mark.parametrize("body, message", [
    ({"name": ""}, "Naam likhiye"),
    ({"name": "Sagar", "amount": "200000"}, "Amount ₹1 se ₹1,00,000 tak"),
    ({"name": "Sagar", "phone": "12345"}, "10 digit ka mobile number daaliye"),
    ({"name": "Sagar", "whatsapp_opt_in": True}, "WhatsApp reminder ke liye mobile number chahiye"),
])
def test_invalid_input(empty_client, body, message):
    r = empty_client.post("/api/customers", json=body)
    assert r.status_code == 422 and r.json()["message"] == message


def test_same_name_twice_points_to_the_existing_customer(empty_client):
    first = empty_client.post("/api/customers", json={"name": "Sagar"}).json()["customer_id"]
    again = empty_client.post("/api/customers", json={"name": "sagar "})
    assert again.status_code == 409 and again.json()["customer_id"] == first


def test_khata_form(empty_client, empty_engine):
    page = empty_client.get("/app/khata/new", params={"name": "Sagar", "amount": "500"}).text
    assert 'value="Sagar"' in page and "Mobile number" in page
    r = empty_client.post("/api/customers", headers={"HX-Request": "true"}, data={
        "name": "Sagar", "phone": "", "amount": "500", "kind": "PAYMENT", "source": "MANUAL"})
    assert r.status_code == 204 and r.headers["HX-Redirect"].startswith("/app/khata/")
    with Session(empty_engine) as s:
        entry = s.exec(select(LedgerEntry)).one()
        assert (entry.kind, entry.source) == (EntryKind.PAYMENT, EntrySource.MANUAL)
    assert "Sagar" in empty_client.get("/app/khata").text and "Sagar" in empty_client.get("/").text


def test_sample_shop_still_finds_existing_names(session):
    """With the sample shop, a known name never offers a new customer."""
    reply = voice.handle_text(session, mid(session), "Shabana ka kitna baaki hai", "hi-IN")
    assert reply.card["type"] == "balance" and cust(session, "Shabana ji")
