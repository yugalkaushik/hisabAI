"""HTML pages for the merchant app."""

import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlmodel import Session, select

from app.clock import now_ist
from app.db import get_session
from app.events import publish
from app.models import Actor, Customer, ReviewStatus, ReviewTask
from app.services import audit
from app.services.views import (
    FILTERS, customer_detail, customer_rows, get_merchant, home_data, loan_page, reminders_page,
)
from app.templating import templates

router = APIRouter()

COMING_SOON = {
    "settings": ("Settings", "settings", "Language, quiet hours and the AI log come in milestone 11."),
}


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


@router.get("/app", response_class=HTMLResponse)
def home(request: Request, session: Session = Depends(get_session)):
    data = home_data(session)
    return templates.TemplateResponse(request, "app/home.html", {"d": data, "active": "home"})


@router.get("/app/khata", response_class=HTMLResponse)
def khata(request: Request, q: str = "", filter: str = "all", session: Session = Depends(get_session)):
    flt = filter if filter in FILTERS else "all"
    merchant = get_merchant(session)
    rows = customer_rows(session, merchant.id, q, flt)
    ctx = {"rows": rows, "q": q, "flt": flt, "filters": FILTERS, "active": "khata", "merchant": merchant}
    if _is_htmx(request) and request.headers.get("HX-Target") == "customer-list":
        return templates.TemplateResponse(request, "partials/customer_rows.html", ctx)
    return templates.TemplateResponse(request, "app/khata.html", ctx)


@router.get("/app/khata/{customer_id}", response_class=HTMLResponse)
def customer_page(request: Request, customer_id: int, session: Session = Depends(get_session)):
    detail = customer_detail(session, customer_id)
    if detail is None:
        raise HTTPException(404, "Customer not found")
    return templates.TemplateResponse(
        request, "app/customer.html", {"c": detail, "active": "khata", "today": now_ist().date()}
    )


@router.post("/app/khata/{customer_id}/whatsapp", response_class=HTMLResponse)
def toggle_whatsapp(request: Request, customer_id: int, session: Session = Depends(get_session)):
    """Shopkeeper taps the opt-in toggle after asking the customer at the counter."""
    customer = session.get(Customer, customer_id)
    if customer is None:
        raise HTTPException(404, "Customer not found")
    customer.whatsapp_opt_in = not customer.whatsapp_opt_in
    customer.opt_in_at = now_ist() if customer.whatsapp_opt_in else None
    if customer.whatsapp_opt_in:
        customer.stopped = False
    audit.log(
        session, customer.merchant_id, Actor.SHOPKEEPER, "whatsapp_opt_in_changed",
        customer_id=customer.id, opt_in=customer.whatsapp_opt_in,
    )
    session.add(customer)
    session.commit()
    publish("khata.updated", customer_id=customer.id)
    detail = customer_detail(session, customer_id)
    message = "WhatsApp reminders on" if customer.whatsapp_opt_in else "WhatsApp reminders off"
    response = templates.TemplateResponse(request, "partials/whatsapp_card.html", {"c": detail})
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response


@router.get("/app/review", response_class=HTMLResponse)
def review(request: Request, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    tasks = session.exec(
        select(ReviewTask)
        .where(ReviewTask.merchant_id == merchant.id, ReviewTask.status == ReviewStatus.OPEN)
        .order_by(ReviewTask.created_at.desc())
    ).all()
    return templates.TemplateResponse(request, "app/review.html", {"tasks": tasks, "active": "review"})


@router.get("/app/reminders", response_class=HTMLResponse)
def reminders(request: Request, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    page = reminders_page(session, merchant.id)
    return templates.TemplateResponse(request, "app/reminders.html", {"r": page, "merchant": merchant, "active": "reminders"})


@router.get("/app/loan", response_class=HTMLResponse)
def loan(request: Request, session: Session = Depends(get_session)):
    page = loan_page(session, get_merchant(session).id)
    return templates.TemplateResponse(request, "app/loan.html", {"p": page, "active": "loan"})


@router.get("/app/{section}", response_class=HTMLResponse)
def coming_soon(request: Request, section: str):
    if section not in COMING_SOON:
        raise HTTPException(404, "Page not found")
    title, icon, note = COMING_SOON[section]
    return templates.TemplateResponse(
        request, "app/coming_soon.html",
        {"title": title, "icon": icon, "note": note, "active": section},
    )
