"""Voice turns (system design 7.3): words in, a reply and an action card out.

- The parser (services/intents.py) only finds the intent and the words for the name and amount.
- This module picks the customer ("which one?" chips when unsure), reads every number from the
  database (rule R5), and never writes or sends without a "haan" or a tap (rule R7): it creates
  a PendingAction that expires after 2 minutes.
- Conversation state (last customer, a question waiting for an answer) is kept in memory per
  merchant, which is enough for the prototype (one worker).
"""

import logging
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from rapidfuzz import fuzz
from sqlmodel import Session, select

from app import copy
from app.clock import now_ist
from app.config import settings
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
    PendingAction,
    PendingKind,
    PendingStatus,
    ReminderBatch,
    ReminderChannel,
    RequestedBy,
    Supplier,
)
from app.money import format_inr, format_inr_short, group_inr
from app.services import audit, sarvam_client
from app.services import customers as customer_svc
from app.services.intents import Intent, IntentType, SummaryType, parse_amount, parse_intent, parse_rules
from app.services.loan import actionable_guidance, compute_readiness
from app.services.khata import all_statuses, customer_status, outstanding
from app.services.reminders import (
    BatchClosed,
    approve_batch,
    batch_view,
    last_sent_at,
    open_batch,
    prepare_batch,
    request_reminder,
)
from app.services.whatsapp import is_demo_recipient

log = logging.getLogger("hisabai.voice")

PENDING_TTL = timedelta(minutes=2)
LAST_CUSTOMER_TTL = timedelta(minutes=5)
WAITING_TTL = timedelta(minutes=5)
MATCH_SCORE = 80
SUGGEST_SCORE = 60
MAX_CHIPS = 3

LANGUAGES = ("hi-IN", "en-IN", "ta-IN")
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_HINGLISH = {"ko", "ka", "ki", "ke", "ne", "hai", "kitna", "kitne", "baaki", "baki", "udhaar", "udhar", "likh", "likho",
             "bhej", "bhejo", "diye", "haan", "han", "nahi", "aaj", "kul", "sabse", "karo", "kar", "aur", "mat", "sahi",
             "theek", "wapas", "dena", "uska", "do", "ji", "aunty", "bhai", "bhaiya", "wala", "kuch", "bhi", "kya",
             "kaun", "sau", "hazaar", "dedh", "dhai"}
_ENGLISH = {"how", "much", "what", "who", "send", "add", "owe", "owes", "paid", "the", "for", "him", "her", "yes",
            "no", "total", "balance", "does", "is", "please", "today", "cancel", "today's"}


# ---------- State ----------


@dataclass
class Waiting:
    """An intent that needs one more thing: which customer, or how much."""

    intent: Intent
    need: str  # "customer" or "amount"
    options: list[int] = field(default_factory=list)
    customer_id: int | None = None
    created_at: datetime = field(default_factory=now_ist)


@dataclass
class ConvState:
    last_customer_id: int | None = None
    last_customer_at: datetime | None = None
    last_intent: str | None = None
    waiting: Waiting | None = None
    language: str | None = None  # language of the last turn


_states: dict[int, ConvState] = {}
_lock = threading.Lock()


def state_for(merchant_id: int) -> ConvState:
    with _lock:
        return _states.setdefault(merchant_id, ConvState())


def reset_state() -> None:
    """Forget the conversation (demo reset)."""
    with _lock:
        _states.clear()


def _remember(st: ConvState, customer: Customer) -> None:
    st.last_customer_id = customer.id
    st.last_customer_at = now_ist()


# ---------- Replies ----------


@dataclass
class Reply:
    text: str
    speak: str
    lang: str
    intent: str = IntentType.UNKNOWN.value
    card: dict | None = None


def detect_language(text: str, stt_language: str | None = None, default: str = "hi-IN") -> str:
    """The reply language follows the shopkeeper: Tamil script, Devanagari, Hinglish words or English."""
    if _TAMIL.search(text):
        return "ta-IN"
    if _DEVANAGARI.search(text):
        return "hi-IN"
    if stt_language in ("hi-IN", "ta-IN"):
        return stt_language
    words = set(re.findall(r"[a-z']+", text.lower()))
    if words & _HINGLISH:
        return "hi-IN"
    if words & _ENGLISH:
        return "en-IN"
    return default if default in LANGUAGES else "hi-IN"  # "300", a name: keep the conversation's language


def _numbers(text: str) -> list[str]:
    return re.findall(r"\d+(?:,\d+)*", text)


