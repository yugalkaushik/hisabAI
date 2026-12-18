"""Loan readiness API (system design 7.7, rules R21 to R23). The lender decides, never the app."""

import json
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlmodel import Session

from app.db import get_session
from app.models import Actor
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
