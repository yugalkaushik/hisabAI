"""The customer's pay page, opened from the link in a reminder (demo payment, no real money).

The amount starts at what is due on the link and can be lowered for a part payment. The
payment goes through the same matching as a QR payment, with the customer known from the link.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.clock import now_ist
from app.config import settings
from app.db import get_session
from app.models import Customer, Merchant, PayLink, PayLinkStatus, PaymentChannel
from app.services import soundbox
from app.services.khata import customer_status
from app.services.matching import receive_payment
from app.services.paylinks import amount_due
from app.templating import templates

router = APIRouter(tags=["pay"])

MAX_TOKEN_CHARS = 64


def _link_or_404(session: Session, token: str) -> PayLink:
    if not settings.simulated_payments_enabled:
        raise HTTPException(404, "Not found")
    link = None
    if 0 < len(token) <= MAX_TOKEN_CHARS:
        link = session.exec(select(PayLink).where(PayLink.token == token)).first()
    if link is None:
        raise HTTPException(404, "This payment link is not valid")
    return link


def _payer_vpa(customer: Customer) -> str:
    first = customer.name_latin.lower().split()[0] if customer.name_latin else "customer"
    return f"{first}.{customer.id}@demo"


def _context(session: Session, link: PayLink) -> dict:
    customer = session.get(Customer, link.customer_id)
    return {
        "link": link,
        "customer": customer,
        "merchant": session.get(Merchant, link.merchant_id),
        "due": amount_due(session, link),
    }


@router.get("/pay/{token}", response_class=HTMLResponse)
def pay_page(request: Request, token: str, session: Session = Depends(get_session)):
    link = _link_or_404(session, token)
    return templates.TemplateResponse(request, "pay/pay.html", _context(session, link))


@router.post("/pay/{token}", response_class=HTMLResponse)
def pay(
    request: Request,
    token: str,
    background: BackgroundTasks,
    amount: int = Form(...),
    session: Session = Depends(get_session),
):
    """Demo payment through a pay link. Auto-matched to the link's customer (rule R9)."""
    link = _link_or_404(session, token)
    due = amount_due(session, link)
    if link.status == PayLinkStatus.EXPIRED:
        raise HTTPException(410, "This link has expired")
    if due <= 0:
        raise HTTPException(409, "Nothing is due on this link")
    if not 1 <= amount <= due:
        raise HTTPException(422, f"Amount must be between 1 and {due}")

    customer = session.get(Customer, link.customer_id)
    result = receive_payment(
        session, link.merchant_id, customer.name_latin.upper(), amount,
        PaymentChannel.DEMO_LINK, _payer_vpa(customer), pay_link_id=link.id,
    )
    background.add_task(soundbox.announce, amount, result.matched)
    ctx = _context(session, link) | {
        "paid": amount,
        "payment": result.payment,
        "balance": customer_status(session, customer.id).balance,
        "paid_at": now_ist(),
    }
    return templates.TemplateResponse(request, "partials/pay_success.html", ctx)