def _tamil(english: str) -> str | None:
    """Tamil reply written by the FAST model from the English line; every number must survive."""
    try:
        out = sarvam_client.chat_text([
            {"role": "system", "content": "Rewrite the shop assistant's reply in simple spoken Tamil. Keep every "
                                          "number, rupee amount and person's name exactly as written. Reply with the "
                                          "Tamil sentence only."},
            {"role": "user", "content": english},
        ])
    except sarvam_client.AIUnavailable:
        return None
    if not out or any(n not in out for n in _numbers(english)):
        log.info("Tamil reply failed the number check, using English")
        return None
    return out


def say(key: str, lang: str, intent: str = "", card: dict | None = None, **values: object) -> Reply:
    if lang == "ta-IN":
        text, _ = copy.reply(key, "en-IN", **values)
        tamil = _tamil(text)
        if tamil:
            return Reply(tamil, tamil, "ta-IN", intent, card)
        return Reply(text, text, "en-IN", intent, card)
    text, speak = copy.reply(key, lang, **values)
    return Reply(text, speak, lang, intent, card)


def _n(customer: Customer) -> dict[str, str]:
    """Name values for the templates: display name on screen, native script for the voice."""
    return {"name": customer.display_name, "name_native": customer.name_native or customer.display_name}


# ---------- Customers ----------


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s\u0900-\u097F\u0B80-\u0BFF]", " ", text.lower()).split())


def name_score(spoken: str, customer: Customer) -> float:
    names = [customer.display_name, customer.name_latin, customer.name_native, *customer.aliases]
    spoken_n = _norm(spoken)
    return max((fuzz.token_set_ratio(spoken_n, _norm(n)) for n in names if n), default=0)


def resolve_customer(session: Session, merchant_id: int, spoken: str, st: ConvState) -> tuple[Customer | None, list[Customer]]:
    """(the customer, []) when sure, else (None, options to ask about)."""
    customers = session.exec(select(Customer).where(Customer.merchant_id == merchant_id)).all()
    scored = sorted(((name_score(spoken, c), c) for c in customers), key=lambda x: (-x[0], x[1].id))
    strong = [c for s, c in scored if s >= MATCH_SCORE]
    if len(strong) == 1:
        return strong[0], []
    if len(strong) > 1:
        recent = st.last_customer_at is not None and now_ist() - st.last_customer_at <= LAST_CUSTOMER_TTL
        if recent and st.last_customer_id in {c.id for c in strong}:
            return next(c for c in strong if c.id == st.last_customer_id), []
        exact = [c for c in strong if _norm(c.display_name) == _norm(spoken)]
        if len(exact) == 1:
            return exact[0], []
        return None, strong[:MAX_CHIPS]
    return None, [c for s, c in scored if s >= SUGGEST_SCORE][:2]


def _chips(session: Session, options: list[Customer]) -> dict:
    statuses = {c.id: customer_status(session, c.id).balance for c in options}
    return {
        "type": "pick",
        "options": [{"customer_id": c.id, "label": c.display_name,
                     "sub": f"₹{group_inr(statuses[c.id])} baaki" if statuses[c.id] > 0 else "Kuch baaki nahi"}
                    for c in options],
    }


def _ask_which(session: Session, st: ConvState, intent: Intent, options: list[Customer], lang: str) -> Reply:
    st.waiting = Waiting(intent, "customer", [c.id for c in options])
    card = _chips(session, options)
    if len(options) >= 2:
        a, b = options[0], options[1]
        return say("which_one", lang, intent.intent.value, card, a=a.display_name, b=b.display_name,
                   a_native=a.name_native or a.display_name, b_native=b.name_native or b.display_name)
    return say("ask_customer", lang, intent.intent.value, card)


NEW_CUSTOMER_KINDS = {IntentType.ADD_UDHAAR: "UDHAAR", IntentType.RECORD_PAYMENT: "PAYMENT"}


def _offer_new_customer(intent: Intent, lang: str) -> Reply:
    """No customer by this name: offer to add them, with the name and amount already filled in."""
    spoken = " ".join(intent.customer_name.split())
    native = spoken if customer_svc.DEVANAGARI.search(spoken) else ""
    shown = customer_svc.to_latin(spoken)
    kind = NEW_CUSTOMER_KINDS.get(intent.intent)
    card = {"type": "new_customer", "name": shown, "name_native": native,
            "amount": intent.amount if kind else None, "kind": kind or "UDHAAR", "with_entry": bool(kind)}
    return say("new_customer", lang, intent.intent.value, card, name=shown, name_native=native or spoken)


def remember_customer(merchant_id: int, customer: Customer) -> None:
    """A customer added from the voice card becomes "the last customer" for the next turn."""
    st = state_for(merchant_id)
    st.waiting = None
    _remember(st, customer)


