"""Photo scans: khata page and supplier bill (system design 7.1 and 7.2, rules R6 and R8).

Today is Friday 18 Dec 2026, 18:30 IST. Sarvam is never called: the live pipeline is stubbed.
"""

import io
from datetime import date, timedelta

import pytest
from PIL import Image
from sqlmodel import Session, select

from app.config import settings
from app.models import (
    AuditEvent, Customer, EntrySource, LedgerEntry, Payable, ReviewKind, ReviewStatus, ReviewTask, Scan, ScanKind,
    ScanStatus, Supplier,
)
from app.services import sarvam_client, vision
from app.services.khata import all_statuses, customer_status, outstanding
from app.services.sarvam_client import AIUnavailable
from tests.test_matching import cust, mid

TODAY = date(2026, 12, 18)


@pytest.fixture(autouse=True)
def uploads(tmp_path, monkeypatch):
    monkeypatch.setattr(vision, "UPLOAD_DIR", tmp_path / "scans")


def photo(color=(240, 238, 228), size=(1200, 1600), exif_orientation: int | None = None) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(buf, "JPEG", exif=exif)
    else:
        img.save(buf, "JPEG")
    return buf.getvalue()


def scan_khata(session, data: dict | None = None, image: bytes | None = None) -> Scan:
    """Start and read a khata scan. With `data`, that is what the AI 'read'."""
    scan, needs = vision.start_scan(session, mid(session), ScanKind.KHATA, image or photo())
    if needs:
        if data is not None:
            scan.extracted_json = vision._validate(ScanKind.KHATA, data)
            vision._mark_ready(session, scan)
            session.commit()
        else:
            vision.run_scan(session.get_bind(), scan.id)
    session.refresh(scan)
    return scan


def row(name, amount, kind="UDHAAR", confidence=0.95, name_latin=""):
    return {"name": name, "name_latin": name_latin, "amount": amount, "kind": kind, "date": None,
            "raw": f"{name} {amount}", "confidence": confidence}


def confirm_all(session, scan, edits: dict | None = None) -> vision.KhataSaved:
    table = vision.khata_table(session, scan)
    rows = []
    for r in table.rows:
        item = {"index": r.index, "customer": str(r.customer_id) if r.customer_id else "new", "name": r.new_name,
                "kind": r.kind if r.kind != "UNCLEAR" else "UDHAAR", "amount": r.amount or 1}
        item.update((edits or {}).get(r.index, {}))
        rows.append(vision.ConfirmRow.model_validate(item))
    return vision.confirm_khata(session, scan, rows)


# ---------- Image ----------

def test_prepare_image_fixes_rotation_and_size():
    jpeg, sha = vision.prepare_image(photo(size=(3000, 1000), exif_orientation=6))
    img = Image.open(io.BytesIO(jpeg))
    assert img.size == (667, 2000)  # rotated to portrait, longest side 2000
    assert len(sha) == 64
    with pytest.raises(vision.BadImage):
        vision.prepare_image(b"not an image at all")
    with pytest.raises(vision.BadImage):
        vision.prepare_image(b"")


# ---------- The sample page (context.md 5.1) ----------

def test_sample_page_table_matches_the_doc(session):
    scan = scan_khata(session)
    assert scan.status == ScanStatus.READY and scan.used_fixture
    table = vision.khata_table(session, scan)
    got = [(r.name, r.kind, r.amount, r.review, r.new) for r in table.rows]
    assert got == [
        ("सुनीता आंटी", "UDHAAR", 200, False, False),
        ("पप्पू चाय", "UDHAAR", 150, False, False),
        ("Golu", "UDHAAR", 90, False, True),
        ("शबाना जी", "UDHAAR", 300, False, False),
        ("Arif", "UDHAAR", 150, True, False),
        ("नेहा दीदी", "PAYMENT", 300, False, False),
    ]
    names = {r.name: session.get(Customer, r.customer_id).display_name for r in table.rows if r.customer_id}
    assert names == {"सुनीता आंटी": "Sunita aunty", "पप्पू चाय": "Pappu chai wala", "शबाना जी": "Shabana ji",
                     "Arif": "Arif bhai", "नेहा दीदी": "Neha didi"}
    arif = table.rows[4]
    assert arif.name_flag and arif.amount_flag and arif.reasons == ["Likhaai saaf nahi"]
    # The yellow row is also a question for the shopkeeper.
    task = session.exec(select(ReviewTask).where(ReviewTask.kind == ReviewKind.ENTRY_CONFIRM)).one()
    assert task.payload == {"scan_id": scan.id, "rows": [4]} and task.status == ReviewStatus.OPEN


