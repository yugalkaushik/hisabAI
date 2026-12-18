"""Adding a customer by hand or from a voice turn ("Sagar ko 500 udhaar", Sagar not in the khata yet).

The name comes from what the shopkeeper said or typed. Mobile number, a first amount and the
WhatsApp opt-in are optional. A name in Devanagari keeps that spelling for speech (name_native)
and gets a Latin spelling for the screen (Sarvam transliteration, or simple built-in rules).
"""

import logging
import re

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlmodel import Session, select

from app.clock import now_ist
from app.config import settings
from app.events import publish
from app.models import Actor, Customer, EntryKind, EntrySource, LedgerEntry
from app.services import audit, sarvam_client
from app.services.sarvam_client import AIUnavailable

log = logging.getLogger(__name__)

MAX_AMOUNT = 1_00_000
MAX_NAME = 40
DEVANAGARI = re.compile(r"[\u0900-\u097F]")

# ---------- Devanagari to Latin (fallback when the AI is off) ----------

_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh",
    "ष": "sh", "स": "s", "ह": "h", "क़": "q", "ख़": "kh", "ग़": "g", "ज़": "z", "ड़": "r", "ढ़": "rh", "फ़": "f",
}
_NUKTA = {"क": "q", "ख": "kh", "ग": "g", "ज": "z", "ड": "r", "ढ": "rh", "फ": "f"}
_VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o",
           "औ": "au", "ऋ": "ri"}
_MATRAS = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ृ": "ri"}
_SIGNS = {"ं": "n", "ँ": "n", "ः": "h"}
_VIRAMA, _NUKTA_SIGN = "्", "़"


def _word_to_latin(word: str) -> str:
    out: list[str] = []
    pending_a = False  # a consonant waiting for its vowel
    i = 0
    while i < len(word):
        ch = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else ""
        if ch in _CONSONANTS:
            if pending_a:
                out.append("a")
            if nxt == _NUKTA_SIGN and ch in _NUKTA:
                out.append(_NUKTA[ch])
                i += 1
            else:
                out.append(_CONSONANTS[ch])
            pending_a = True
        elif ch in _MATRAS:
            out.append(_MATRAS[ch])
            pending_a = False
        elif ch == _VIRAMA:
            pending_a = False
        elif ch in _VOWELS:
            if pending_a:
                out.append("a")
            out.append(_VOWELS[ch])
            pending_a = False
        elif ch in _SIGNS:
            if pending_a:
                out.append("a")
            out.append(_SIGNS[ch])
            pending_a = False
        else:
            if pending_a:
                out.append("a")
            out.append(ch)
            pending_a = False
        i += 1
    return "".join(out)  # a final inherent "a" is dropped: सागर -> sagar


def rules_to_latin(text: str) -> str:
    return " ".join(_word_to_latin(w) for w in text.split())


def to_latin(text: str) -> str:
    """Latin spelling of a name for the screen, title-cased. Text already in Latin is kept."""
    text = " ".join(text.split())
    if not DEVANAGARI.search(text):
        return text
    latin = ""
    if settings.ai_live:
        try:
            latin = sarvam_client.transliterate(text, "hi-IN", "en-IN")
        except AIUnavailable as exc:
            log.info("transliteration fell back to rules: %s", exc)
    if not latin or DEVANAGARI.search(latin):
        latin = rules_to_latin(text)
    return " ".join(w[:1].upper() + w[1:] for w in latin.split())


# ---------- Creating the customer ----------


def normalize_phone(value: str) -> str:
    """Indian mobile number as +91XXXXXXXXXX. Raises ValueError for anything else."""
    digits = re.sub(r"\D", "", value)
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] not in "6789":
        raise ValueError("10 digit ka mobile number daaliye")
    return "+91" + digits


