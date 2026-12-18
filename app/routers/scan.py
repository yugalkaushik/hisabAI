"""Khata page and supplier bill scans, and the Bills screen (system design 7.1, 7.2 and 10).

Upload answers at once with a scan id; the photo is read in the background and the scan page
polls until the editable table (or bill card) is ready. Confirm answers HTMX with a partial and
anything else with JSON.
"""

import json
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from pydantic import ValidationError
from sqlmodel import Session, select

from app.clock import now_ist
from app.db import get_session
from app.events import publish
from app.models import Actor, Customer, Payable, PayableStatus, Scan, ScanKind, ScanStatus
from app.money import format_inr
from app.services import audit, vision
from app.services.khata import all_statuses, outstanding
from app.services.views import bills_page, get_merchant
from app.templating import templates

router = APIRouter(tags=["scan"])

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
KINDS = {"khata": ScanKind.KHATA, "bill": ScanKind.BILL}


def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


def _with_toast(response: Response, message: str) -> Response:
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response


def _scan_or_404(session: Session, scan_id: int) -> Scan:
    scan = session.get(Scan, scan_id)
    if scan is None or scan.merchant_id != get_merchant(session).id:
        raise HTTPException(404, "Scan not found")
    return scan


def _body_context(session: Session, scan: Scan) -> dict[str, Any]:
    ctx: dict[str, Any] = {"scan": scan, "kind": "khata" if scan.kind == ScanKind.KHATA else "bill"}
    if scan.status == ScanStatus.READY:
        if scan.kind == ScanKind.KHATA:
            ctx["table"] = vision.khata_table(session, scan)
            customers = session.exec(select(Customer).where(Customer.merchant_id == scan.merchant_id))
            ctx["customers"] = sorted(customers, key=lambda c: c.display_name.lower())
        else:
            ctx["bill"] = vision.bill_view(session, scan)
    elif scan.status == ScanStatus.CONFIRMED:
        ctx |= _saved_context(session, scan)
    ctx["today"] = now_ist().date()
    return ctx


def _saved_context(session: Session, scan: Scan) -> dict[str, Any]:
    if scan.kind == ScanKind.KHATA:
        total, count = outstanding(all_statuses(session, scan.merchant_id))
        return {"saved": vision.khata_saved(session, scan), "outstanding": total, "owing": count}
    found = vision.bill_saved(session, scan)
    if found is None:
        return {}
    payable, supplier = found
    page = bills_page(session, scan.merchant_id)
    return {"payable": payable, "supplier": supplier, "days": (payable.due_date - now_ist().date()).days,
            "due_30d": page.due_30d}


def _status_json(session: Session, scan: Scan) -> dict[str, Any]:
    out: dict[str, Any] = {
        "scan_id": scan.id, "kind": scan.kind.value, "status": scan.status.value,
        "used_fixture": scan.used_fixture, "url": f"/app/scan/{scan.id}",
    }
    if scan.status in (ScanStatus.READY, ScanStatus.CONFIRMED) and scan.extracted_json:
        if scan.kind == ScanKind.KHATA:
            table = vision.khata_table(session, scan)
            out["page_total"] = table.page_total
            out["total_mismatch"] = table.total_mismatch
            out["rows"] = [
                {
                    "index": r.index, "name": r.name, "name_latin": r.name_latin, "raw": r.raw, "kind": r.kind,
                    "amount": r.amount, "date": r.entry_date.isoformat(), "confidence": r.confidence,
                    "customer_id": r.customer_id, "new_customer": r.new, "review": r.review, "reasons": r.reasons,
                    "options": [{"customer_id": o.customer_id, "label": o.label} for o in r.options],
                }
                for r in table.rows
            ]
        else:
            b = vision.bill_view(session, scan)
            out["bill"] = {
                "supplier_name": b.supplier_name, "supplier_id": b.supplier_id, "bill_number": b.bill_number,
                "bill_date": b.bill_date.isoformat(), "amount": b.amount, "due_date": b.due_date.isoformat(),
                "due_date_assumed": b.due_assumed, "duplicate": b.duplicate, "reasons": b.reasons,
            }
    if scan.status == ScanStatus.FAILED:
        out["error"] = "discarded" if scan.error == "discarded" else "failed"
    return out


# ---------- Pages ----------


