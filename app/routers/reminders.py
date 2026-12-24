"""Reminder actions: prepare tonight's batch, approve or skip it, and send one reminder.

Each route answers HTMX with a partial (plus a toast) and anything else with JSON.
Inputs come as a form (HTMX) or a JSON body (demo controls, scripts).
"""

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlmodel import Session

from app import copy
from app.db import get_session
from app.models import ReminderBatch
from app.services.reminders import (
    BatchClosed,
    approve_batch,
    batch_view,
    prepare_batch,
    request_reminder,
    skip_batch,
)
from app.services.views import batch_panel, customer_detail, get_merchant
from app.templating import templates

router = APIRouter(prefix="/api/reminders", tags=["reminders"])

MAX_EXCLUDED = 50


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


async def _payload(request: Request) -> dict[str, Any]:
    """JSON body, or form fields (repeated fields become lists)."""
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Body is not valid JSON")
        if not isinstance(body, dict):
            raise HTTPException(400, "Body must be a JSON object")
        return body
    form = await request.form()
    return {key: (values if len(values := form.getlist(key)) > 1 else values[0]) for key in form.keys()}


def _flag(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _int(value: Any, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise HTTPException(422, f"{field} must be a number")


def _int_list(value: Any, field: str) -> list[int]:
    if value in (None, ""):
        return []
    items = value if isinstance(value, list) else [value]
    if len(items) > MAX_EXCLUDED:
        raise HTTPException(422, f"Too many values in {field}")
    return [_int(v, field) for v in items]


def _with_toast(response: Response, message: str) -> Response:
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response


def _panel_response(request: Request, session: Session, merchant_id: int) -> Response:
    panel = batch_panel(session, merchant_id)
    return templates.TemplateResponse(request, "partials/batch_panel.html", {"p": panel})


def _batch_or_404(session: Session, batch_id: int, merchant_id: int) -> ReminderBatch:
    batch = session.get(ReminderBatch, batch_id)
    if batch is None or batch.merchant_id != merchant_id:
        raise HTTPException(404, "Batch not found")
    return batch


@router.post("/prepare")
def prepare(request: Request, session: Session = Depends(get_session)):
    """"Prepare tonight's reminders": build the batch, never send it (R12)."""
    merchant = get_merchant(session)
    batch = prepare_batch(session, merchant.id)
    if _is_htmx(request):
        response = _panel_response(request, session, merchant.id)
        if batch is None:
            _with_toast(response, "Aaj kisi ko reminder bhejne ki zaroorat nahi hai.")
        return response
    if batch is None:
        return {"batch_id": None, "count": 0, "total": 0, "customers": [], "message": "No one is due tonight."}
    view = batch_view(session, batch)
    return {
        "batch_id": batch.id,
        "count": view.count,
        "total": view.total,
        "question": view.question,
        "customers": [{"id": i.customer.id, "name": i.customer.display_name, "amount": i.amount, "days": i.days}
                      for i in view.items],
    }


@router.post("/batch/{batch_id}/approve")
async def approve(request: Request, batch_id: int, session: Session = Depends(get_session)):
    """Approve all reminders or review the list and exclude selected customers."""
    data = await _payload(request)
    exclude = _int_list(data.get("exclude_customer_ids"), "exclude_customer_ids")
    merchant = get_merchant(session)
    batch = _batch_or_404(session, batch_id, merchant.id)
    try:
        result = approve_batch(session, batch, exclude)
    except BatchClosed:
        raise HTTPException(409, "This batch was already approved or skipped")
    if _is_htmx(request):
        return _with_toast(_panel_response(request, session, merchant.id), result.message)
    return {"batch_id": batch.id, "status": batch.status.value, "sent": len(result.sent),
            "scheduled": len(result.scheduled), "skipped": len(result.skipped), "total": result.total,
            "message": result.message}


@router.post("/batch/{batch_id}/skip")
def skip(request: Request, batch_id: int, session: Session = Depends(get_session)):
    """"Aaj nahi"."""
    merchant = get_merchant(session)
    batch = _batch_or_404(session, batch_id, merchant.id)
    try:
        skip_batch(session, batch)
    except BatchClosed:
        raise HTTPException(409, "This batch was already approved or skipped")
    message = copy.display("batch_skipped")
    if _is_htmx(request):
        return _with_toast(_panel_response(request, session, merchant.id), message)
    return {"batch_id": batch.id, "status": batch.status.value, "message": message}


@router.post("/send")
async def send_one(request: Request, session: Session = Depends(get_session)):
    """One reminder from the customer screen (or voice). Warns before breaking the 7-day rule (R13)."""
    data = await _payload(request)
    customer_id = _int(data.get("customer_id"), "customer_id")
    force, schedule = _flag(data.get("force", False)), _flag(data.get("schedule", False))
    merchant = get_merchant(session)
    try:
        outcome = request_reminder(session, merchant.id, customer_id, force=force, schedule=schedule)
    except LookupError:
        raise HTTPException(404, "Customer not found")

    if _is_htmx(request):
        ctx = {"c": customer_detail(session, customer_id), "o": outcome, "force": force}
        response = templates.TemplateResponse(request, "partials/remind_box.html", ctx)
        return _with_toast(response, outcome.message) if outcome.done else response
    return {"status": outcome.status, "message": outcome.message,
            "reminder_id": outcome.reminder.id if outcome.reminder else None}


@router.post("/frequency")
async def update_frequency(request: Request, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    body = await _payload(request)
    days = int(body.get("days", 7))
    if days < 1:
        days = 1
    if days > 30:
        days = 30
    merchant.reminder_frequency_days = days
    session.add(merchant)
    session.commit()
    if _is_htmx(request):
        response = Response(status_code=204)
        response.headers["HX-Trigger"] = json.dumps({"toast": f"Reminder frequency set to every {days} days"})
        return response
    return {"frequency_days": days}
