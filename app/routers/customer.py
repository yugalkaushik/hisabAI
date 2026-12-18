"""The customer's side: a simulated WhatsApp chat with the shop, and its reply box.

A reply is saved and shown at once. Reading it (promise date, STOP, "already paid", a dispute)
runs in the background, then the merchant app gets the note (services/replies.py).
"""

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.config import settings
from app.db import get_session
from app.events import publish
from app.models import Actor, Customer, CustomerMessage, Direction
from app.services import audit, replies
from app.services.views import get_merchant
from app.templating import templates

router = APIRouter()

MAX_REPLY_CHARS = 500


def _thread(session: Session, customer_id: int) -> list[CustomerMessage]:
    return list(
        session.exec(
            select(CustomerMessage)
            .where(CustomerMessage.customer_id == customer_id)
            .order_by(CustomerMessage.created_at, CustomerMessage.id)
        )
    )


def _customer_or_404(session: Session, customer_id: int) -> Customer:
    customer = session.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(404, "Customer not found")
    return customer


@router.get("/customer/{customer_id}/chat", response_class=HTMLResponse)
def chat(request: Request, customer_id: int, session: Session = Depends(get_session)):
    customer = _customer_or_404(session, customer_id)
    ctx = {"customer": customer, "merchant": get_merchant(session), "messages": _thread(session, customer_id),
           "whatsapp_mode": settings.whatsapp_mode}
    if request.headers.get("HX-Request") == "true":
        return templates.TemplateResponse(request, "partials/chat_thread.html", ctx)
    return templates.TemplateResponse(request, "customer/chat.html", ctx)


@router.post("/api/customer/{customer_id}/reply", response_class=HTMLResponse)
def reply(
    request: Request,
    customer_id: int,
    background: BackgroundTasks,
    text: str = Form(..., max_length=MAX_REPLY_CHARS),
    session: Session = Depends(get_session),
):
    customer = _customer_or_404(session, customer_id)
    text = text.strip()
    if not text:
        raise HTTPException(400, "Empty message")
    message = CustomerMessage(
        merchant_id=customer.merchant_id, customer_id=customer.id, direction=Direction.IN, text=text
    )
    session.add(message)
    audit.log(session, customer.merchant_id, Actor.CUSTOMER, "customer_reply", customer_id=customer.id, text=text)
    session.commit()
    publish("customer.message", customer_id=customer.id)
    background.add_task(replies.process_reply, session.get_bind(), message.id)
    ctx = {"customer": customer, "merchant": get_merchant(session), "messages": _thread(session, customer_id)}
    return templates.TemplateResponse(request, "partials/chat_thread.html", ctx)
