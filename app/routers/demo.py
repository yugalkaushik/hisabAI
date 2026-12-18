"""Demo controls: reset, fake time, mode, a Soundbox test and a numbers summary."""

from datetime import datetime, time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlmodel import Session, select

from app import clock
from app.clock import IST, fake_now_active, now_ist
from app.config import settings
from app.db import get_session
from app.events import publish
from app.models import Merchant
from app.money import format_inr, group_inr
from app.seed import reset_and_seed
from app.services import voice
from app.services.khata import all_statuses, outstanding
from app.services.loan import compute_readiness
from app.services.reminders import is_quiet_hours, select_batch_candidates

router = APIRouter(prefix="/api/demo", tags=["demo"])

# Fake time used by the demo controls toggle: today at 18:30, before quiet hours start.
FAKE_TIME_OF_DAY = time(18, 30)


class FakeTimeRequest(BaseModel):
    on: bool


def demo_state() -> dict:
    now = now_ist()
    return {
        "ai_mode": settings.ai_mode,
        "whatsapp": settings.whatsapp_mode,
        "fake_time": fake_now_active(),
        "fake_time_from_env": bool(settings.FAKE_NOW),
        "sample_data": settings.SAMPLE_DATA,
        "now": now.isoformat(),
        "now_label": now.strftime("%a %d %b, %I:%M %p").replace(" 0", " "),
        "quiet_hours": is_quiet_hours(now),
    }


def _require_sample_data() -> None:
    if not settings.SAMPLE_DATA:
        raise HTTPException(404, "Not found")


@router.get("/state")
def state() -> dict:
    return demo_state()


@router.post("/reset")
def reset_demo(session: Session = Depends(get_session)) -> dict:
    _require_sample_data()
    reset_and_seed(session.get_bind())
    voice.reset_state()
    publish("demo.reset")
    return {"ok": True}


@router.post("/fake-time")
def fake_time(body: FakeTimeRequest) -> dict:
    _require_sample_data()
    if body.on:
        today = datetime.now(IST).date()
        clock.set_fake_now(datetime.combine(today, FAKE_TIME_OF_DAY, IST), ticking=True)
    else:
        clock.set_fake_now(None)
    publish("demo.time", **demo_state())
    return demo_state()


@router.post("/soundbox-test")
def soundbox_test() -> dict:
    """Plays a sample line on the Soundbox panel. Never a balance (rule R17)."""
    _require_sample_data()
    amount = 100
    event = {
        "amount": amount,
        "display": f"₹{group_inr(amount)} mila",
        "speak": f"₹{group_inr(amount)} मिला।",
        "matched": False,
        "audio_url": None,
    }
    publish("soundbox.say", **event)
    return event


@router.get("/summary")
def summary(session: Session = Depends(get_session)) -> dict:
    merchant = session.exec(select(Merchant)).one()
    total, count = outstanding(all_statuses(session, merchant.id))
    loan = compute_readiness(session, merchant.id)
    batch = select_batch_candidates(session, merchant.id)
    return {
        "shop": merchant.shop_name,
        "udhaar_outstanding": format_inr(total),
        "customers_owing": count,
        "repaid_30d": format_inr(loan.repaid_30d),
        "repaid_via_paytm_30d": format_inr(loan.repaid_via_paytm_30d),
        "recovery_rate": round(loan.recovery_rate, 2),
        "payables_due_30d": format_inr(loan.payables_due_30d),
        "cash_gap": format_inr(loan.cash_gap),
        "monthly_sales": format_inr(loan.monthly_sales),
        "suggested_loan": format_inr(loan.suggested_loan),
        "readiness_score": loan.score,
        "tonight_batch": {
            "count": len(batch),
            "total": format_inr(sum(c.amount for c in batch)),
            "customers": [f"{c.customer.display_name} {format_inr(c.amount)}" for c in batch],
        },
    }
