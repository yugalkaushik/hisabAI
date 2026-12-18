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

@router.get("/", response_class=HTMLResponse)
def stage(request: Request, customer: int | None = None, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    customers = session.exec(
        select(Customer).where(Customer.merchant_id == merchant.id).order_by(Customer.id)
    ).all()
    # Customers who agreed to WhatsApp first: they are the ones who get reminders.
    listed = sorted(customers, key=lambda c: (not c.whatsapp_opt_in, c.id))
    ids = {c.id for c in listed}
    selected = customer if customer in ids else (listed[0].id if listed else None)
    return templates.TemplateResponse(
        request,
        "stage.html",
        {"merchant": merchant, "customers": [{"id": c.id, "name": c.display_name} for c in listed],
         "selected": selected, "state": demo_state()},
    )
