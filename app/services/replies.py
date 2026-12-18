"""Customer replies (system design 7.6, rule R16): what the customer meant, and what the app does.

- The FAST model reads the reply (schema 8.4). It gets today's date and weekday in IST, so
  "Monday ko dunga" can become a date.
- Dates are worked out in Python whenever the reply names one ("Monday", "kal", "4 din mein",
  "1 tarikh"). The AI date is used only when Python finds none, and only from today to
  today + 60 days.
- Without AI (demo mode, timeout, bad JSON) the same Python rules classify the reply.
- PROMISE_TO_PAY saves the promise date: reminders wait until the day after.
- ALREADY_PAID and DISPUTE pause reminders and ask the shopkeeper.
- STOP turns reminders off for good and confirms to the customer once.
- The note to the shopkeeper comes from the copy in docs/context.md 7.4, never from the AI,
  except for OTHER where the AI's short summary is shown.
"""

import logging
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from pydantic import BaseModel, ValidationError, field_validator
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app import copy
from app.clock import now_ist
from app.config import settings
from app.events import publish
from app.models import (
    Actor,
    Customer,
    CustomerMessage,
    Direction,
    EntryKind,
    EntrySource,
    LedgerEntry,
    Merchant,
    ReplyIntent,
    ReviewKind,
    ReviewStatus,
    ReviewTask,
)
from app.money import format_inr
from app.services import audit, sarvam_client
from app.services.khata import customer_status
from app.services.reminders import withdraw_pending
from app.services.sarvam_client import AIUnavailable

log = logging.getLogger(__name__)

MAX_PROMISE_DAYS = 60
LLM_TIMEOUT_SECONDS = 8
MAX_NOTE_CHARS = 120

# ---------- Reading the reply ----------

REPLY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": [i.value for i in ReplyIntent]},
        "promise_date": {"type": ["string", "null"], "description": "YYYY-MM-DD or null"},
        "note_for_shopkeeper": {"type": "string"},
    },
    "required": ["intent", "promise_date", "note_for_shopkeeper"],
    "additionalProperties": False,
}


def reply_prompt(today: date) -> str:
    return (
        "You read a WhatsApp reply that a kirana shop's customer sent after a polite payment reminder. "
        "The reply may be in Hindi, Hinglish, Tamil or English.\n"
        f"Today is {today.strftime('%A')}, {today.isoformat()} (India time).\n"
        "Pick one intent:\n"
        "- PROMISE_TO_PAY: the customer says when they will pay. Put that day in promise_date as "
        "YYYY-MM-DD. 'kal' means tomorrow, 'parso' the day after, a weekday means its next date after today.\n"
        "- ALREADY_PAID: the customer says they have already paid.\n"
        "- DISPUTE: the customer says the amount is wrong or they did not take the goods.\n"
        "- STOP: the customer asks to stop the reminders.\n"
        "- OTHER: anything else.\n"
        "promise_date is null unless the intent is PROMISE_TO_PAY. "
        "note_for_shopkeeper is one short line in simple Hinglish (Latin letters) saying what the customer "
        "wants. Never invent amounts. Reply with JSON only."
    )


class AIReply(BaseModel):
    """The model's answer, cleaned. Unknown intents become OTHER."""

    intent: ReplyIntent = ReplyIntent.OTHER
    promise_date: date | None = None
    note_for_shopkeeper: str = ""

    @field_validator("intent", mode="before")
    @classmethod
    def _intent(cls, v: Any) -> str:
        v = str(v or "").strip().upper().replace(" ", "_")
        return v if v in ReplyIntent.__members__ else ReplyIntent.OTHER.value

    @field_validator("promise_date", mode="before")
    @classmethod
    def _date(cls, v: Any) -> date | None:
        if not v or not isinstance(v, str):
            return None
        try:
            return date.fromisoformat(v.strip()[:10])
        except ValueError:
            return None

    @field_validator("note_for_shopkeeper", mode="before")
    @classmethod
    def _note(cls, v: Any) -> str:
        return " ".join(str(v or "").split())[:MAX_NOTE_CHARS]


