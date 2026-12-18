"""Adding a customer: from the voice card ("naam nahi mila, naya bana dun?") or the Khata screen."""

import json

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import ValidationError
from sqlmodel import Session

from app.db import get_session
from app.money import format_inr
from app.services import voice
from app.services.customers import DuplicateCustomer, NewCustomer, create_customer
from app.services.khata import customer_status
from app.services.views import get_merchant
from app.templating import templates

router = APIRouter()


def _first_error(exc: ValidationError) -> str:
    err = exc.errors()[0]
    field = err["loc"][0] if err["loc"] else ""
    msg = str(err.get("msg", "")).removeprefix("Value error, ")
    if field == "name":
        return "Naam likhiye"
    if field == "amount":
        return "Amount ₹1 se ₹1,00,000 tak"
    return msg or "Kuch galat hai"


@router.get("/app/khata/new", response_class=HTMLResponse)
def new_customer_page(request: Request, name: str = "", amount: str = ""):
    return templates.TemplateResponse(
        request, "app/customer_new.html", {"name": name[:40], "amount": amount[:7], "active": "khata"},
    )


@router.post("/api/customers")
async def add_customer(request: Request, session: Session = Depends(get_session)) -> Response:
    """JSON from the voice card, or a form from the Khata screen (HTMX)."""
    htmx = request.headers.get("HX-Request") == "true"
    if request.headers.get("content-type", "").startswith("application/json"):
        raw = await request.json()
        from_voice = bool(raw.pop("from_voice", False))
    else:
        form = await request.form()
        raw = {k: v for k, v in form.items() if k != "with_entry" or v}
        raw["whatsapp_opt_in"] = form.get("whatsapp_opt_in") == "on"
        from_voice = False
    merchant = get_merchant(session)
    try:
        data = NewCustomer.model_validate(raw)
        customer, entry = create_customer(session, merchant.id, data)
    except ValidationError as exc:
        return _error(htmx, 422, _first_error(exc))
    except DuplicateCustomer as dup:
        return _error(htmx, 409, f"{dup.customer.display_name} pehle se khate mein hai.",
                      existing_id=dup.customer.id)

    if from_voice:
        voice.remember_customer(merchant.id, customer)
    message = f"{customer.display_name} khate mein jud gaye."
    if entry is not None:
        word = "udhaar" if entry.kind.value == "UDHAAR" else "jama"
        message = f"{customer.display_name} jud gaye. {format_inr(entry.amount)} {word} likh diya."
    if htmx:
        return Response(status_code=204, headers={
            "HX-Redirect": f"/app/khata/{customer.id}",
            "HX-Trigger": json.dumps({"toast": message}),
        })
    return JSONResponse({
        "customer_id": customer.id, "name": customer.display_name, "phone": customer.phone,
        "whatsapp_opt_in": customer.whatsapp_opt_in, "balance": customer_status(session, customer.id).balance,
        "entry": {"kind": entry.kind.value, "amount": entry.amount} if entry else None, "message": message,
    }, status_code=201)


def _error(htmx: bool, status: int, message: str, existing_id: int | None = None) -> Response:
    if htmx:
        headers = {"HX-Trigger": json.dumps({"toast": message})}
        if existing_id:
            headers["HX-Redirect"] = f"/app/khata/{existing_id}"
        return Response(status_code=204, headers=headers)
    body = {"error": "duplicate" if status == 409 else "invalid", "message": message}
    if existing_id:
        body["customer_id"] = existing_id
    return JSONResponse(body, status_code=status)