def test_nothing_is_written_before_confirm_r6(session):
    before = session.exec(select(LedgerEntry)).all()
    scan_khata(session)
    assert len(session.exec(select(LedgerEntry)).all()) == len(before)
    assert outstanding(all_statuses(session, mid(session))) == (23_400, 41)
    assert session.exec(select(Customer).where(Customer.display_name == "Golu")).first() is None


def test_confirm_writes_photo_entries_and_new_customer(session):
    scan = scan_khata(session)
    saved = confirm_all(session, scan)
    assert (saved.count, saved.udhaar, saved.jama, saved.new_customers) == (6, 890, 300, ["Golu"])
    assert outstanding(all_statuses(session, mid(session))) == (23_990, 41)  # demo step 2

    golu = cust(session, "Golu")
    assert golu.whatsapp_opt_in is False and golu.greeting_name == "Golu ji"
    entries = session.exec(select(LedgerEntry).where(LedgerEntry.scan_id == scan.id)).all()
    assert len(entries) == 6 and {e.source for e in entries} == {EntrySource.PHOTO}
    assert customer_status(session, cust(session, "Neha didi").id).balance == 0
    assert session.get(Scan, scan.id).status == ScanStatus.CONFIRMED
    task = session.exec(select(ReviewTask).where(ReviewTask.kind == ReviewKind.ENTRY_CONFIRM)).one()
    assert task.status == ReviewStatus.ANSWERED and task.answer == "confirmed"
    actions = [e.action for e in session.exec(select(AuditEvent))]
    assert "scan_confirmed" in actions and "customer_created" in actions and actions.count("scan_row_confirmed") == 6
    # Saving twice is refused.
    with pytest.raises(vision.ScanClosed):
        confirm_all(session, scan)
    assert vision.khata_saved(session, scan).new_customers == ["Golu"]


def test_shopkeeper_edits_and_left_out_lines(session):
    scan = scan_khata(session)
    arif = cust(session, "Arif bhai")
    saved = confirm_all(session, scan, {4: {"amount": 160}, 5: {"include": False}})
    assert saved.count == 5 and saved.jama == 0
    assert customer_status(session, arif.id).balance == 860 + 160
    assert customer_status(session, cust(session, "Neha didi").id).balance == 300  # line left out
    edited = [e.details for e in session.exec(select(AuditEvent).where(AuditEvent.action == "scan_row_confirmed"))
              if e.details["edited"]]
    assert [(d["row"], d["ai_amount"], d["amount"]) for d in edited] == [(4, 150, 160)]


def test_confirm_validation(session):
    scan = scan_khata(session)
    with pytest.raises(ValueError):
        vision.confirm_khata(session, scan, [vision.ConfirmRow(index=0, include=False, customer="new", kind="UDHAAR", amount=1)])
    with pytest.raises(ValueError):  # not a customer of this shop
        vision.confirm_khata(session, scan, [vision.ConfirmRow(index=0, customer="99999", kind="UDHAAR", amount=5)])
    with pytest.raises(ValueError):  # a row that is not in the scan
        vision.confirm_khata(session, scan, [vision.ConfirmRow(index=30, customer="new", name="X", kind="UDHAAR", amount=5)])
    with pytest.raises(Exception):
        vision.ConfirmRow(index=0, customer="3", kind="UDHAAR", amount=0)
    with pytest.raises(Exception):
        vision.ConfirmRow(index=0, customer="3", kind="UDHAAR", amount=1_00_001)
    assert session.get(Scan, scan.id).status == ScanStatus.READY