def _customer_for(session: Session, merchant_id: int, st: ConvState, intent: Intent, lang: str) -> Customer | Reply:
    """The customer this intent is about, or a reply that asks."""
    if intent.customer_name:
        customer, options = resolve_customer(session, merchant_id, intent.customer_name, st)
        if customer is not None:
            return customer
        if options:
            return _ask_which(session, st, intent, options, lang)
        return _offer_new_customer(intent, lang)
    if st.last_customer_id is not None:
        customer = session.get(Customer, st.last_customer_id)
        if customer is not None:
            return customer
    st.waiting = Waiting(intent, "customer")
    return say("ask_customer", lang, intent.intent.value)


# ---------- Pending actions (rule R7) ----------

_TITLES = {
    PendingKind.ADD_UDHAAR: "Udhaar likhna hai",
    PendingKind.RECORD_PAYMENT: "Jama karna hai",
    PendingKind.SEND_REMINDER: "Reminder request",
    PendingKind.APPROVE_BATCH: "Tonight's reminders",
}


def _pending(session: Session, merchant_id: int, kind: PendingKind, params: dict, reply: Reply,
             lines: list[str] | None = None) -> Reply:
    """Save the action, waiting for "haan" or a tap, and attach the confirm card to the reply."""
    for old in session.exec(select(PendingAction).where(PendingAction.merchant_id == merchant_id,
                                                        PendingAction.status == PendingStatus.WAITING)):
        old.status = PendingStatus.CANCELLED  # one question at a time
        session.add(old)
    now = now_ist()
    action = PendingAction(merchant_id=merchant_id, kind=kind, params=params, readback_text=reply.text,
                           expires_at=now + PENDING_TTL, created_at=now)
    session.add(action)
    session.flush()
    audit.log(session, merchant_id, Actor.AI, "voice_readback", pending_action_id=action.id, kind=kind.value,
              params=params, readback=reply.text)
    session.commit()
    reply.card = {"type": "confirm", "id": action.id, "kind": kind.value, "title": _TITLES[kind],
                  "question": reply.text, "lines": lines or [], "expires_at": action.expires_at.isoformat()}
    return reply


def latest_pending(session: Session, merchant_id: int) -> PendingAction | None:
    return session.exec(
        select(PendingAction)
        .where(PendingAction.merchant_id == merchant_id, PendingAction.status == PendingStatus.WAITING)
        .order_by(PendingAction.created_at.desc(), PendingAction.id.desc())
    ).first()


def _expired(session: Session, action: PendingAction) -> bool:
    if now_ist() <= action.expires_at:
        return False
    action.status = PendingStatus.EXPIRED
    session.add(action)
    session.commit()
    return True


# ---------- Intent handlers ----------


def _ask_balance(session: Session, st: ConvState, customer: Customer, lang: str) -> Reply:
    _remember(st, customer)
    status = customer_status(session, customer.id)
    if status.balance <= 0:
        return say("balance_zero", lang, IntentType.ASK_BALANCE.value,
                   {"type": "balance", "customer_id": customer.id, "name": customer.display_name, "amount": 0, "days": 0},
                   **_n(customer))
    days = status.days_outstanding(now_ist().date())
    card = {"type": "balance", "customer_id": customer.id, "name": customer.display_name,
            "amount": status.balance, "days": days}
    return say("balance", lang, IntentType.ASK_BALANCE.value, card, amount=group_inr(status.balance), days=days,
               **_n(customer))


def _entry_readback(session: Session, merchant_id: int, st: ConvState, intent: Intent, customer: Customer,
                    lang: str, transcript: str) -> Reply:
    _remember(st, customer)
    if intent.amount is None:
        st.waiting = Waiting(intent, "amount", customer_id=customer.id)
        return say("ask_amount", lang, intent.intent.value, None, **_n(customer))
    adding = intent.intent == IntentType.ADD_UDHAAR
    kind = PendingKind.ADD_UDHAAR if adding else PendingKind.RECORD_PAYMENT
    reply = say("add_readback" if adding else "pay_readback", lang, intent.intent.value, None,
                amount=group_inr(intent.amount), **_n(customer))
    balance = customer_status(session, customer.id).balance
    after = balance + intent.amount if adding else balance - intent.amount
    lines = [f"Abhi baaki ₹{group_inr(balance)}", f"Uske baad ₹{group_inr(after)}"]
    params = {"customer_id": customer.id, "amount": intent.amount, "transcript": transcript[:300]}
    return _pending(session, merchant_id, kind, params, reply, lines)


_REMINDER_KEYS = {
    "sent": "remind_sent", "scheduled": "remind_scheduled", "nothing_due": "balance_zero",
    "stopped": "remind_stopped", "no_optin": "remind_no_optin", "paused": "remind_paused",
    "delivery_unavailable": "remind_delivery_unavailable", "delivery_failed": "remind_delivery_failed",
    "already_scheduled": "remind_already_scheduled", "confirm_night": "remind_night",
    "confirm_promise": "remind_promise", "ready": "remind_readback",
}


