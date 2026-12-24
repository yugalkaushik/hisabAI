"""Loan readiness API (system design 7.7, rules R21 to R23). The lender decides, never the app."""

import json
from dataclasses import asdict
from datetime import timedelta

from fastapi import APIRouter, Depends, Form, HTTPException
from fastapi.responses import Response
from sqlmodel import Session, select

from app.clock import now_ist
from app.db import engine, get_session
from app.events import publish
from app.models import (
    Actor,
    Customer,
    EntryKind,
    EntrySource,
    EntryStatus,
    LedgerEntry,
    Payable,
    PayableStatus,
    QrSale,
    Supplier,
)
from app.services import audit
from app.services.loan import TENURE_MONTHS, compute_readiness
from app.services.views import get_merchant

router = APIRouter(prefix="/api/loan", tags=["loan"])


@router.get("/readiness")
def readiness(session: Session = Depends(get_session)) -> dict:
    """The numbers behind the loan screen. All computed in Python from the database."""
    r = compute_readiness(session, get_merchant(session).id)
    data = asdict(r)
    data["recovery_rate"] = round(r.recovery_rate, 4)
    data["paytm_share"] = round(r.paytm_share, 4)
    data["monthly_sales_series"] = [{"month": m, "amount": a} for m, a in r.monthly_sales_series]
    data["label"] = "Loan readiness (not a credit score)"
    data["offer"] = (
        {"lender": "Partner lender (demo)", "amount": r.suggested_loan, "tenure_months": TENURE_MONTHS,
         "rate": "Rate shown by lender", "note": "The lender decides"}
        if r.loan_ready and r.suggested_loan else None
    )
    return data


@router.post("/continue")
def continue_with_lender(session: Session = Depends(get_session)) -> Response:
    """Demo only: in the real app this hands over to the lender's KFS and consent screens."""
    merchant = get_merchant(session)
    r = compute_readiness(session, merchant.id)
    if not (r.loan_ready and r.suggested_loan):
        raise HTTPException(409, "No offer right now")
    audit.log(session, merchant.id, Actor.SHOPKEEPER, "loan_offer_continue", amount=r.suggested_loan,
              tenure_months=TENURE_MONTHS, demo=True)
    session.commit()
    message = "Demo: asli app mein yahan se lender ka KFS aur consent khulta hai. Faisla lender karega."
    return Response(status_code=204, headers={"HX-Trigger": json.dumps({"toast": message})})


@router.post("/simulate")
def simulate_loan(scenario: str = Form("ready"), session: Session = Depends(get_session)) -> Response:
    """Seed or clear loan-related data so the loan screen can be tested in both states."""
    merchant = get_merchant(session)
    today = now_ist().date()

    _clear_sim_data(session, merchant.id)

    if scenario == "ready":
        _seed_loan_ready(session, merchant, today)
        toast = "Loan data seeded: 6 months QR sales, customers with payments, supplier bill. Loan ready!"
    elif scenario == "not_ready":
        _seed_loan_not_ready(session, merchant, today)
        toast = "Loan data seeded: minimal data, not loan-ready yet."
    else:
        toast = "Loan data cleared."

    session.commit()
    publish("khata.updated")
    return Response(status_code=204, headers={
        "HX-Trigger": json.dumps({"toast": toast}),
        "HX-Redirect": "/app/loan",
    })


def _clear_sim_data(session: Session, merchant_id: int) -> None:
    for row in session.exec(select(QrSale).where(QrSale.merchant_id == merchant_id)).all():
        session.delete(row)
    for row in session.exec(select(Payable).where(Payable.merchant_id == merchant_id)).all():
        session.delete(row)
    for row in session.exec(select(Supplier).where(Supplier.merchant_id == merchant_id)).all():
        session.delete(row)
    for row in session.exec(select(LedgerEntry).where(LedgerEntry.merchant_id == merchant_id)).all():
        session.delete(row)
    for row in session.exec(select(Customer).where(Customer.merchant_id == merchant_id)).all():
        session.delete(row)
    session.flush()


def _ensure_customer(session: Session, merchant_id: int, name: str, native: str) -> Customer:
    c = session.exec(select(Customer).where(
        Customer.merchant_id == merchant_id, Customer.display_name == name
    )).first()
    if c:
        return c
    c = Customer(merchant_id=merchant_id, display_name=name, name_latin=name,
                 name_native=native, greeting_name=name.split()[0] + " ji",
                 phone="+919900000001", whatsapp_opt_in=True, opt_in_at=now_ist())
    session.add(c)
    session.flush()
    return c


def _month_starts(today, months_back: int) -> list:
    from calendar import monthrange
    from datetime import date
    starts = []
    y, m = today.year, today.month
    for _ in range(months_back + 1):
        starts.insert(0, date(y, m, 1))
        m -= 1
        if m == 0:
            m, y = 12, y - 1
    return starts


def _seed_loan_ready(session: Session, merchant, today) -> None:
    merchant.khata_started_on = min(merchant.khata_started_on, today - timedelta(days=60))
    session.add(merchant)

    for start in _month_starts(today, 6)[:-1]:
        mid = start + timedelta(days=14)
        session.add(QrSale(merchant_id=merchant.id, sale_date=mid, amount=250_000, txn_count=20))

    c1 = _ensure_customer(session, merchant.id, "Ramesh Kumar", "रमेश कुमार")
    c2 = _ensure_customer(session, merchant.id, "Sunita Verma", "सुनीता वर्मा")

    for c, udhaar_amt, pay_amt, days_u, days_p in [
        (c1, 5000, 2000, 20, 10), (c2, 3000, 1500, 18, 8),
    ]:
        session.add(LedgerEntry(
            merchant_id=merchant.id, customer_id=c.id, kind=EntryKind.UDHAAR,
            amount=udhaar_amt, entry_date=today - timedelta(days=days_u),
            source=EntrySource.VOICE, raw_text="sim:udhaar", created_at=now_ist(),
        ))
        session.add(LedgerEntry(
            merchant_id=merchant.id, customer_id=c.id, kind=EntryKind.PAYMENT,
            amount=pay_amt, entry_date=today - timedelta(days=days_p),
            source=EntrySource.PAY_LINK, raw_text="sim:payment", created_at=now_ist(),
        ))

    supplier = Supplier(merchant_id=merchant.id, name="Gupta Traders")
    session.add(supplier)
    session.flush()
    session.add(Payable(
        merchant_id=merchant.id, supplier_id=supplier.id, bill_number="SIM-001",
        bill_date=today - timedelta(days=10), amount=35_000, due_date=today + timedelta(days=5),
    ))


def _seed_loan_not_ready(session: Session, merchant, today) -> None:
    merchant.khata_started_on = today - timedelta(days=10)
    session.add(merchant)

    start = _month_starts(today, 1)[0]
    session.add(QrSale(merchant_id=merchant.id, sale_date=start + timedelta(days=5),
                       amount=50_000, txn_count=5))

    c1 = _ensure_customer(session, merchant.id, "Ramesh Kumar", "रमेश कुमार")
    session.add(LedgerEntry(
        merchant_id=merchant.id, customer_id=c1.id, kind=EntryKind.UDHAAR,
        amount=2000, entry_date=today - timedelta(days=5),
        source=EntrySource.VOICE, raw_text="sim:udhaar", created_at=now_ist(),
    ))