@dataclass
class ReplyResult:
    intent: ReplyIntent
    promise_date: date | None = None
    ai_note: str = ""
    used_ai: bool = False
    error: str | None = None


# Python rules: used to find dates, and to classify when the AI is not available.

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

WEEKDAYS: dict[str, int] = {}
for _i, _words in enumerate([
    ("monday", "mon", "somvar", "somwar", "som", "सोमवार", "सोम"),
    ("tuesday", "tue", "tues", "mangalvar", "mangalwar", "mangal", "मंगलवार", "मंगल"),
    ("wednesday", "wed", "budhvar", "budhwar", "budh", "बुधवार", "बुध"),
    ("thursday", "thu", "thurs", "guruvar", "guruwar", "veervar", "brihaspativar", "गुरुवार", "वीरवार", "बृहस्पतिवार"),
    ("friday", "fri", "shukravar", "shukrawar", "shukra", "शुक्रवार", "शुक्र"),
    ("saturday", "sat", "shanivar", "shaniwar", "shani", "शनिवार", "शनि"),
    ("sunday", "sun", "ravivar", "raviwar", "itvaar", "itwar", "itvar", "रविवार", "इतवार"),
]):
    for _w in _words:
        WEEKDAYS[_w] = _i

NUMBER_WORDS = {
    "ek": 1, "one": 1, "एक": 1, "do": 2, "two": 2, "दो": 2, "teen": 3, "three": 3, "तीन": 3,
    "char": 4, "chaar": 4, "four": 4, "चार": 4, "paanch": 5, "panch": 5, "five": 5, "पांच": 5, "पाँच": 5,
    "chhe": 6, "chah": 6, "six": 6, "छह": 6, "छः": 6, "saat": 7, "seven": 7, "सात": 7,
    "aath": 8, "eight": 8, "आठ": 8, "nau": 9, "nine": 9, "नौ": 9, "das": 10, "ten": 10, "दस": 10,
    "pandrah": 15, "fifteen": 15, "पंद्रह": 15, "bees": 20, "twenty": 20, "बीस": 20,
}
_NUM = r"\b(\d{1,2}|" + "|".join(sorted(map(re.escape, NUMBER_WORDS), key=len, reverse=True)) + r")"

TODAY_WORDS = ("aaj", "aj", "today", "आज")
TOMORROW_WORDS = ("kal", "tomorrow", "कल")
DAY_AFTER_WORDS = ("parso", "parson", "parsoon", "परसों", "परसो")

STOP_PATTERNS = (
    r"\bstop\b", r"\bunsubscribe\b", r"band\s*kar", r"bandh\s*kar", r"reminder\s*band", r"mat\s*bhej",
    r"nahi\s*chahiye", r"बंद\s*कर", r"मत\s*भेज", r"रिमाइंडर\s*बंद",
)
PAID_PATTERNS = (
    r"de\s*diy[ae]", r"de\s*diye", r"diy[ae]\s*th[ae]", r"de\s*chuk[aie]", r"kar\s*diy[ae]", r"bhej\s*diy[ae]",
    r"chuka\s*diy[ae]", r"pay\s*kiy[ae]", r"\bpaid\b", r"already", r"jama\s*kar\s*diy",
    r"दे\s*दिय[ाे]", r"दे\s*दिए", r"भेज\s*दिय[ाे]", r"कर\s*दिय[ाे]", r"चुका\s*दिय", r"दे\s*चुक",
)
DISPUTE_PATTERNS = (
    r"galat", r"itn[ae]\s*nahi", r"zyada", r"jyada", r"kab\s*liy", r"nahi\s*liy", r"maine\s*nahi",
    r"\bwrong\b", r"not\s*mine", r"mistake", r"गलत", r"ग़लत", r"ज़्यादा", r"ज्यादा", r"नहीं\s*लिय",
)


def _clean(text: str) -> str:
    return " ".join(text.translate(_DEVANAGARI_DIGITS).lower().split())


def _words(text: str) -> list[str]:
    return re.findall(r"[\w\u0900-\u097F]+", text)


def _has(text: str, patterns: tuple[str, ...]) -> bool:
    return any(re.search(p, text) for p in patterns)


