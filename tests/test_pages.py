"""Merchant screens show the seeded numbers from the database."""

import json
import re

from sqlmodel import Session, select

from app.models import AuditEvent, Customer


def customer_id(engine, display_name: str) -> int:
    with Session(engine) as s:
        return s.exec(select(Customer.id).where(Customer.display_name == display_name)).one()


def row_count(html: str) -> int:
    return len(re.findall(r'id="customer-\d+"', html))


def test_home_cards(client):
    html = client.get("/app").text
    assert "₹23,400" in html and "from <span class=\"num font-bold text-white\">41</span> customers" in html
    assert "₹31,000" in html          # supplier dues in 30 days
    assert "₹12,400</span>&nbsp;in 3 days" in html
    assert "Loan-ready" in html
    assert "AI is sure about everything" in html  # no open questions at start
    activity = html.split("Recent activity", 1)[1]
    assert activity.count('class="flex items-center gap-3 px-4 py-3"') == 8  # 8 newest events


def test_khata_list_and_filters(client):
    html = client.get("/app/khata").text
    assert row_count(html) == 42
    first = re.search(r'id="customer-(\d+)"', html).group(1)
    assert first == "7"  # Gupta ji medical, highest balance (3,100), comes first

    assert row_count(client.get("/app/khata", params={"q": "ramesh"}).text) == 2
    assert row_count(client.get("/app/khata", params={"q": "रमेश"}).text) == 2
    assert row_count(client.get("/app/khata", params={"q": "pappu"}).text) == 1

    overdue = client.get("/app/khata", params={"filter": "overdue"}).text
    assert "Pappu chai wala" in overdue and "Ramesh doodh wala" not in overdue

    no_wa = client.get("/app/khata", params={"filter": "nowhatsapp"}).text
    assert "Kavita madam" in no_wa and "Ramesh doodh wala" not in no_wa
    assert row_count(no_wa) == 32  # 30 background + Pappu + Kavita

    assert "No customers found" in client.get("/app/khata", params={"filter": "review"}).text


def test_khata_htmx_returns_partial(client):
    r = client.get("/app/khata", params={"q": "sunita"},
                   headers={"HX-Request": "true", "HX-Target": "customer-list"})
    assert "<html" not in r.text and row_count(r.text) == 1


def test_customer_detail(client, engine):
    cid = customer_id(engine, "Ramesh doodh wala")
    html = client.get(f"/app/khata/{cid}").text
    assert "₹1,200" in html and "15 din se" in html
    assert html.count("Udhaar") >= 2
    assert "Reminder bhejein" in html

    raju = client.get(f"/app/khata/{customer_id(engine, 'Raju driver')}").text
    assert "4 din mein de dunga" in raju and "Promise:" in raju

    vikas = client.get(f"/app/khata/{customer_id(engine, 'Vikas tuition')}").text
    assert "Koi udhaar baaki nahi hai" in vikas


def test_whatsapp_toggle_logs_and_toasts(client, engine):
    cid = customer_id(engine, "Pappu chai wala")
    r = client.post(f"/app/khata/{cid}/whatsapp")
    assert r.status_code == 200
    assert json.loads(r.headers["HX-Trigger"]) == {"toast": "WhatsApp reminders on"}
    assert 'aria-checked="true"' in r.text
    with Session(engine) as s:
        assert s.get(Customer, cid).whatsapp_opt_in is True
        events = s.exec(select(AuditEvent).where(AuditEvent.action == "whatsapp_opt_in_changed")).all()
        assert len(events) == 1 and events[0].details == {"customer_id": cid, "opt_in": True}


def test_missing_pages(client):
    assert client.get("/app/khata/9999").status_code == 404
    assert client.get("/app/nope").status_code == 404
    assert client.get("/app/loan").status_code == 200
