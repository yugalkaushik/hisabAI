"""GET /: the demo stage with Soundbox, merchant phone and customer phone side by side."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.db import get_session
from app.models import Customer
from app.routers.demo import demo_state
from app.services.views import get_merchant
from app.templating import templates

router = APIRouter()

NAMED_CUSTOMERS = 12  # the hand-written demo customers come first in the seed


@router.get("/", response_class=HTMLResponse)
def stage(request: Request, customer: int | None = None, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    customers = session.exec(
        select(Customer).where(Customer.merchant_id == merchant.id).order_by(Customer.id)
    ).all()
    named = customers[:NAMED_CUSTOMERS]
    # Anyone else who agreed to WhatsApp reminders (for example a new customer added in the demo).
    named += [c for c in customers[NAMED_CUSTOMERS:] if c.whatsapp_opt_in]
    selected = customer if customer and any(c.id == customer for c in customers) else (named[0].id if named else None)
    return templates.TemplateResponse(
        request,
        "stage.html",
        {"merchant": merchant, "customers": named, "selected": selected, "state": demo_state()},
    )