def test_two_new_rows_with_the_same_name_make_one_customer(session):
    scan = scan_khata(session, {"rows": [row("Bholu", 50), row("Bholu", 70)], "page_total": None})
    saved = confirm_all(session, scan)
    assert saved.new_customers == ["Bholu"]
    assert customer_status(session, cust(session, "Bholu").id).balance == 120


def test_new_customer_written_in_devanagari_keeps_both_spellings(session):
    scan = scan_khata(session, {"rows": [row("भोलू", 50, name_latin="Bholu")], "page_total": None})
    confirm_all(session, scan)
    c = cust(session, "Bholu")
    assert c.name_native == "भोलू" and c.name_latin == "Bholu"


# ---------- Review rules (R8) and name matching ----------

def test_review_rules_r8(session):
    scan = scan_khata(session, {"rows": [
        row("Raju", 12_000),  # amount > 10,000
        row("Deepak", 0),  # no amount
        row("Ramesh", 100),  # fits two customers
        row("Vikas", 200, confidence=0.79),  # low confidence
        row("Sunita", 100, kind="UNCLEAR"),
        row("Shabana", 300),  # fine
    ], "page_total": None})
    rows = vision.khata_table(session, scan).rows
    assert rows[0].reasons == ["Amount bahut bada hai"] and rows[0].amount_flag
    assert rows[1].reasons == ["Amount nahi mila"]
    assert rows[2].reasons == ["Is naam ke do customer hain"] and rows[2].customer_id is None
    assert [o.label for o in rows[2].options] == ["Ramesh doodh wala", "Ramesh Sharma (2nd floor)"]
    assert rows[3].reasons == ["Likhaai saaf nahi"]
    assert rows[4].reasons == ["Udhaar ya jama?"] and rows[4].kind_flag
    assert not rows[5].review
    task = session.exec(select(ReviewTask).where(ReviewTask.kind == ReviewKind.ENTRY_CONFIRM)).one()
    assert task.payload["rows"] == [0, 1, 2, 3, 4]
    assert "5 lines" in task.question_text


def test_name_match_thresholds(session):
    customers = list(session.exec(select(Customer)))
    c, _, verdict = vision.match_name(["Sunitaa"], customers)
    assert verdict == "match" and c.display_name == "Sunita aunty"
    c, options, verdict = vision.match_name(["Deepu"], customers)  # between 60 and 85: ask
    assert verdict == "which_name" and c is None and options[0].label == "Deepak bhaiya"
    assert vision.match_name(["Golu bhai"], customers)[2] == "new"  # "bhai" alone is not a match
    c, _, verdict = vision.match_name(["Gupta ji"], customers)  # exact name wins over a partial one
    assert verdict == "match" and c.display_name == "Gupta ji medical"


def test_page_total_that_does_not_add_up_makes_every_row_yellow(session):
    ok = scan_khata(session, {"rows": [row("Raju", 100), row("Vikas", 50)], "page_total": 150})
    assert not vision.khata_table(session, ok).total_mismatch
    bad = scan_khata(session, {"rows": [row("Raju", 100), row("Vikas", 50)], "page_total": 250},
                     image=photo((10, 20, 30)))
    table = vision.khata_table(session, bad)
    assert table.total_mismatch and all(r.review for r in table.rows)


# ---------- The AI pipeline ----------

@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(settings, "SCAN_PIPELINE", "parse")
    calls = {"parse": 0, "chat": 0}

    def parse(image, filename, mime, deadline, language=None, content_type="handwritten"):
        calls["parse"] += 1
        return "18/12\nरमेश 300\nPappu 150", "job-1"

    def chat(messages, schema, name, max_tokens=300, timeout=6):
        calls["chat"] += 1
        assert "Ramesh doodh wala" in messages[0]["content"]  # known names help the reading
        return {"rows": [row("रमेश", "300", name_latin="Ramesh") | {"date": "2026-12-18"}, row("Pappu", 150)],
                "page_total": None}

    monkeypatch.setattr(sarvam_client, "parse_document", parse)
    monkeypatch.setattr(sarvam_client, "chat_json", chat)
    return calls