@router.get("/app/scan", response_class=HTMLResponse)
def scan_page(request: Request, kind: str = ""):
    return templates.TemplateResponse(
        request, "app/scan.html", {"active": "scan", "start": kind if kind in KINDS else ""}
    )


@router.get("/app/scan/{scan_id}", response_class=HTMLResponse)
def scan_result_page(request: Request, scan_id: int, session: Session = Depends(get_session)):
    scan = _scan_or_404(session, scan_id)
    ctx = _body_context(session, scan) | {"active": "scan"}
    return templates.TemplateResponse(request, "app/scan_result.html", ctx)


@router.get("/app/scan/{scan_id}/body", response_class=HTMLResponse)
def scan_body(request: Request, scan_id: int, session: Session = Depends(get_session)):
    """Polled while the photo is being read; swaps in the table once it is ready."""
    scan = _scan_or_404(session, scan_id)
    return templates.TemplateResponse(request, "partials/scan_body.html", _body_context(session, scan))


@router.get("/app/bills", response_class=HTMLResponse)
def bills(request: Request, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    page = bills_page(session, merchant.id)
    return templates.TemplateResponse(request, "app/bills.html", {"b": page, "active": "bills"})


# ---------- API ----------


async def _upload(kind: str, image: UploadFile, background: BackgroundTasks, session: Session) -> JSONResponse:
    mime = (image.content_type or "").split(";")[0].strip().lower()
    if mime not in IMAGE_TYPES:
        raise HTTPException(415, "Photo must be JPG, PNG or WebP")
    raw = await image.read(vision.MAX_UPLOAD_BYTES + 1)
    if len(raw) > vision.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Photo is too large")
    merchant = get_merchant(session)
    try:
        scan, needs_reading = vision.start_scan(session, merchant.id, KINDS[kind], raw)
    except vision.BadImage:
        raise HTTPException(422, "Ye photo khul nahi rahi. Dobara photo lijiye.")
    if needs_reading:
        background.add_task(vision.run_scan, session.get_bind(), scan.id)
    return JSONResponse({"scan_id": scan.id, "status": scan.status.value, "url": f"/app/scan/{scan.id}"})


@router.post("/api/scan/khata")
async def upload_khata(background: BackgroundTasks, image: UploadFile = File(...),
                       session: Session = Depends(get_session)):
    return await _upload("khata", image, background, session)


@router.post("/api/scan/bill")
async def upload_bill(background: BackgroundTasks, image: UploadFile = File(...),
                      session: Session = Depends(get_session)):
    return await _upload("bill", image, background, session)


@router.get("/api/scan/{scan_id}")
def scan_status(scan_id: int, session: Session = Depends(get_session)) -> dict:
    return _status_json(session, _scan_or_404(session, scan_id))


@router.get("/api/scan/{scan_id}/image")
def scan_image(scan_id: int, session: Session = Depends(get_session)):
    scan = _scan_or_404(session, scan_id)
    try:
        return FileResponse(scan.image_path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
    except (OSError, RuntimeError):
        raise HTTPException(404, "Photo not found")


async def _payload(request: Request) -> dict[str, Any]:
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            raise HTTPException(400, "Body is not valid JSON")
        if not isinstance(body, dict):
            raise HTTPException(400, "Body must be a JSON object")
        return body
    form = await request.form()
    return {key: form.get(key) for key in form.keys()}


def _form_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """rows-3-amount=150 style form fields, or a JSON list in "rows"."""
    if isinstance(payload.get("rows"), list):
        return payload["rows"]
    rows: dict[int, dict[str, Any]] = {}
    for key, value in payload.items():
        parts = key.split("-")
        if len(parts) == 3 and parts[0] == "rows" and parts[1].isdigit():
            rows.setdefault(int(parts[1]), {"index": int(parts[1]), "include": False})[parts[2]] = value
    return [rows[i] for i in sorted(rows)]


def _error(request: Request, status: int, message: str) -> Response:
    if _is_htmx(request):
        # Keep the table on screen (and the shopkeeper's edits): only show the message.
        response = Response(status_code=204)
        return _with_toast(response, message)
    return JSONResponse({"error": message}, status_code=status)


@router.post("/api/scan/{scan_id}/confirm")
async def confirm(request: Request, scan_id: int, session: Session = Depends(get_session)):
    scan = _scan_or_404(session, scan_id)
    if scan.status != ScanStatus.READY:
        return _error(request, 409, "Ye scan pehle hi save ho chuka hai")
    payload = await _payload(request)
    try:
        if scan.kind == ScanKind.KHATA:
            raw_rows = _form_rows(payload)
            if not raw_rows or len(raw_rows) > vision.MAX_ROWS:
                return _error(request, 422, "Table khaali hai")
            rows = [vision.ConfirmRow.model_validate(r if _included(r) else _skipped_row(r)) for r in raw_rows]
            saved = vision.confirm_khata(session, scan, rows)
            total, count = outstanding(all_statuses(session, scan.merchant_id))
            message = f"{saved.count} entries khata mein likh di."
            result: dict[str, Any] = {
                "ok": True, "saved": saved.count, "udhaar": saved.udhaar, "jama": saved.jama,
                "new_customers": saved.new_customers, "outstanding": total, "customers_owing": count,
            }
            template = "partials/scan_body.html"
        else:
            body = vision.BillConfirm.model_validate(payload)
            payable, supplier, is_new = vision.confirm_bill(session, scan, body)
            days = (payable.due_date - now_ist().date()).days
            message = f"{supplier.name}: {format_inr(payable.amount)}, {days} din mein dena hai."
            result = {
                "ok": True, "payable_id": payable.id, "supplier": supplier.name, "new_supplier": is_new,
                "amount": payable.amount, "due_date": payable.due_date.isoformat(),
                "due_date_assumed": payable.due_date_assumed, "due_in_days": days,
            }
            template = "partials/scan_body.html"
    except ValidationError as exc:
        first = exc.errors()[0]
        field = str(first["loc"][-1]) if first.get("loc") else "value"
        hint = "Amount 1 se zyada likhiye" if field == "amount" else f"{field} check karein"
        return _error(request, 422, hint)
    except vision.ScanClosed:
        return _error(request, 409, "Ye scan pehle hi save ho chuka hai")
    except vision.DuplicateBill:
        return _error(request, 409, "Ye bill pehle se save hai")
    except ValueError as exc:
        return _error(request, 422, str(exc))

    if _is_htmx(request):
        session.refresh(scan)
        response = templates.TemplateResponse(request, template, _body_context(session, scan) | {"just_saved": True})
        return _with_toast(response, message)
    return JSONResponse(result)


def _included(row: dict[str, Any]) -> bool:
    value = row.get("include", True)
    return value is True or str(value).lower() in ("1", "true", "on", "yes")


def _skipped_row(row: dict[str, Any]) -> dict[str, Any]:
    """A switched-off line only needs to be valid enough to be ignored."""
    return {"index": row.get("index", 0), "include": False, "customer": "new", "kind": "UDHAAR", "amount": 1}


@router.post("/api/scan/{scan_id}/discard")
def discard(request: Request, scan_id: int, session: Session = Depends(get_session)):
    scan = _scan_or_404(session, scan_id)
    try:
        vision.discard_scan(session, scan)
    except vision.ScanClosed:
        return _error(request, 409, "Ye scan pehle hi save ho chuka hai")
    publish("khata.updated", scan_id=scan.id)
    if _is_htmx(request):
        response = Response(status_code=204)
        response.headers["HX-Redirect"] = f"/app/scan?kind={'khata' if scan.kind == ScanKind.KHATA else 'bill'}"
        return response
    return {"ok": True}


@router.post("/api/bills/{payable_id}/paid")
def mark_paid(request: Request, payable_id: int, session: Session = Depends(get_session)):
    merchant = get_merchant(session)
    payable = session.get(Payable, payable_id)
    if payable is None or payable.merchant_id != merchant.id:
        raise HTTPException(404, "Bill not found")
    if payable.status == PayableStatus.PAID:
        return _error(request, 409, "Ye bill pehle hi paid hai")
    payable.status = PayableStatus.PAID
    audit.log(session, merchant.id, Actor.SHOPKEEPER, "payable_paid", payable_id=payable.id, amount=payable.amount)
    session.add(payable)
    session.commit()
    publish("khata.updated", payable_id=payable.id)
    if _is_htmx(request):
        page = bills_page(session, merchant.id)
        response = templates.TemplateResponse(request, "app/bills.html", {"b": page, "active": "bills"})
        return _with_toast(response, f"{format_inr(payable.amount)} paid mark kar diya")
    return {"ok": True}

