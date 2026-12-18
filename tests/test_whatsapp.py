import pytest

from app.config import settings
from app.services.whatsapp import WhatsAppDeliveryError, send_reminder


class SuccessfulResponse:
    is_error = False
    status_code = 200

    @staticmethod
    def json():
        return {"messages": [{"id": "wamid.test-message"}]}


def configure_whatsapp(monkeypatch):
    monkeypatch.setattr(settings, "WHATSAPP_TOKEN", "test-token")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123456")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_NAME", "payment_reminder")
    monkeypatch.setattr(settings, "WHATSAPP_TEMPLATE_LANG", "hi")
    monkeypatch.setattr(settings, "WHATSAPP_API_VERSION", "v23.0")
    monkeypatch.setattr(settings, "BASE_URL", "https://shop.example")
    monkeypatch.setattr(settings, "DEMO_MODE", False)
    monkeypatch.setattr(settings, "SIMULATED_PAYMENTS", True)
    monkeypatch.setattr(settings, "DEMO_CUSTOMER_PHONE", "+919876543210")


def test_sends_approved_template_and_returns_message_id(monkeypatch):
    configure_whatsapp(monkeypatch)
    captured = {}

    def fake_post(url, *, headers, json, timeout):
        captured.update(url=url, headers=headers, payload=json, timeout=timeout)
        return SuccessfulResponse()

    monkeypatch.setattr("app.services.whatsapp.httpx.post", fake_post)
    message_id = send_reminder(
        phone="+919876543210",
        greeting="Ramesh ji",
        shop_name="Sharma Kirana",
        amount="1,200",
        payment_url="https://shop.example/pay/token",
    )

    assert message_id == "wamid.test-message"
    assert captured["url"] == "https://graph.facebook.com/v23.0/123456/messages"
    assert captured["headers"]["Authorization"] == "Bearer test-token"
    assert captured["payload"]["to"] == "919876543210"
    assert [p["text"] for p in captured["payload"]["template"]["components"][0]["parameters"]] == [
        "Ramesh ji", "Sharma Kirana", "1,200", "https://shop.example/pay/token",
    ]


def test_rejects_nonpublic_base_url_before_request(monkeypatch):
    configure_whatsapp(monkeypatch)
    monkeypatch.setattr(settings, "BASE_URL", "http://localhost:3001")
    monkeypatch.setattr("app.services.whatsapp.httpx.post", lambda *args, **kwargs: pytest.fail("unexpected request"))

    with pytest.raises(WhatsAppDeliveryError, match="public HTTPS BASE_URL"):
        send_reminder(
            phone="+919876543210", greeting="Ramesh ji", shop_name="Sharma Kirana",
            amount="1,200", payment_url="http://localhost:3001/pay/token",
        )


def test_rejects_a_non_demo_recipient_before_request(monkeypatch):
    configure_whatsapp(monkeypatch)
    monkeypatch.setattr("app.services.whatsapp.httpx.post", lambda *args, **kwargs: pytest.fail("unexpected request"))

    with pytest.raises(WhatsAppDeliveryError, match="restricted to DEMO_CUSTOMER_PHONE"):
        send_reminder(
            phone="+919999999999", greeting="Ramesh ji", shop_name="Sharma Kirana",
            amount="1,200", payment_url="https://shop.example/pay/token",
        )


def test_rejects_api_error_without_claiming_delivery(monkeypatch):
    configure_whatsapp(monkeypatch)

    class RejectedResponse:
        is_error = True
        status_code = 400

    monkeypatch.setattr("app.services.whatsapp.httpx.post", lambda *args, **kwargs: RejectedResponse())
    with pytest.raises(WhatsAppDeliveryError, match="HTTP 400"):
        send_reminder(
            phone="+919876543210", greeting="Ramesh ji", shop_name="Sharma Kirana",
            amount="1,200", payment_url="https://shop.example/pay/token",
        )