def _reminder_reply(session: Session, outcome, lang: str) -> Reply:
    """Turn a reminder outcome into a reply in the shopkeeper's language."""
    c = outcome.customer
    values = {**_n(c), "amount": group_inr(outcome.amount)}
    key = _REMINDER_KEYS.get(outcome.status, "remind_recent")
    if outcome.status == "sent" and outcome.reminder.channel == ReminderChannel.SIMULATED:
        key = "remind_done"
    if outcome.status == "confirm_recent":
        last = last_sent_at(session, c.merchant_id).get(c.id)
        days = (now_ist().date() - last.date()).days if last else 0
        key = "remind_recent_today" if days == 0 else "remind_recent"
        values["days"] = days
    if outcome.status == "confirm_promise" and c.promise_date:
        values["date"] = c.promise_date.strftime("%A, %d %b").replace(" 0", " ")
    return say(key, lang, IntentType.SEND_REMINDER.value, None, **values)


def _send_reminder(session: Session, merchant_id: int, st: ConvState, customer: Customer, lang: str) -> Reply:
    _remember(st, customer)
    outcome = request_reminder(session, merchant_id, customer.id, requested_by=RequestedBy.VOICE, dry_run=True)
    reply = _reminder_reply(session, outcome, lang)
    if outcome.status == "ready":
        params = {"customer_id": customer.id, "force": False, "schedule": False}
    elif outcome.status in ("confirm_recent", "confirm_promise"):
        params = {"customer_id": customer.id, "force": True, "schedule": False}
    elif outcome.status == "confirm_night":
        params = {"customer_id": customer.id, "force": False, "schedule": True}
    else:
        return reply  # nothing to confirm: no opt-in, nothing due, stopped...
    destination = (
        "WhatsApp test number par jayega; payment link demo-only hai"
        if settings.whatsapp_test_send_ready and is_demo_recipient(customer.phone)
        else "In-app customer chat only; WhatsApp par nahi jayega"
    )
    lines = [f"{customer.display_name}: ₹{group_inr(outcome.amount)}", destination]
    return _pending(session, merchant_id, PendingKind.SEND_REMINDER, params, reply, lines)


def _prepare_batch(session: Session, merchant_id: int, lang: str) -> Reply:
    batch = prepare_batch(session, merchant_id)
    if batch is None:
        return say("batch_empty", lang, IntentType.PREPARE_BATCH.value)
    view = batch_view(session, batch)
    reply = say("batch_ready", lang, IntentType.PREPARE_BATCH.value, None, count=view.count, total=group_inr(view.total))
    lines = [f"{i.customer.display_name}: ₹{group_inr(i.amount)}" for i in view.items]
    return _pending(session, merchant_id, PendingKind.APPROVE_BATCH, {"batch_id": batch.id}, reply, lines)


def _summary(session: Session, merchant_id: int, kind: SummaryType | None, lang: str) -> Reply:
    intent = IntentType.ASK_SUMMARY.value
    statuses = all_statuses(session, merchant_id)
    if kind == SummaryType.TODAY_COLLECTION:
        today = now_ist().date()
        payments = session.exec(select(LedgerEntry).where(
            LedgerEntry.merchant_id == merchant_id, LedgerEntry.kind == EntryKind.PAYMENT,
            LedgerEntry.status == EntryStatus.CONFIRMED, LedgerEntry.entry_date == today)).all()
        amount, count = sum(p.amount for p in payments), len({p.customer_id for p in payments})
        card = {"type": "list", "title": "Aaj wapas aaya", "rows": [{"label": "Total", "value": f"₹{group_inr(amount)}"},
                                                                     {"label": "Customers", "value": str(count)}]}
        return say("today", lang, intent, card, amount=group_inr(amount), count=count)
    if kind == SummaryType.TOP_DEBTORS:
        customers = {c.id: c for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id))}
        top = sorted(((s.balance, cid) for cid, s in statuses.items() if s.balance > 0), key=lambda x: (-x[0], x[1]))[:3]
        if len(top) < 3:
            total, count = outstanding(statuses)
            return say("total", lang, intent, None, total=group_inr(total), count=count)
        values = {}
        for i, (bal, cid) in enumerate(top, start=1):
            values[f"n{i}"] = customers[cid].display_name
            values[f"a{i}"] = group_inr(bal)
        card = {"type": "list", "title": "Sabse zyada baaki",
                "rows": [{"label": customers[cid].display_name, "value": f"₹{group_inr(bal)}", "customer_id": cid}
                         for bal, cid in top]}
        reply = say("top", lang, intent, card, **values)
        if lang == "hi-IN":  # speak the names in Devanagari
            native = {f"n{i}": customers[cid].name_native or customers[cid].display_name for i, (_, cid) in enumerate(top, 1)}
            reply.speak = copy.VOICE["top"]["speak_hi"].format(**{**values, **native})
        return reply
    if kind == SummaryType.SUPPLIER_DUES:
        today = now_ist().date()
        rows = session.exec(
            select(Payable, Supplier).join(Supplier, Supplier.id == Payable.supplier_id)
            .where(Payable.merchant_id == merchant_id, Payable.status == PayableStatus.OPEN,
                   Payable.due_date <= today + timedelta(days=30))
            .order_by(Payable.due_date)).all()
        if not rows:
            return Reply("Agle 30 din mein suppliers ko kuch nahi dena hai.", "अगले 30 दिन में सप्लायर को कुछ नहीं देना है।",
                         lang if lang != "ta-IN" else "hi-IN", intent)
        first, supplier = rows[0]
        total = sum(p.amount for p, _ in rows)
        when = first.due_date.strftime("%d %b").lstrip("0")
        card = {"type": "list", "title": "Supplier dues, 30 din",
                "rows": [{"label": s.name, "value": f"₹{group_inr(p.amount)}", "sub": p.due_date.strftime("%d %b").lstrip("0")}
                         for p, s in rows]}
        return say("supplier", lang, intent, card, total=group_inr(total), supplier=supplier.name,
                   amount=group_inr(first.amount), when=when)
    total, count = outstanding(statuses)
    card = {"type": "list", "title": "Udhaar baaki", "rows": [{"label": "Total", "value": f"₹{group_inr(total)}"},
                                                               {"label": "Customers", "value": str(count)}]}
    return say("total", lang, intent, card, total=group_inr(total), count=count)