def test_live_pipeline_reads_rows(session, live):
    scan = scan_khata(session)
    assert scan.status == ScanStatus.READY and not scan.used_fixture
    assert scan.doc_job_id == "job-1" and scan.ocr_text.startswith("18/12")
    rows = vision.khata_table(session, scan).rows
    assert [(r.name, r.amount, r.entry_date) for r in rows] == [("रमेश", 300, TODAY), ("Pappu", 150, TODAY)]
    assert rows[0].reasons == ["Is naam ke do customer hain"]
    assert live == {"parse": 1, "chat": 1}


def test_same_photo_again_reuses_the_result(session, live):
    first = scan_khata(session)
    again = scan_khata(session)
    assert again.id != first.id and again.status == ScanStatus.READY
    assert again.extracted_json == first.extracted_json
    assert live == {"parse": 1, "chat": 1}  # no second AI call


def test_slow_or_broken_ai_falls_back_to_the_sample(session, live, monkeypatch):
    def slow(*args, **kwargs):
        raise AIUnavailable("document job timed out")

    monkeypatch.setattr(sarvam_client, "parse_document", slow)
    scan = scan_khata(session)
    assert scan.status == ScanStatus.READY and scan.used_fixture and "timed out" in scan.error
    assert len(vision.khata_table(session, scan).rows) == 6

    monkeypatch.setattr(sarvam_client, "parse_document", lambda *a, **k: ("text", "job-2"))
    monkeypatch.setattr(sarvam_client, "chat_json", lambda *a, **k: {"rows": [], "page_total": None})
    empty = scan_khata(session, image=photo((1, 2, 3)))
    assert empty.used_fixture  # no rows is not a result


def test_extract_pipeline_unwraps_values(session, live, monkeypatch):
    monkeypatch.setattr(settings, "SCAN_PIPELINE", "extract")
    monkeypatch.setattr(sarvam_client, "extract_document", lambda *a, **k: ({
        "rows": [{"name": {"value": "Raju"}, "name_latin": {"value": "Raju"}, "amount": {"value": 80, "confidence": 0.9},
                  "kind": {"value": "UDHAAR"}, "date": {"value": None}, "raw": {"value": "Raju 80"},
                  "confidence": {"value": 0.9}}],
        "page_total": {"value": None}}, "job-3"))
    scan = scan_khata(session)
    assert [(r.name, r.amount) for r in vision.khata_table(session, scan).rows] == [("Raju", 80)]


def test_run_scan_never_leaves_a_scan_stuck(session, monkeypatch):
    scan, _ = vision.start_scan(session, mid(session), ScanKind.KHATA, photo())

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(vision, "extract", boom)
    vision.run_scan(session.get_bind(), scan.id)
    session.refresh(scan)
    assert scan.status == ScanStatus.FAILED


def test_bad_ai_values_are_cleaned():
    result = vision.KhataResult.model_validate({"rows": [
        {"name": "  Raju  ", "amount": "₹1,600", "kind": "jama", "date": "18/12", "raw": "", "confidence": 7},
        {"name": "", "amount": 5, "kind": "UDHAAR", "date": None, "raw": "", "confidence": 0.9},
    ], "page_total": "abc"})
    r = result.rows[0]
    assert (r.name, r.amount, r.kind, r.date, r.confidence) == ("Raju", 1600, "UNCLEAR", None, 1.0)
    assert len(result.rows) == 1 and result.page_total is None


# ---------- Supplier bill (context.md 5.2, demo step 10) ----------

