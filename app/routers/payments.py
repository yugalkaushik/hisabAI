"""Simulated QR payments (demo controls) and the shopkeeper's answers to AI questions."""

import json

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.config import settings
from app.db import get_session
from app.models import PaymentChannel, ReviewKind, ReviewTask
from app.services import replies, soundbox
from app.events import publish
from app.services.matching import SALE, AlreadyAnswered, answer_payment_task, receive_payment
from app.services.views import get_merchant
from app.templating import templates

router = APIRouter(tags=["payments"])

MAX_AMOUNT = 1_00_000


class SimulatedPayment(BaseModel):
    payer_name: str = Field(min_length=1, max_length=60)
    payer_vpa: str = Field(default="", max_length=80)
    amount: int = Field(ge=1, le=MAX_AMOUNT)


@router.post("/api/payments/simulate")
def simulate_qr_payment(body: SimulatedPayment, background: BackgroundTasks,
                        session: Session = Depends(get_session)) -> dict:
    """A payment to the shop's QR, as Paytm would report it."""
    if not settings.SAMPLE_DATA:
        raise HTTPException(404, "Not found")
    merchant = get_merchant(session)
    payer = body.payer_name.strip().upper()
    if not payer:
        raise HTTPException(422, "Payer name is empty")
    result = receive_payment(session, merchant.id, payer, body.amount, PaymentChannel.QR, body.payer_vpa)
    background.add_task(soundbox.announce, body.amount, result.matched)
    return {
        "payment_id": result.payment.id,
        "status": result.payment.status.value,
        "customer": result.customer.display_name if result.customer else None,
        "review_task_id": result.review_task.id if result.review_task else None,
        "question": result.review_task.question_text if result.review_task else None,
    }


@router.post("/api/review/{task_id}/answer", response_class=HTMLResponse)
def answer_review(request: Request, task_id: int, value: str = Form(..., max_length=40),
                  session: Session = Depends(get_session)):
    """One-tap answer from a review card ("ask, don't guess")."""
    task = session.get(ReviewTask, task_id)
    if task is None:
        raise HTTPException(404, "Question not found")
    if task.kind == ReviewKind.REPLY_DISPUTE:
        return _answer_reply(request, session, task, value)
    if task.kind != ReviewKind.PAYMENT_MATCH:
        raise HTTPException(400, "This question type is answered elsewhere")
    amount = task.payload.get("amount")
    try:
        customer = answer_payment_task(session, task, value)
    except AlreadyAnswered:
        raise HTTPException(409, "Already answered")
    except ValueError:
        raise HTTPException(422, "Not one of the options")

    if value == SALE:
        message = "Theek hai, normal sale maan liya."
    else:
        message = f"Theek hai, {customer.display_name} ke khate mein jama kar diya."
    response = templates.TemplateResponse(
        request, "partials/review_done.html", {"message": message, "task": task, "amount": amount}
    )
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response


def _answer_reply(request: Request, session: Session, task: ReviewTask, value: str):
    """ "Ramesh keh rahe hain unhone de diya. Check karein?" answered with one tap."""
    try:
        message = replies.answer_reply_task(session, task, value)
    except replies.AlreadyAnswered:
        raise HTTPException(409, "Already answered")
    except ValueError:
        raise HTTPException(422, "Not one of the options")
    session.commit()
    publish("khata.updated", customer_id=task.payload.get("customer_id"))
    response = templates.TemplateResponse(request, "partials/review_done.html", {"message": message, "task": task})
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response