_CHECKLIST_REASONS = {
    "sales_history": ("3 mahine ki QR sale chahiye", "3 महीने की QR सेल चाहिए"),
    "khata_active": ("Khata 4 hafte tak chalayein", "खाता 4 हफ्ते तक चलाएँ"),
    "recovery": ("Udhaar recovery 30% se upar honi chahiye", "उधार रिकवरी 30% से ऊपर होनी चाहिए"),
    "paytm_share": ("20% payment Paytm se aani chahiye", "20% पेमेंट Paytm से आनी चाहिए"),
}

_LOAN_AI_SYSTEM = """You are a loan advisor inside a kirana shop app. The shopkeeper asks you questions about their loan.
You have their real business data below. Your job: ANSWER THEIR EXACT QUESTION. Do NOT repeat a generic summary.

Response rules:
- Read what they asked. Answer ONLY that. Different questions need different answers.
- 2 sentences max. Talk like a friend, in simple Hinglish (Hindi words, Roman script).
- Use ONLY the numbers given. Never invent amounts, rates, or percentages.
- Never say "demo", "test", "report", or "HisabAI".
- Do NOT use emojis.

Question types and what to say:
- "Loan mil sakta hai?" / "Loan ready?" -> Yes/no, score, amount if ready.
- "Kitna loan milega?" / "Loan amount?" -> The exact suggested amount and what it is based on (sales or cash gap).
- "1 lakh chahiye" / "Zyada loan chahiye" -> Can they get that much? Compare what they asked vs the max (suggested_loan). If they want more, explain WHY the cap is lower (monthly sales limit).
- "Kyun nahi mil raha?" / "Kya kami hai?" -> Only the FAILED checklist items, with specific numbers and what to fix.
- "Score kaise badhega?" / "Kya karu?" -> The single most impactful tip from the actionable tips.
- "EMI kitni hogi?" / "Rate kya hai?" -> Say the lender decides the rate and EMI, not the app.
- "Loan le lo" / "Apply karo" -> If ready, tell them to tap "Continue with lender" on the loan screen. If not, say what is missing.
- Generic / unclear -> Score and one-line status (ready or what is missing)."""