def scan_bill(session, data: dict | None = None, image: bytes | None = None) -> Scan:
    scan, needs = vision.start_scan(session, mid(session), ScanKind.BILL, image or photo((250, 250, 250)))
    if needs:
        if data is not None:
            scan.extracted_json = vision._validate(ScanKind.BILL, data)
            vision._mark_ready(session, scan)
            session.commit()
        else:
            vision.run_scan(session.get_bind(), scan.id)
    session.refresh(scan)
    return scan


def bill(**changes) -> dict:
    data = {"supplier_name": "Gupta Namkeen Bhandar", "supplier_gstin": None, "bill_number": "457",
            "bill_date": "2026-12-18", "total_amount": 4250, "due_date": None, "payment_terms_days": 15,
            "items": [], "confidence": 0.93}
    return data | changes


def save_bill(session, scan, **changes) -> Payable:
    v = vision.bill_view(session, scan)
    body = {"supplier_name": v.supplier_name, "bill_number": v.bill_number or "", "bill_date": v.bill_date,
            "amount": v.amount, "due_date": v.due_date} | changes
    return vision.confirm_bill(session, scan, vision.BillConfirm.model_validate(body))[0]


def test_sample_bill(session):
    scan = scan_bill(session)
    v = vision.bill_view(session, scan)
    assert (v.supplier_name, v.amount, v.bill_date, v.due_date, v.due_assumed) == (
        "Gupta Namkeen Bhandar", 4250, TODAY, TODAY + timedelta(days=15), False)
    assert v.items_total == 4250 and not v.reasons and v.supplier_id is None
    assert session.exec(select(Payable)).all().__len__() == 3  # nothing saved before the tap

    payable = save_bill(session, scan)
    supplier = session.get(Supplier, payable.supplier_id)
    assert (supplier.name, supplier.gstin, payable.amount, payable.due_date_assumed) == (
        "Gupta Namkeen Bhandar", "09ABCDE0000F1Z0", 4250, False)
    assert (payable.due_date - TODAY).days == 15 and payable.scan_id == scan.id
    # Saving the same bill again is refused.
    again = scan_bill(session, bill(), image=photo((200, 200, 200)))
    assert vision.bill_view(session, again).duplicate
    with pytest.raises(vision.DuplicateBill):
        save_bill(session, again)


def test_bill_due_dates(session):
    assert vision.due_date_for(TODAY, "2027-01-10", None) == (date(2027, 1, 10), False)
    assert vision.due_date_for(TODAY, None, 7) == (TODAY + timedelta(days=7), False)
    assert vision.due_date_for(TODAY, None, None) == (TODAY + timedelta(days=15), True)
    assert vision.due_date_for(TODAY, "2026-12-01", None) == (TODAY + timedelta(days=15), True)

    scan = scan_bill(session, bill(payment_terms_days=None))
    assert vision.bill_view(session, scan).due_assumed
    kept = save_bill(session, scan)
    assert kept.due_date_assumed  # the shopkeeper kept the date the app picked

    other = scan_bill(session, bill(bill_number="458", payment_terms_days=None), image=photo((9, 9, 9)))
    changed = save_bill(session, other, due_date=TODAY + timedelta(days=20))
    assert not changed.due_date_assumed


def test_bill_flags_and_existing_supplier(session):
    scan = scan_bill(session, bill(supplier_name="AGARWAL TRADERS", total_amount=5000, confidence=0.6,
                                   bill_date=None, items=[{"name": "Atta", "qty": None, "amount": 4000},
                                                          {"name": "Dal", "qty": None, "amount": 900}]))
    v = vision.bill_view(session, scan)
    assert v.supplier_id is not None and v.supplier_name == "Agarwal Traders"
    assert v.amount_flag and v.supplier_flag and v.date_flag and v.bill_date == TODAY
    assert "Items ka jod ₹4,900 hai, total ₹5,000 likha hai" in v.reasons
    payable = save_bill(session, scan)
    assert session.exec(select(Supplier).where(Supplier.name == "Agarwal Traders")).one().id == payable.supplier_id
    with pytest.raises(ValueError):
        save_bill(session, scan_bill(session, bill(bill_number="9"), image=photo((5, 5, 5))),
                  due_date=TODAY - timedelta(days=1))