def _next_weekday(today: date, weekday: int) -> date:
    ahead = (weekday - today.weekday()) % 7
    return today + timedelta(days=ahead or 7)


def _day_of_month(today: date, day: int) -> date | None:
    """The next date with this day number ("1 tarikh"), this month or next."""
    year, month = today.year, today.month
    for _ in range(2):
        try:
            candidate = date(year, month, day)
        except ValueError:
            candidate = None
        if candidate is not None and candidate >= today:
            return candidate
        month += 1
        if month > 12:
            year, month = year + 1, 1
    return None


def find_promise_date(text: str, today: date) -> date | None:
    """A date the reply names, worked out in Python. None when it names none."""
    t = _clean(text)
    words = _words(t)

    m = re.search(_NUM + r"\s*(din|dino|days?|दिन)", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMBER_WORDS[m.group(1)]
        return today + timedelta(days=n)
    m = re.search(_NUM + r"\s*(hafte|hafton|weeks?|हफ्ते|हफ़्ते)", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMBER_WORDS[m.group(1)]
        return today + timedelta(days=7 * n)
    m = re.search(r"(\d{1,2})\s*(tarikh|taarikh|tareekh|tarik|तारीख|तारिख)", t) or re.search(
        r"(\d{1,2})(st|nd|rd|th)\b", t)
    if m:
        return _day_of_month(today, int(m.group(1)))
    for w in words:
        if w in WEEKDAYS:
            return _next_weekday(today, WEEKDAYS[w])
    if any(w in DAY_AFTER_WORDS for w in words):
        return today + timedelta(days=2)
    if any(w in TOMORROW_WORDS for w in words):
        return today + timedelta(days=1)
    if re.search(r"(agle|next)\s*(hafte|week)|अगले\s*हफ", t):
        return today + timedelta(days=7)
    if re.search(r"(agle|next)\s*(mahine|month)|अगले\s*महीने", t):
        return _day_of_month(today, 1) if today.day > 1 else today + timedelta(days=30)
    if any(w in TODAY_WORDS for w in words) or "shaam" in words or "tonight" in words:
        return today
    return None


def rules_intent(text: str, today: date) -> ReplyResult:
    """Classify without AI. STOP first, then paid, then dispute, then a named date."""
    t = _clean(text)
    if _has(t, STOP_PATTERNS):
        return ReplyResult(ReplyIntent.STOP)
    if _has(t, PAID_PATTERNS):
        return ReplyResult(ReplyIntent.ALREADY_PAID)
    if _has(t, DISPUTE_PATTERNS):
        return ReplyResult(ReplyIntent.DISPUTE)
    when = find_promise_date(text, today)
    if when is not None:
        return ReplyResult(ReplyIntent.PROMISE_TO_PAY, when)
    return ReplyResult(ReplyIntent.OTHER)


def _valid_promise(when: date | None, today: date) -> bool:
    return when is not None and today <= when <= today + timedelta(days=MAX_PROMISE_DAYS)


def _settle(result: ReplyResult, text: str, today: date) -> ReplyResult:
    """A promise needs a date from today to today + 60 days. The Python date wins when there is one."""
    if result.intent != ReplyIntent.PROMISE_TO_PAY:
        result.promise_date = None
        return result
    python_date = find_promise_date(text, today)
    if python_date is not None:
        result.promise_date = python_date
    if not _valid_promise(result.promise_date, today):
        result.intent, result.promise_date = ReplyIntent.OTHER, None
    return result


def classify(text: str, today: date | None = None) -> ReplyResult:
    """What the reply means. Never raises: falls back to the Python rules."""
    today = today or now_ist().date()
    text = text.strip()
    if re.fullmatch(r"\s*stop\s*[.!]*\s*", text, flags=re.IGNORECASE):
        return ReplyResult(ReplyIntent.STOP)  # the word the reminder asks for: no AI needed
    if not settings.ai_live:
        return _settle(rules_intent(text, today), text, today)

    started = time.perf_counter()
    messages = [{"role": "system", "content": reply_prompt(today)}, {"role": "user", "content": text[:500]}]
    try:
        data = sarvam_client.chat_json(messages, REPLY_SCHEMA, "customer_reply", max_tokens=200,
                                       timeout=LLM_TIMEOUT_SECONDS)
        ai = AIReply.model_validate(data)
    except (AIUnavailable, ValidationError, ValueError, TypeError) as exc:
        log.info("reply classification fell back to rules: %s", exc)
        result = rules_intent(text, today)
        result.error = str(exc)[:200]
        return _settle(result, text, today)
    log.info("reply classified as %s in %.2fs", ai.intent.value, time.perf_counter() - started)
    result = ReplyResult(ai.intent, ai.promise_date, ai.note_for_shopkeeper, used_ai=True)
    return _settle(result, text, today)


# ---------- Notes for the shopkeeper (docs/context.md 7.4) ----------


def short_date(d: date) -> str:
    return f"{d.day} {d.strftime('%b')}"


def promise_note(name: str, when: date) -> str:
    return copy.REPLY_NOTES["PROMISE_TO_PAY"].format(name=name, weekday=when.strftime("%A"), date=short_date(when))


def note_for(result: ReplyResult, customer: Customer) -> str | None:
    name = customer.display_name
    if result.intent == ReplyIntent.PROMISE_TO_PAY and result.promise_date:
        return promise_note(name, result.promise_date)
    if result.intent in (ReplyIntent.ALREADY_PAID, ReplyIntent.DISPUTE, ReplyIntent.STOP):
        return copy.REPLY_NOTES[result.intent.value].format(name=name)
    if result.ai_note:
        return f"{name}: {result.ai_note}"
    return None


# ---------- Acting on the reply ----------

REVIEW_OPTIONS = {
    ReplyIntent.ALREADY_PAID: [
        {"label": "Haan, mil gaya", "value": "settled"},
        {"label": "Nahi mila, reminder chalu", "value": "resume"},
        {"label": "Baad mein dekhunga", "value": "later"},
    ],
    ReplyIntent.DISPUTE: [
        {"label": "Amount sahi hai, reminder chalu", "value": "resume"},
        {"label": "Baad mein dekhunga", "value": "later"},
    ],
}


def _close_reply_tasks(session: Session, customer_id: int) -> None:
    for task in session.exec(select(ReviewTask).where(ReviewTask.kind == ReviewKind.REPLY_DISPUTE,
                                                      ReviewTask.status == ReviewStatus.OPEN)):
        if task.payload.get("customer_id") == customer_id:
            task.status, task.answer = ReviewStatus.ANSWERED, "replaced"
            session.add(task)


def _ask_shopkeeper(session: Session, customer: Customer, message: CustomerMessage, intent: ReplyIntent,
                    note: str) -> ReviewTask:
    _close_reply_tasks(session, customer.id)
    task = ReviewTask(
        merchant_id=customer.merchant_id, kind=ReviewKind.REPLY_DISPUTE, question_text=note,
        options=REVIEW_OPTIONS[intent],
        payload={"customer_id": customer.id, "message_id": message.id, "intent": intent.value,
                 "text": message.text, "balance": customer_status(session, customer.id).balance},
    )
    session.add(task)
    return task


def _confirm_stop(session: Session, merchant: Merchant, customer: Customer) -> CustomerMessage:
    text = copy.after_stop_text(customer.language, merchant.shop_name)
    out = CustomerMessage(merchant_id=merchant.id, customer_id=customer.id, direction=Direction.OUT,
                          text=text, handled=True, created_at=now_ist())
    session.add(out)
    return out


@dataclass
class Handled:
    result: ReplyResult
    note: str | None
    task: ReviewTask | None = None
    stop_confirmed: bool = False


def apply_reply(session: Session, customer: Customer, message: CustomerMessage, result: ReplyResult) -> Handled:
    """Save what the reply means and act on it (R16). The caller commits."""
    note = note_for(result, customer)
    message.intent = result.intent
    message.promise_date = result.promise_date
    message.note_for_shopkeeper = note
    message.handled = result.intent not in (ReplyIntent.ALREADY_PAID, ReplyIntent.DISPUTE)
    handled = Handled(result, note)

    if result.intent == ReplyIntent.PROMISE_TO_PAY:
        customer.promise_date = result.promise_date
        withdraw_pending(session, customer.id)
    elif result.intent in (ReplyIntent.ALREADY_PAID, ReplyIntent.DISPUTE):
        customer.reminders_paused = True
        customer.paused_reason = result.intent.value
        withdraw_pending(session, customer.id)
        session.add(message)
        session.flush()
        handled.task = _ask_shopkeeper(session, customer, message, result.intent, note or "")
    elif result.intent == ReplyIntent.STOP:
        first_time = not customer.stopped
        customer.stopped = True
        customer.whatsapp_opt_in = False
        withdraw_pending(session, customer.id)
        if first_time:
            _confirm_stop(session, session.get(Merchant, customer.merchant_id), customer)
            handled.stop_confirmed = True

    session.add(customer)
    session.add(message)
    audit.log(session, customer.merchant_id, Actor.AI, "reply_classified", customer_id=customer.id,
              message_id=message.id, intent=result.intent.value,
              promise_date=result.promise_date.isoformat() if result.promise_date else None,
              used_ai=result.used_ai, error=result.error)
    return handled


def process_reply(engine: Engine, message_id: int) -> None:
    """Background task: read the reply, act on it, tell the merchant app. Never raises."""
    with Session(engine) as session:
        message = session.get(CustomerMessage, message_id)
        if message is None or message.direction != Direction.IN or message.intent is not None:
            return
        customer = session.get(Customer, message.customer_id)
        try:
            handled = apply_reply(session, customer, message, classify(message.text))
            session.commit()
        except Exception:  # noqa: BLE001  (the reply is already saved; show it as a plain message)
            log.exception("reply %s could not be handled", message_id)
            session.rollback()
            handled = None
        name, text = customer.display_name, message.text
        note = handled.note if handled else None
        intent = handled.result.intent.value if handled else ReplyIntent.OTHER.value
        if handled and handled.stop_confirmed:
            publish("customer.message", customer_id=customer.id)
        if handled and handled.task is not None:
            publish("review.created", task_id=handled.task.id, question=handled.task.question_text)
    publish("customer.reply", customer_id=message.customer_id, name=name, text=text, note=note, intent=intent)


# ---------- The shopkeeper's answer to "keh rahe hain unhone de diya" ----------


class AlreadyAnswered(Exception):
    pass


def answer_reply_task(session: Session, task: ReviewTask, value: str) -> str:
    """Apply the shopkeeper's tap and return the line to show. The caller commits."""
    if task.status != ReviewStatus.OPEN:
        raise AlreadyAnswered()
    if value not in {o["value"] for o in task.options}:
        raise ValueError(value)
    customer = session.get(Customer, task.payload["customer_id"])
    name = customer.display_name
    settled = 0

    if value == "settled":
        settled = customer_status(session, customer.id).balance
        if settled > 0:
            session.add(LedgerEntry(
                merchant_id=customer.merchant_id, customer_id=customer.id, kind=EntryKind.PAYMENT,
                amount=settled, entry_date=now_ist().date(), source=EntrySource.MANUAL,
                raw_text=f'Customer ne kaha: "{task.payload.get("text", "")}"'[:200],
            ))
        line = (f"Theek hai, {name} ka {format_inr(settled)} jama kar diya. Hisaab saaf."
                if settled > 0 else f"Theek hai, {name} ka hisaab pehle se saaf hai.")
    elif value == "resume":
        line = f"Theek hai, {name} ko reminder phir se jaayenge."
    else:
        line = f"Theek hai, {name} ke reminder abhi band rahenge."

    if value in ("settled", "resume"):
        customer.reminders_paused = False
        customer.paused_reason = None
        session.add(customer)
    task.status, task.answer = ReviewStatus.ANSWERED, value
    session.add(task)
    message = session.get(CustomerMessage, task.payload.get("message_id"))
    if message is not None:
        message.handled = True
        session.add(message)
    audit.log(session, customer.merchant_id, Actor.SHOPKEEPER, "reply_answered", task_id=task.id,
              customer_id=customer.id, answer=value, amount=settled or None)
    return line