def _loan_ai_reply(r, transcript: str, lang: str) -> str | None:
    guidance = actionable_guidance(r)
    data = (
        f"Score: {r.score}/100 | Loan ready: {'Yes' if r.loan_ready else 'No'}\n"
        f"Suggested loan: {format_inr(r.suggested_loan) if r.suggested_loan else 'Not eligible'}\n"
        f"Max possible (cap): {format_inr(r.cap)} (= half of monthly sales, up to 2 lakh)\n"
        f"Monthly QR sales: {format_inr(r.monthly_sales)} | Months with sales: {r.months_of_sales}\n"
        f"Udhaar baaki: {format_inr(r.udhaar_outstanding)} | Repaid 30d: {format_inr(r.repaid_30d)}\n"
        f"Repaid via Paytm: {format_inr(r.repaid_via_paytm_30d)}\n"
        f"Recovery rate: {round(r.recovery_rate * 100)}% | Paytm share: {round(r.paytm_share * 100)}%\n"
        f"Cash gap: {format_inr(r.cash_gap)} | Loan sized by: {r.sized_by}\n"
    )
    checklist = ""
    for c in r.checklist:
        checklist += f"- {c.label}: {c.detail} [{'PASS' if c.passed else 'FAIL'}]\n"
    tips = ""
    if guidance:
        for g in guidance:
            tips += f"- {g.english}\n"

    messages = [
        {"role": "system", "content": _LOAN_AI_SYSTEM},
        {"role": "user", "content": f"Shopkeeper said: \"{transcript}\"\n\nData:\n{data}\nChecklist:\n{checklist}"
                                    + (f"\nActionable tips:\n{tips}" if tips else "")},
    ]
    try:
        return sarvam_client.chat_text(messages, max_tokens=200)
    except sarvam_client.AIUnavailable:
        return None


def _ask_loan(session: Session, merchant_id: int, lang: str, transcript: str = "") -> Reply:
    r = compute_readiness(session, merchant_id)
    failed = [c for c in r.checklist if not c.passed]
    card = {"type": "loan", "score": r.score, "loan_ready": r.loan_ready,
            "amount": r.suggested_loan, "navigate": "/app/loan",
            "failed": [{"key": c.key, "label": _CHECKLIST_REASONS.get(c.key, (c.label, c.label))[0],
                         "detail": c.detail} for c in failed]}

    ai_text = _loan_ai_reply(r, transcript or "loan status batao", lang)
    if ai_text:
        return Reply(ai_text, ai_text, lang, IntentType.ASK_LOAN.value, card)

    if r.loan_ready and r.suggested_loan > 0:
        return say("loan_ready", lang, IntentType.ASK_LOAN.value, card,
                   score=r.score, amount=group_inr(r.suggested_loan))
    reasons_hi = ". ".join(_CHECKLIST_REASONS[c.key][0] for c in failed if c.key in _CHECKLIST_REASONS)
    reasons_speak = ". ".join(_CHECKLIST_REASONS[c.key][1] for c in failed if c.key in _CHECKLIST_REASONS)
    return say("loan_not_ready", lang, IntentType.ASK_LOAN.value, card,
               score=r.score, reasons=reasons_hi or "Loan screen dekhein.",
               reasons_speak=reasons_speak or "लोन स्क्रीन देखें।")


# ---------- Doing what was confirmed ----------


def _resolve_in(names: list[str], customers: list[Customer], st: ConvState) -> tuple[list[Customer], list[str]]:
    """Customers among `customers` meant by the spoken names. Ambiguous names prefer the last customer."""
    picked: list[Customer] = []
    for spoken in names:
        hits = [c for c in customers if name_score(spoken, c) >= MATCH_SCORE]
        if len(hits) > 1 and st.last_customer_id in {c.id for c in hits}:
            hits = [c for c in hits if c.id == st.last_customer_id]
        exact = [c for c in hits if _norm(c.display_name) == _norm(spoken)]
        picked.extend(exact or hits)
    unique = list({c.id: c for c in picked}.values())
    return unique, [c.display_name for c in unique]