# ---------- HTTP ----------

def test_http_khata_flow(client, engine):
    up = client.post("/api/scan/khata", files={"image": ("page.jpg", photo(), "image/jpeg")})
    assert up.status_code == 200
    sid = up.json()["scan_id"]
    status = client.get(f"/api/scan/{sid}").json()
    assert status["status"] == "READY" and status["used_fixture"] and len(status["rows"]) == 6
    assert [r["review"] for r in status["rows"]] == [False, False, False, False, True, False]

    page = client.get(f"/app/scan/{sid}")
    assert page.status_code == 200
    assert "Confirm and save" in page.text and "Fixtures" in page.text and "cell-unsure" in page.text
    assert "+ Naya customer: Golu" in page.text
    assert client.get(f"/api/scan/{sid}/image").headers["content-type"] == "image/jpeg"

    # The HTMX form: one field per cell, unchecked lines send no "include".
    form = {}
    for r in status["rows"]:
        f = f"rows-{r['index']}-"
        form |= {f + "customer": str(r["customer_id"]) if r["customer_id"] else "new", f + "kind": r["kind"],
                 f + "amount": str(r["amount"]), f + "name": r["name_latin"]}
        if r["index"] != 5:
            form[f + "include"] = "on"
    saved = client.post(f"/api/scan/{sid}/confirm", data=form, headers={"HX-Request": "true"})
    assert saved.status_code == 200 and "5 entries khata mein likh di" in saved.text
    assert "₹24,290" in saved.text  # Neha's jama was left out
    again = client.post(f"/api/scan/{sid}/confirm", data=form, headers={"HX-Request": "true"})
    assert again.status_code == 204 and "pehle hi save" in again.headers["HX-Trigger"]
    assert "5 entries khata mein likh di" in client.get(f"/app/scan/{sid}").text
    with Session(engine) as s:
        assert outstanding(all_statuses(s, mid(s)))[0] == 24_290


def test_http_bill_flow_and_bills_page(client):
    sid = client.post("/api/scan/bill", files={"image": ("bill.png", photo(), "image/jpeg")}).json()["scan_id"]
    b = client.get(f"/api/scan/{sid}").json()["bill"]
    assert "Due date assumed" not in client.get(f"/app/scan/{sid}").text
    body = {k: b[k] for k in ("supplier_name", "bill_number", "bill_date", "amount", "due_date")}
    saved = client.post(f"/api/scan/{sid}/confirm", json=body).json()
    assert saved["supplier"] == "Gupta Namkeen Bhandar" and saved["due_in_days"] == 15 and not saved["due_date_assumed"]
    bills = client.get("/app/bills").text
    assert "Gupta Namkeen Bhandar" in bills and "₹35,250" in bills
    assert "₹35,250" in client.get("/app").text  # home tile: supplier dues in 30 days

    paid = client.post(f"/api/bills/{saved['payable_id']}/paid")
    assert paid.json() == {"ok": True}
    assert client.post(f"/api/bills/{saved['payable_id']}/paid").status_code == 409
    assert "₹31,000" in client.get("/app/bills").text


def test_http_upload_errors_and_discard(client):
    assert client.post("/api/scan/khata", files={"image": ("a.txt", b"hello", "text/plain")}).status_code == 415
    assert client.post("/api/scan/khata", files={"image": ("a.jpg", b"garbage" * 50, "image/jpeg")}).status_code == 422
    big = b"\xff\xd8" + b"\x00" * (vision.MAX_UPLOAD_BYTES + 10)
    assert client.post("/api/scan/khata", files={"image": ("a.jpg", big, "image/jpeg")}).status_code == 413
    assert client.get("/api/scan/9999").status_code == 404

    sid = client.post("/api/scan/khata", files={"image": ("p.jpg", photo(), "image/jpeg")}).json()["scan_id"]
    assert "Table kholo" in client.get("/app").text  # the yellow row is a question on home
    gone = client.post(f"/api/scan/{sid}/discard", headers={"HX-Request": "true"})
    assert gone.headers["HX-Redirect"] == "/app/scan?kind=khata"
    assert client.get(f"/api/scan/{sid}").json()["error"] == "discarded"
    assert "Table kholo" not in client.get("/app").text
    assert client.post(f"/api/scan/{sid}/confirm", json={"rows": []}).status_code == 409