class NewCustomer(BaseModel):
    name: str = Field(min_length=1, max_length=MAX_NAME)
    name_native: str = Field(default="", max_length=MAX_NAME)  # as spoken, in Devanagari
    phone: str = ""
    amount: int | None = Field(default=None, ge=1, le=MAX_AMOUNT)
    kind: EntryKind = EntryKind.UDHAAR
    whatsapp_opt_in: bool = False
    source: EntrySource = EntrySource.MANUAL

    @field_validator("name", "name_native", mode="before")
    @classmethod
    def _clean(cls, v: object) -> str:
        return " ".join(str(v or "").split())

    @field_validator("phone", mode="before")
    @classmethod
    def _phone(cls, v: object) -> str:
        v = str(v or "").strip()
        return normalize_phone(v) if v else ""

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, v: object) -> object:
        if v in (None, ""):
            return None
        if isinstance(v, str):
            v = v.replace(",", "").replace("₹", "").strip()
        return v

    @field_validator("kind")
    @classmethod
    def _kind(cls, v: EntryKind) -> EntryKind:
        if v not in (EntryKind.UDHAAR, EntryKind.PAYMENT):
            raise ValueError("Udhaar ya jama")
        return v

    @field_validator("source")
    @classmethod
    def _source(cls, v: EntrySource) -> EntrySource:
        if v not in (EntrySource.MANUAL, EntrySource.VOICE):
            raise ValueError("voice or manual")
        return v

    @model_validator(mode="after")
    def _opt_in_needs_phone(self) -> "NewCustomer":
        if self.whatsapp_opt_in and not self.phone:
            raise ValueError("WhatsApp reminder ke liye mobile number chahiye")
        return self


class DuplicateCustomer(Exception):
    def __init__(self, customer: Customer):
        super().__init__(customer.display_name)
        self.customer = customer


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def find_same_name(session: Session, merchant_id: int, names: list[str]) -> Customer | None:
    wanted = {_norm(n) for n in names if n}
    for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id)):
        if wanted & {_norm(c.display_name), _norm(c.name_latin or ""), _norm(c.name_native or "")}:
            return c
    return None


def create_customer(session: Session, merchant_id: int, data: NewCustomer) -> tuple[Customer, LedgerEntry | None]:
    """Add the customer and, if given, their first entry. Commits. Raises DuplicateCustomer."""
    typed = data.name
    native = data.name_native if DEVANAGARI.search(data.name_native) else ""
    if DEVANAGARI.search(typed):
        native, display = typed, to_latin(typed)
    else:
        display = typed[:1].upper() + typed[1:]
    same = find_same_name(session, merchant_id, [display, typed, native])
    if same is not None:
        raise DuplicateCustomer(same)

    now = now_ist()
    customer = Customer(
        merchant_id=merchant_id, display_name=display, name_latin=display.title(), name_native=native,
        greeting_name=f"{display.split()[0].title()} ji", aliases=[], phone=data.phone, language="hi-IN",
        whatsapp_opt_in=data.whatsapp_opt_in, opt_in_at=now if data.whatsapp_opt_in else None, created_at=now,
    )
    session.add(customer)
    session.flush()
    audit.log(session, merchant_id, Actor.SHOPKEEPER, "customer_created", customer_id=customer.id,
              name=display, source=data.source.value, has_phone=bool(data.phone), opt_in=data.whatsapp_opt_in)

    entry = None
    if data.amount:
        entry = LedgerEntry(merchant_id=merchant_id, customer_id=customer.id, kind=data.kind, amount=data.amount,
                            entry_date=now.date(), source=data.source, raw_text=typed, created_at=now)
        session.add(entry)
        session.flush()
        audit.log(session, merchant_id, Actor.SHOPKEEPER, "entry_added", customer_id=customer.id,
                  entry_id=entry.id, kind=data.kind.value, amount=data.amount, source=data.source.value)
    session.commit()
    session.refresh(customer)
    publish("customer.created", customer_id=customer.id, name=customer.display_name)
    publish("khata.updated", customer_id=customer.id)
    return customer, entry