def execute(session: Session, action: PendingAction, lang: str, exclude_names: list[str] | None = None) -> Reply:
    """Run a confirmed action. Commits."""
    st = state_for(action.merchant_id)
    action.status = PendingStatus.DONE
    session.add(action)
    p = action.params
    audit.log(session, action.merchant_id, Actor.SHOPKEEPER, "voice_confirmed", pending_action_id=action.id,
              kind=action.kind.value)

    if action.kind in (PendingKind.ADD_UDHAAR, PendingKind.RECORD_PAYMENT):
        customer = session.get(Customer, p["customer_id"])
        adding = action.kind == PendingKind.ADD_UDHAAR
        now = now_ist()
        session.add(LedgerEntry(
            merchant_id=action.merchant_id, customer_id=customer.id,
            kind=EntryKind.UDHAAR if adding else EntryKind.PAYMENT, amount=p["amount"], entry_date=now.date(),
            source=EntrySource.VOICE, raw_text=p.get("transcript", ""), created_at=now,
        ))
        session.flush()
        balance = customer_status(session, customer.id).balance
        audit.log(session, action.merchant_id, Actor.SHOPKEEPER, "udhaar_added" if adding else "payment_recorded",
                  customer_id=customer.id, amount=p["amount"], balance_after=balance, source="VOICE")
        session.commit()
        _remember(st, customer)
        publish("khata.updated", customer_id=customer.id)
        card = {"type": "done", "customer_id": customer.id, "name": customer.display_name, "amount": balance,
                "label": "Ab baaki"}
        return say("add_done" if adding else "pay_done", lang, action.kind.value, card,
                   balance=group_inr(balance), **_n(customer))

    if action.kind == PendingKind.SEND_REMINDER:
        session.commit()
        outcome = request_reminder(session, action.merchant_id, p["customer_id"], force=p.get("force", False),
                                   schedule=p.get("schedule", False), requested_by=RequestedBy.VOICE)
        reply = _reminder_reply(session, outcome, lang)
        if outcome.status == "confirm_night":  # sent recently AND it is night: one more question
            params = {**p, "force": True, "schedule": True}
            return _pending(session, action.merchant_id, PendingKind.SEND_REMINDER, params, reply)
        if outcome.status == "scheduled":
            status = say("remind_scheduled_status", lang, IntentType.SEND_REMINDER.value)
            reply.card = {"type": "scheduled", "text": status.text}
        elif outcome.done:
            reply.card = {"type": "done", "customer_id": outcome.customer.id, "name": outcome.customer.display_name,
                          "text": reply.text}
        return reply

    # APPROVE_BATCH
    batch = session.get(ReminderBatch, p["batch_id"])
    session.commit()
    if batch is None:
        return say("expired", lang, IntentType.CONFIRM.value)
    view = batch_view(session, batch)
    excluded, names = _resolve_in(exclude_names or [], [i.customer for i in view.items], st)
    try:
        result = approve_batch(session, batch, [c.id for c in excluded])
    except BatchClosed:
        return say("expired", lang, IntentType.CONFIRM.value)
    if result.failed:
        if not result.sent and not result.scheduled:
            reply = say("batch_delivery_failed", lang, IntentType.CONFIRM.value)
        else:
            simulated = any(r.channel == ReminderChannel.SIMULATED for r in result.sent)
            key = "batch_partial_simulated" if simulated else "batch_partial"
            reply = say(key, lang, IntentType.CONFIRM.value, None, sent=len(result.sent),
                        scheduled=len(result.scheduled), failed=len(result.failed))
    elif result.scheduled:
        reply = say("batch_scheduled", lang, IntentType.CONFIRM.value, None, count=len(result.scheduled))
    elif result.sent:
        key = ("batch_done_simulated" if all(r.channel == ReminderChannel.SIMULATED for r in result.sent)
               else "batch_done")
        reply = say(key, lang, IntentType.CONFIRM.value, None, count=len(result.sent))
    else:
        reply = say("batch_skipped", lang, IntentType.CONFIRM.value)
    if names and lang != "ta-IN":
        native = [c.name_native or c.display_name for c in excluded]
        extra_text, extra_speak = copy.reply("batch_left_out", lang, names=", ".join(names),
                                             names_native=", ".join(native))
        reply.text, reply.speak = f"{reply.text} {extra_text}", f"{reply.speak} {extra_speak}"
    reply.card = {"type": "done", "text": reply.text, "count": result.count, "total": result.total}
    return reply


def answer_pending(session: Session, merchant_id: int, action_id: int | None, yes: bool, lang: str,
                   exclude_names: list[str] | None = None) -> Reply:
    """"Haan" / "Nahi" by voice or tap. Without an id, the latest waiting action."""
    action = session.get(PendingAction, action_id) if action_id else latest_pending(session, merchant_id)
    intent = IntentType.CONFIRM.value if yes else IntentType.CANCEL.value
    if action is None or action.merchant_id != merchant_id or action.status != PendingStatus.WAITING:
        if action_id:
            return say("expired", lang, intent)
        if yes:
            # The batch card was prepared by a tap: "haan, sab bhej do" approves it.
            batch = open_batch(session, merchant_id)
            if batch is not None:
                fake = PendingAction(merchant_id=merchant_id, kind=PendingKind.APPROVE_BATCH,
                                     params={"batch_id": batch.id}, expires_at=now_ist() + PENDING_TTL)
                session.add(fake)
                session.flush()
                return execute(session, fake, lang, exclude_names)
            return say("nothing_pending", lang, intent)
        state_for(merchant_id).waiting = None
        return say("cancelled", lang, intent)
    if _expired(session, action):
        return say("expired", lang, intent)
    if not yes:
        action.status = PendingStatus.CANCELLED
        session.add(action)
        audit.log(session, merchant_id, Actor.SHOPKEEPER, "voice_cancelled", pending_action_id=action.id,
                  kind=action.kind.value)
        session.commit()
        return say("cancelled", lang, intent)
    return execute(session, action, lang, exclude_names)


# ---------- One turn ----------