def test_scan_pages_render(client):
    assert "Khata page" in client.get("/app/scan").text and "Supplier bill" in client.get("/app/scan?kind=bill").text
    assert client.get("/app/bills").status_code == 200


# ---------- Demo script, steps 1 to 11 (docs/context.md section 8) ----------

def test_demo_script_with_the_photo(client, engine):
    # Step 1: starting numbers.
    home = client.get("/app").text
    assert "₹23,400" in home and "₹31,000" in home
    # Step 2: the notebook page, six rows with Arif yellow, then confirm.
    sid = client.post("/api/scan/khata", files={"image": ("page.jpg", photo(), "image/jpeg")}).json()["scan_id"]
    rows = client.get(f"/api/scan/{sid}").json()["rows"]
    assert [r["name"] for r in rows if r["review"]] == ["Arif"]
    confirm = [{"index": r["index"], "customer": str(r["customer_id"]) if r["customer_id"] else "new",
                "name": r["name_latin"], "kind": r["kind"], "amount": r["amount"]} for r in rows]
    assert client.post(f"/api/scan/{sid}/confirm", json={"rows": confirm}).json()["outstanding"] == 23_990

    with Session(engine) as s:
        ramesh_id = cust(s, "Ramesh doodh wala").id
    # Step 3: "Ramesh ko 300 aur likh do", pick doodh wala, haan.
    ask = client.post("/api/voice/turn", data={"text": "Ramesh ko 300 aur likh do"}).json()
    assert ask["card"]["type"] == "pick"
    readback = client.post("/api/voice/pick", json={"customer_id": ramesh_id}).json()
    client.post("/api/voice/confirm", json={"pending_action_id": readback["card"]["id"], "answer": "yes"})
    # Step 4.
    assert client.post("/api/voice/turn", data={"text": "Ramesh ka kitna udhaar hai?"}).json()["card"]["amount"] == 1500
    # Step 5: "Reminder bhej do", "haan".
    remind = client.post("/api/voice/turn", data={"text": "Reminder bhej do"}).json()
    client.post("/api/voice/confirm", json={"pending_action_id": remind["card"]["id"], "answer": "yes"})
    # Step 6: part payment of ₹1,000 through the link.
    from app.models import PayLink
    with Session(engine) as s:
        token = s.exec(select(PayLink).where(PayLink.customer_id == ramesh_id)).one().token
    assert client.post(f"/pay/{token}", data={"amount": 1000}).status_code == 200
    # Step 7: R KUMAR ₹500 by QR, Haan.
    asked = client.post("/api/payments/simulate", json={"payer_name": "R KUMAR", "amount": 500}).json()
    client.post(f"/api/review/{asked['review_task_id']}/answer", data={"value": f"customer:{ramesh_id}"})
    with Session(engine) as s:
        assert customer_status(s, ramesh_id).balance == 0
    # Step 8: the batch of 5, total ₹4,300.
    batch = client.post("/api/reminders/prepare", json={}).json()
    assert {c["name"]: c["amount"] for c in batch["customers"]} == {
        "Ramesh Sharma (2nd floor)": 650, "Sunita aunty": 1180, "Arif bhai": 1010, "Shabana ji": 1020,
        "Deepak bhaiya": 440}
    sent = client.post(f"/api/reminders/batch/{batch['batch_id']}/approve", json={}).json()
    assert sent["sent"] == 5 and sent["total"] == 4300
    # Step 9: Sunita aunty types "Monday ko dunga" in her chat (a minute later, as on stage).
    from app import clock
    clock.set_fake_now(clock.now_ist() + timedelta(minutes=1))
    with Session(engine) as s:
        sunita_id = cust(s, "Sunita aunty").id
    client.post(f"/api/customer/{sunita_id}/reply", data={"text": "Monday ko dunga"})
    note = "Sunita aunty: Monday (21 Dec) ko denge. Reminder tab tak band."
    assert note in client.get("/app/reminders").text and note in client.get("/app").text
    # Step 10: the supplier bill.
    bid = client.post("/api/scan/bill", files={"image": ("bill.jpg", photo((255, 255, 255)), "image/jpeg")}).json()["scan_id"]
    b = client.get(f"/api/scan/{bid}").json()["bill"]
    saved = client.post(f"/api/scan/{bid}/confirm",
                        json={k: b[k] for k in ("supplier_name", "bill_number", "bill_date", "amount", "due_date")}).json()
    assert (saved["supplier"], saved["amount"], saved["due_in_days"]) == ("Gupta Namkeen Bhandar", 4250, 15)
    # Step 11: the loan screen.
    loan = client.get("/api/loan/readiness").json()
    assert (loan["score"], loan["offer"]["amount"], loan["payables_due_30d"]) == (100, 50_000, 35_250)
    assert loan["cash_gap"] > 0 and "The lender decides" in client.get("/app/loan").text


