"""HisabAI FastAPI app. Run with: uvicorn app.main:app --reload --port 3001 (one worker)."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from app.clock import fake_now_active, now_ist
from app.config import ROOT_DIR, settings
from app.db import engine, init_db
from app.events import bus
from app.models import Merchant
from app.routers import customer, customers, demo, loan, pages, pay, payments, reminders, scan, sse, stage, voice
from app.seed import seed_initial
from app.services.reminders import send_due_scheduled

log = logging.getLogger("hisabai")

SCHEDULER_SECONDS = 30


def _send_scheduled() -> None:
    with Session(engine) as session:
        sent = send_due_scheduled(session)
    if sent:
        log.info("sent %d scheduled reminders", sent)


async def _scheduler() -> None:
    """Sends reminders that were scheduled for 9 am (quiet hours, rule R14)."""
    while True:
        await asyncio.sleep(SCHEDULER_SECONDS)
        try:
            await asyncio.to_thread(_send_scheduled)
        except Exception:
            log.exception("scheduled reminders failed")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    bus.bind(asyncio.get_running_loop())
    init_db()
    with Session(engine) as session:
        if session.exec(select(Merchant)).first() is None:
            seed_initial(session)
    task = asyncio.create_task(_scheduler())
    yield
    task.cancel()


app = FastAPI(title="HisabAI", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT_DIR / "app" / "static"), name="static")
app.include_router(demo.router)
app.include_router(sse.router)
app.include_router(stage.router)
app.include_router(scan.router)  # before pages: its /app/{section} catches the rest
app.include_router(customers.router)  # before pages: /app/khata/new is not a customer id
app.include_router(pages.router)
app.include_router(customer.router)
app.include_router(payments.router)
app.include_router(reminders.router)
app.include_router(pay.router)
app.include_router(voice.router)
app.include_router(loan.router)


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "ai_mode": "live" if settings.ai_live else "fixtures",
        "whatsapp": "live" if settings.whatsapp_live else "simulated",
        "now": now_ist().isoformat(),
        "fake_time": fake_now_active(),
    }