def _dispatch(session: Session, merchant_id: int, st: ConvState, intent: Intent, lang: str, transcript: str,
              customer: Customer | None = None) -> Reply:
    kind = intent.intent
    st.last_intent = kind.value
    if kind == IntentType.CONFIRM:
        return answer_pending(session, merchant_id, None, True, lang, intent.exclude_customer_names)
    if kind == IntentType.CANCEL:
        st.waiting = None
        return answer_pending(session, merchant_id, None, False, lang)
    if kind == IntentType.ASK_LOAN:
        return _ask_loan(session, merchant_id, lang, transcript)
    if kind == IntentType.PREPARE_BATCH:
        return _prepare_batch(session, merchant_id, lang)
    if kind == IntentType.ASK_SUMMARY:
        return _summary(session, merchant_id, intent.summary_type, lang)
    if kind in (IntentType.ASK_BALANCE, IntentType.ADD_UDHAAR, IntentType.RECORD_PAYMENT, IntentType.SEND_REMINDER):
        found = customer or _customer_for(session, merchant_id, st, intent, lang)
        if isinstance(found, Reply):
            return found
        if kind == IntentType.ASK_BALANCE:
            return _ask_balance(session, st, found, lang)
        if kind == IntentType.SEND_REMINDER:
            return _send_reminder(session, merchant_id, st, found, lang)
        return _entry_readback(session, merchant_id, st, intent, found, lang, transcript)
    return say("unknown", lang, IntentType.UNKNOWN.value)


def _fill_waiting(session: Session, merchant_id: int, st: ConvState, text: str, lang: str) -> Reply | None:
    """A short answer to the question the app just asked ("doodh wala", "300")."""
    w = st.waiting
    if w is None or now_ist() - w.created_at > WAITING_TTL:
        st.waiting = None
        return None
    rules = parse_rules(text)
    if rules.intent == IntentType.CANCEL:
        st.waiting = None
        return say("cancelled", lang, IntentType.CANCEL.value)
    if w.need == "amount":
        amount = parse_amount(text)
        if amount and rules.intent in (IntentType.UNKNOWN, w.intent.intent):
            st.waiting = None
            w.intent.amount = amount
            return _dispatch(session, merchant_id, st, w.intent, lang, text, session.get(Customer, w.customer_id))
        return None
    if rules.intent != IntentType.UNKNOWN:
        return None  # a new request, not an answer to "which one?"
    pool = [session.get(Customer, cid) for cid in w.options] if w.options else []
    hits = [c for c in pool if name_score(text, c) >= 70]
    if len(hits) != 1 and not w.options:
        customer, options = resolve_customer(session, merchant_id, text, st)
        hits = [customer] if customer else []
        if not hits and options:
            return _ask_which(session, st, w.intent, options, lang)
    if len(hits) == 1:
        st.waiting = None
        return _dispatch(session, merchant_id, st, w.intent, lang, text, hits[0])
    return None


def handle_text(session: Session, merchant_id: int, text: str, lang: str, source: str = "text") -> Reply:
    """One turn from words (typed, or the transcript of a recording)."""
    st = state_for(merchant_id)
    st.language = lang
    text = " ".join(text.split())[:300]
    audit.log(session, merchant_id, Actor.SHOPKEEPER, "voice_turn", transcript=text, source=source, language=lang)
    session.commit()
    if not text:
        return say("unknown", lang)

    filled = _fill_waiting(session, merchant_id, st, text, lang)
    if filled is not None:
        return filled

    customers = session.exec(select(Customer.display_name).where(Customer.merchant_id == merchant_id)).all()
    last = session.get(Customer, st.last_customer_id).display_name if st.last_customer_id else None
    waiting_for = None
    pending = latest_pending(session, merchant_id)
    if pending is not None:
        waiting_for = f"a yes or no to: {pending.readback_text}"
    intent = parse_intent(text, list(customers), last, waiting_for)
    audit.log(session, merchant_id, Actor.AI, "voice_intent", transcript=text,
              intent=intent.model_dump(mode="json"))
    session.commit()
    st.waiting = None
    return _dispatch(session, merchant_id, st, intent, lang, text)


def pick_customer(session: Session, merchant_id: int, customer_id: int, lang: str) -> Reply:
    """A tap on a "which one?" chip."""
    st = state_for(merchant_id)
    w = st.waiting
    customer = session.get(Customer, customer_id)
    if customer is None or customer.merchant_id != merchant_id:
        raise LookupError("customer not found")
    if w is None or w.need != "customer" or (w.options and customer_id not in w.options):
        return say("expired", lang)
    st.waiting = None
    audit.log(session, merchant_id, Actor.SHOPKEEPER, "voice_customer_picked", customer_id=customer_id)
    session.commit()
    return _dispatch(session, merchant_id, st, w.intent, lang, "", customer)


def conversation_language(merchant_id: int, default: str) -> str:
    return state_for(merchant_id).language or default