# ---------- Labelled entries ("Amount - 10,000 / Paid - 3000 / Udhar - 7000") ----------

def _r(name, amount, kind, raw):
    return vision.KhataRow(name=name, amount=amount, kind=kind, raw=raw, confidence=0.95)


@pytest.mark.parametrize("rows, expected", [
    # One customer's entry returned as one row, with the AI's kind wrong.
    ([_r("Laeba F", 10000, "PAYMENT", "Laeba F Amount - ₹ 10,000 Paid - ₹ 3000 Udhar - ₹ 7000")],
     [("UDHAAR", 10000), ("PAYMENT", 3000)]),
    # The same entry returned as one row per line, with wrong amounts.
    ([_r("Laeba F", 10000, "UDHAAR", "Laeba F"), _r("Laeba F", 3000, "PAYMENT", "Amount - ₹ 10,000"),
      _r("Laeba F", 3000, "PAYMENT", "Paid - ₹ 3000"), _r("Laeba F", 7000, "UDHAAR", "Udhar - ₹ 7000")],
     [("UDHAAR", 10000), ("PAYMENT", 3000)]),
    # Two separate entries for one name stay two entries.
    ([_r("Golu", 90, "UDHAAR", "Golu 90"), _r("Golu", 50, "PAYMENT", "Golu jama 50")], [("UDHAAR", 90), ("PAYMENT", 50)]),
    # An unlabelled number too: keep the AI's reading.
    ([_r("Pappu", 150, "UDHAAR", "Pappu chai 150 (diya 100)")], [("UDHAAR", 150)]),
    ([_r("Arif", 150, "UDHAAR", "Arif paid 150")], [("PAYMENT", 150)]),
])
def test_labelled_entries(rows, expected):
    assert [(r.kind, r.amount) for r, _ in vision.split_labelled(rows)] == expected


def test_labelled_sums_that_disagree_are_flagged(session):
    rows = [_r("Laeba F", 10000, "UDHAAR", "Laeba F Amount - 10,000 Paid - 3000 Udhar - 6000")]
    assert all(disagree for _, disagree in vision.split_labelled(rows))
    scan = Scan(merchant_id=mid(session), kind=ScanKind.KHATA, status=ScanStatus.READY, image_path="x",
                image_sha256="y", extracted_json={"rows": [r.model_dump() for r in rows], "page_total": None})
    session.add(scan)
    session.commit()
    table = vision.khata_table(session, scan)
    assert table.review_count == 2 and vision.REASONS["sum"] in table.rows[0].reasons
