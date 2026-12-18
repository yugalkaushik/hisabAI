"""Demo stage, customer chat, demo controls and the event bus."""

import asyncio
import re
import time
from datetime import timedelta

from sqlmodel import Session, select

from app.events import EventBus
from app.models import AuditEvent, Customer, CustomerMessage, Direction


def cid(engine, display_name: str) -> int:
    with Session(engine) as s:
        return s.exec(select(Customer.id).where(Customer.display_name == display_name)).one()


def test_stage_has_three_panels(client, engine):
    html = client.get("/").text
    assert 'data-events="off"' in html                       # the stage owns the one SSE stream
    assert 'id="merchant-frame" src="/app"' in html
    ramesh = cid(engine, "Ramesh doodh wala")
    assert f'src="/customer/{ramesh}/chat"' in html           # Ramesh doodh wala is the default
    assert 'allow="microphone; camera; autoplay"' in html
    assert 'aria-label="Customer phone preview"' in html and "WhatsApp conversation preview" in html
    assert "Separate customer-side phone preview" in html
    assert html.count('&#34;name&#34;') + html.count('"name":') == 42  # every customer is in the picker
    header = html.split("<!-- Tabs when", 1)[0]
    assert "Live AI" not in header and "Prototype for Paytm Build for India AI Hackathon" not in header
    assert "Start demo" in html and "Soundbox at the counter" in html


def test_stage_selects_customer_from_query(client, engine):
    raju = cid(engine, "Raju driver")
    assert f'src="/customer/{raju}/chat"' in client.get("/", params={"customer": raju}).text


def test_new_opted_in_customer_appears_in_phone_preview(client):
    created = client.post("/api/customers", data={
        "name": "New Preview Customer", "phone": "9876543210", "whatsapp_opt_in": "on",
    })
    assert created.status_code == 201
    customer_id = created.json()["customer_id"]

    stage = client.get("/", params={"customer": customer_id}).text

    assert f'src="/customer/{customer_id}/chat"' in stage
    assert "New Preview Customer" in stage


def test_chat_shows_reminder_with_link_and_reply(client, engine):
    html = client.get(f"/customer/{cid(engine, 'Raju driver')}/chat").text
    assert "नमस्ते Raju ji" in html                            # greeting name, never the nickname
    assert re.search(r'<a href="http://localhost:\d+/pay/[\w-]+"', html)
    assert "4 din mein de dunga" in html
    assert "Simulated WhatsApp for the demo" in html


def test_chat_empty_state(client, engine):
    assert "No messages yet" in client.get(f"/customer/{cid(engine, 'Ramesh doodh wala')}/chat").text


def test_customer_reply_is_stored(client, engine):
    sunita = cid(engine, "Sunita aunty")
    r = client.post(f"/api/customer/{sunita}/reply", data={"text": "  Monday ko dunga "})
    assert r.status_code == 200 and "Monday ko dunga" in r.text and "<html" not in r.text
    with Session(engine) as s:
        msg = s.exec(select(CustomerMessage).where(CustomerMessage.customer_id == sunita)).one()
        assert msg.direction == Direction.IN and msg.text == "Monday ko dunga"
        assert msg.intent is not None and msg.handled  # read in the background (milestone 8)
        assert s.exec(select(AuditEvent).where(AuditEvent.action == "customer_reply")).one()
    assert client.post(f"/api/customer/{sunita}/reply", data={"text": "   "}).status_code == 400
    assert client.post("/api/customer/9999/reply", data={"text": "hi"}).status_code == 404


def test_demo_controls(client):
    state = client.get("/api/demo/state").json()
    assert state["ai_mode"] in ("live", "fixtures") and state["whatsapp"] == "simulated"

    on = client.post("/api/demo/fake-time", json={"on": True}).json()
    assert on["fake_time"] is True and "6:30 PM" in on["now_label"] and on["quiet_hours"] is False
    from app import clock
    first = clock.now_ist()
    time.sleep(0.02)
    assert first < clock.now_ist() < first + timedelta(seconds=5)  # stage fake time runs on, so events keep their order
    off = client.post("/api/demo/fake-time", json={"on": False}).json()
    assert off["fake_time"] is False

    sb = client.post("/api/demo/soundbox-test").json()
    assert sb["display"] == "₹100 mila" and sb["speak"] == "₹100 मिला।"


def test_bus_delivers_from_worker_thread():
    async def main():
        bus = EventBus()
        bus.bind(asyncio.get_running_loop())
        received = []

        async def listen():
            async for event in bus.subscribe():
                received.append(event)
                if len(received) == 2:
                    return

        task = asyncio.create_task(listen())
        await asyncio.sleep(0)  # let the listener subscribe
        await asyncio.to_thread(bus.publish, "khata.updated", {"customer_id": 1})  # from a sync route
        bus.publish("soundbox.say", {"amount": 300})                                # from the loop
        await asyncio.wait_for(task, 1)
        return received

    events = asyncio.run(main())
    assert events == [
        {"type": "khata.updated", "data": {"customer_id": 1}},
        {"type": "soundbox.say", "data": {"amount": 300}},
    ]


def test_publish_without_loop_is_a_no_op():
    EventBus().publish("khata.updated", {"customer_id": 1})  # must not raise
