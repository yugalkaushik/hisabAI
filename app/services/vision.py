"""Photo scans: khata pages and supplier bills (system design 7.1 and 7.2, rules R6 and R8).

Flow: the photo is fixed (rotation, size) and stored, Sarvam Document AI reads it, the FAST
chat model turns the text into rows, and the shopkeeper confirms an editable table. Nothing is
written to the khata before that confirmation (R6). If the AI is off, slow or wrong, the
recorded result for the sample page or bill is used and the screen shows a "Fixtures" badge.
"""

import hashlib
import io
import json
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field, ValidationError, field_validator
from rapidfuzz import fuzz
from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.clock import now_ist
from app.config import ROOT_DIR, settings
from app.events import publish
from app.models import (
    Actor,
    AuditEvent,
    Customer,
    EntryKind,
    EntrySource,
    EntryStatus,
    LedgerEntry,
    Payable,
    ReviewKind,
    ReviewStatus,
    ReviewTask,
    Scan,
    ScanKind,
    ScanStatus,
    Supplier,
)
from app.money import format_inr
from app.services import audit, sarvam_client
from app.services.sarvam_client import AIUnavailable
from app.services.voice import name_score

log = logging.getLogger("hisabai.vision")

UPLOAD_DIR = ROOT_DIR / "uploads" / "scans"
FIXTURES_PATH = ROOT_DIR / "fixtures" / "demo_ai_results.json"

MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_SIDE = 2000
JPEG_QUALITY = 85
MAX_ROWS = 40

REVIEW_CONFIDENCE = 0.8  # R8
REVIEW_AMOUNT = 10_000  # R8
MAX_AMOUNT = 1_00_000
MATCH_SCORE = 85  # system design 7.1
ASK_SCORE = 60
DEFAULT_DUE_DAYS = 15  # system design 7.2
MAX_PAST_DAYS = 60  # older dates on a page are treated as misreads
LOW_CONFIDENCE = 0.5  # given to every row when the written page total does not add up
LLM_TIMEOUT_SECONDS = 8


class BadImage(Exception):
    """The upload is not a photo we can read."""


class ScanClosed(Exception):
    """The scan was already saved or discarded."""


class DuplicateBill(Exception):
    """This supplier's bill number is already saved."""


# ---------- Image ----------


def prepare_image(raw: bytes) -> tuple[bytes, str]:
    """Fix EXIF rotation, scale the longest side to 2000 px, re-encode as JPEG.

    Returns (jpeg bytes, sha256 of the upload). The hash of the upload is the cache key, so the
    same photo uploaded again gets the stored result at once.
    """
    if not raw:
        raise BadImage("empty file")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise BadImage("file too large")
    sha = hashlib.sha256(raw).hexdigest()
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            img = img.convert("RGB")
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise BadImage("not an image") from exc
    return out.getvalue(), sha


# ---------- AI results ----------

Kind = Literal["UDHAAR", "PAYMENT", "UNCLEAR"]


def _clean_text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _to_int(value: Any) -> int | None:
    """Read a rupee amount the model may send as 150, "150", "1,600" or "₹1,600"."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return abs(int(value))
    digits = re.sub(r"[^\d]", "", str(value))
    return int(digits) if digits else None


def _confidence(value: Any) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return 0.5


def _iso_date(value: Any) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


class KhataRow(BaseModel):
    name: str
    name_latin: str = ""
    amount: int = 0
    kind: Kind = "UNCLEAR"
    date: str | None = None
    raw: str = ""
    confidence: float = 0.5

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v: Any) -> str:
        return _clean_text(v, 60)

    @field_validator("name_latin", "raw", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str:
        return _clean_text(v, 80)

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, v: Any) -> int:
        return _to_int(v) or 0

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, v: Any) -> str:
        v = str(v or "").upper()
        return v if v in ("UDHAAR", "PAYMENT") else "UNCLEAR"

    @field_validator("date", mode="before")
    @classmethod
    def _date(cls, v: Any) -> str | None:
        return _iso_date(v)

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence(cls, v: Any) -> float:
        return _confidence(v)


class KhataResult(BaseModel):
    rows: list[KhataRow] = Field(min_length=1)
    page_total: int | None = None

    @field_validator("rows", mode="before")
    @classmethod
    def _rows(cls, v: Any) -> list:
        rows = [r for r in (v or []) if isinstance(r, dict) and _clean_text(r.get("name"), 60)]
        return rows[:MAX_ROWS]

    @field_validator("page_total", mode="before")
    @classmethod
    def _total(cls, v: Any) -> int | None:
        return _to_int(v) or None


class BillItem(BaseModel):
    name: str = ""
    qty: str | None = None
    amount: int | None = None

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v: Any) -> str:
        return _clean_text(v, 60)

    @field_validator("qty", mode="before")
    @classmethod
    def _qty(cls, v: Any) -> str | None:
        return _clean_text(v, 30) or None

    @field_validator("amount", mode="before")
    @classmethod
    def _amount(cls, v: Any) -> int | None:
        return _to_int(v)


class BillResult(BaseModel):
    supplier_name: str = Field(min_length=1)
    supplier_gstin: str | None = None
    bill_number: str | None = None
    bill_date: str | None = None
    total_amount: int | None = None
    due_date: str | None = None
    payment_terms_days: int | None = None
    items: list[BillItem] = Field(default_factory=list)
    confidence: float = 0.5

    @field_validator("supplier_name", mode="before")
    @classmethod
    def _supplier(cls, v: Any) -> str:
        return _clean_text(v, 80)

    @field_validator("supplier_gstin", "bill_number", mode="before")
    @classmethod
    def _short(cls, v: Any) -> str | None:
        return _clean_text(v, 30) or None

    @field_validator("bill_date", "due_date", mode="before")
    @classmethod
    def _dates(cls, v: Any) -> str | None:
        return _iso_date(v)

    @field_validator("total_amount", mode="before")
    @classmethod
    def _total(cls, v: Any) -> int | None:
        return _to_int(v) or None

    @field_validator("payment_terms_days", mode="before")
    @classmethod
    def _terms(cls, v: Any) -> int | None:
        n = _to_int(v)
        return n if n and n <= 180 else None

    @field_validator("items", mode="before")
    @classmethod
    def _items(cls, v: Any) -> list:
        return [i for i in (v or []) if isinstance(i, dict)][:MAX_ROWS]

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence(cls, v: Any) -> float:
        return _confidence(v)


# JSON schemas for the FAST model (system design 8.2 and 8.3). name_latin and payment_terms_days
# are extra: the app needs a Latin name for new customers, and the due date is worked out in code.
KHATA_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "rows": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "name_latin": {"type": "string"},
                "amount": {"type": "integer"},
                "kind": {"type": "string", "enum": ["UDHAAR", "PAYMENT", "UNCLEAR"]},
                "date": {"type": ["string", "null"], "description": "YYYY-MM-DD if written"},
                "raw": {"type": "string"},
                "confidence": {"type": "number"},
            },
            "required": ["name", "name_latin", "amount", "kind", "date", "raw", "confidence"],
            "additionalProperties": False,
        }},
        "page_total": {"type": ["integer", "null"]},
    },
    "required": ["rows", "page_total"],
    "additionalProperties": False,
}

BILL_SCHEMA: dict = {
    "type": "object",
    "properties": {
        "supplier_name": {"type": "string"},
        "supplier_gstin": {"type": ["string", "null"]},
        "bill_number": {"type": ["string", "null"]},
        "bill_date": {"type": ["string", "null"], "description": "YYYY-MM-DD"},
        "total_amount": {"type": "integer"},
        "due_date": {"type": ["string", "null"], "description": "YYYY-MM-DD, only if a date is written"},
        "payment_terms_days": {"type": ["integer", "null"], "description": "N if the bill says pay within N days"},
        "items": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "qty": {"type": ["string", "null"]},
                "amount": {"type": ["integer", "null"]},
            },
            "required": ["name", "qty", "amount"],
            "additionalProperties": False,
        }},
        "confidence": {"type": "number"},
    },
    "required": ["supplier_name", "supplier_gstin", "bill_number", "bill_date", "total_amount", "due_date",
                 "payment_terms_days", "items", "confidence"],
    "additionalProperties": False,
}


def khata_prompt(year: int, names: list[str]) -> str:
    known = ", ".join(names[:60]) or "none"
    return f"""You read the OCR text of one handwritten khata (credit notebook) page from an Indian kirana shop and return its lines as JSON.

Rules:
- One row per customer entry (an entry may take one line or several). Skip the date heading, page totals and crossed-out lines.
- name: the name exactly as written, in the same script. Do not correct, translate or complete it. Nicknames like "Pappu", "doodh wala" or "2nd floor" are names.
- name_latin: the same name in Latin letters as a shopkeeper would type it, for example "पप्पू चाय" becomes "Pappu chai".
- amount: the rupee number on that line, as an integer. If there is no number, use 0.
- kind: PAYMENT when the line says jama, mila, जमा, मिला, received or paid, or has a minus sign. UDHAAR when it says baaki, udhaar, बाकी, उधार or only has a number. UNCLEAR if you cannot tell.
- Some pages write one customer over several lines, like "Laeba F / Amount - 10,000 / Paid - 3000 / Udhar - 7000". Then return two rows with that name: UDHAAR for the Amount (10000) and PAYMENT for the Paid part (3000). The last "Udhar" or "Baaki" line is what is left; it is not a row. Put all the lines of that customer in raw.
- date: YYYY-MM-DD if a date is written on the page or the line, else null. Dates are day first and the year is {year} unless written (18/12 means {year}-12-18).
- raw: the line as written.
- confidence: 0 to 1, how sure you are of the name and the amount. Use less than 0.8 for messy, overwritten or unclear writing.
- page_total: the total written on the page, or null. Never add numbers up yourself.

Customers this shop already has (only to help you read the handwriting, still return what is written): {known}"""


def bill_prompt(year: int) -> str:
    return f"""You read the OCR text of one supplier bill given to an Indian kirana shop and return it as JSON.

Rules:
- supplier_name: the seller's business name as printed, in normal capitalisation ("GUPTA NAMKEEN BHANDAR" becomes "Gupta Namkeen Bhandar").
- supplier_gstin, bill_number: as printed, or null.
- bill_date: YYYY-MM-DD, or null. Dates are day first; the year is {year} unless written.
- total_amount: the bill total as written, as an integer. Never add the items up yourself.
- due_date: YYYY-MM-DD only if a due date is written, else null.
- payment_terms_days: N if the bill says "payment within N days" or similar, else null.
- items: each line item. name: the item as written ("Namkeen (20 pkt)"). qty: the quantity text inside the name ("20 pkt"), or null. amount: the rupee amount at the end of that line, as an integer.
- confidence: 0 to 1, how sure you are of the supplier name and the total."""


@dataclass
class Extraction:
    data: dict[str, Any]
    ocr_text: str = ""
    job_id: str | None = None
    used_fixture: bool = False
    error: str | None = None
    seconds: float = 0.0


def _with_today(value: Any, today: str) -> Any:
    if value == "TODAY":
        return today
    if isinstance(value, dict):
        return {k: _with_today(v, today) for k, v in value.items()}
    if isinstance(value, list):
        return [_with_today(v, today) for v in value]
    return value


def load_fixture(kind: ScanKind, sha: str = "") -> dict[str, Any]:
    """The recorded result for this image hash, else the sample khata page or bill."""
    data = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    key = "khata" if kind == ScanKind.KHATA else "bill"
    by_hash = (data.get("images") or {}).get(sha)
    result = by_hash.get(key) if isinstance(by_hash, dict) and key in by_hash else data[key]
    return _with_today(result, now_ist().date().isoformat())


def _validate(kind: ScanKind, data: dict[str, Any]) -> dict[str, Any]:
    model = KhataResult if kind == ScanKind.KHATA else BillResult
    return model.model_validate(data).model_dump()


def _from_extract(kind: ScanKind, data: dict[str, Any]) -> dict[str, Any]:
    """Document AI Extract may wrap each field as {"value": ...}. Unwrap it."""
    def unwrap(v: Any) -> Any:
        if isinstance(v, dict) and set(v) <= {"value", "confidence", "sources"} and "value" in v:
            return unwrap(v["value"])
        if isinstance(v, dict):
            return {k: unwrap(x) for k, x in v.items()}
        if isinstance(v, list):
            return [unwrap(x) for x in v]
        return v
    return unwrap(data)


def _ai_extract(kind: ScanKind, image: bytes, names: list[str]) -> tuple[dict, str, str | None]:
    deadline = time.monotonic() + settings.SCAN_TIMEOUT_SECONDS
    schema = KHATA_SCHEMA if kind == ScanKind.KHATA else BILL_SCHEMA
    if settings.SCAN_PIPELINE == "extract":
        data, job_id = sarvam_client.extract_document(image, "scan.jpg", "image/jpeg", schema, deadline)
        return _from_extract(kind, data), "", job_id

    # SCAN_TIMEOUT_SECONDS bounds the Document AI job (system design 7.1); the rows step has its own limit.
    content = "handwritten" if kind == ScanKind.KHATA else "mixed"
    text, job_id = sarvam_client.parse_document(image, "scan.jpg", "image/jpeg", deadline, content_type=content)
    year = now_ist().year
    system = khata_prompt(year, names) if kind == ScanKind.KHATA else bill_prompt(year)
    messages = [{"role": "system", "content": system}, {"role": "user", "content": text[:6000]}]
    name = "khata_rows" if kind == ScanKind.KHATA else "supplier_bill"
    data = sarvam_client.chat_json(messages, schema, name, max_tokens=1500, timeout=LLM_TIMEOUT_SECONDS)
    return data, text, job_id


class ScanUnreadable(Exception):
    """The photo could not be read and sample results are off (SAMPLE_DATA=false)."""


def extract(kind: ScanKind, image: bytes, sha: str, names: list[str]) -> Extraction:
    """Read a photo. With SAMPLE_DATA on, any AI problem gives the sample result (used_fixture=True).
    With it off, raises ScanUnreadable: made-up rows are never shown for a real photo."""
    started = time.perf_counter()
    if not settings.ai_live:
        if not settings.SAMPLE_DATA:
            raise ScanUnreadable("AI is off (no Sarvam key, or DEMO_MODE=true)")
        time.sleep(settings.SCAN_DEMO_DELAY_SECONDS)
        return Extraction(_validate(kind, load_fixture(kind, sha)), used_fixture=True,
                          seconds=time.perf_counter() - started)
    try:
        data, text, job_id = _ai_extract(kind, image, names)
        return Extraction(_validate(kind, data), ocr_text=text, job_id=job_id,
                          seconds=time.perf_counter() - started)
    except (AIUnavailable, ValidationError, ValueError, TypeError) as exc:
        if not settings.SAMPLE_DATA:
            log.warning("scan could not be read: %r", exc)
            raise ScanUnreadable(str(exc)[:300]) from exc
        log.warning("scan fell back to fixture: %r", exc)
        return Extraction(_validate(kind, load_fixture(kind, sha)), used_fixture=True,
                          error=str(exc)[:300], seconds=time.perf_counter() - started)


# ---------- Khata table ----------

REASONS = {
    "unclear": "Likhaai saaf nahi",
    "big": "Amount bahut bada hai",
    "no_amount": "Amount nahi mila",
    "two_names": "Is naam ke do customer hain",
    "which_name": "Naam pakka nahi",
    "kind": "Udhaar ya jama?",
    "sum": "Amount, paid aur baaki ka hisaab nahi mil raha",
}


@dataclass
class NameOption:
    customer_id: int
    label: str
    score: float


@dataclass
class TableRow:
    index: int
    name: str
    name_latin: str
    raw: str
    kind: str  # UDHAAR, PAYMENT or UNCLEAR as read
    amount: int
    entry_date: date
    confidence: float
    customer_id: int | None  # the suggested customer, None when the shopkeeper must choose or it is new
    options: list[NameOption]  # customers to offer first
    new: bool  # no customer fits: suggest a new one
    reasons: list[str] = field(default_factory=list)
    name_flag: bool = False
    amount_flag: bool = False
    kind_flag: bool = False

    @property
    def review(self) -> bool:
        return bool(self.reasons)

    @property
    def new_name(self) -> str:
        """Name to suggest for a new customer, in Latin letters when the AI gave one."""
        return self.name_latin or self.name


@dataclass
class KhataTable:
    rows: list[TableRow]
    page_total: int | None
    total_mismatch: bool

    @property
    def review_count(self) -> int:
        return sum(1 for r in self.rows if r.review)


def _norm(text: str) -> str:
    return " ".join(re.sub(r"[^\w\s\u0900-\u097F\u0B80-\u0BFF]", " ", (text or "").lower()).split())


def _exact(names: list[str], customer: Customer) -> bool:
    own = {_norm(n) for n in (customer.display_name, customer.name_latin, customer.name_native, *customer.aliases) if n}
    return any(_norm(n) in own for n in names if n)


# Words of respect that say nothing about who the customer is ("Golu bhai" is not "Arif bhai").
HONORIFICS = {
    "ji", "bhai", "bhaiya", "bhaiyya", "didi", "di", "aunty", "auntie", "uncle", "sahab", "saab", "madam",
    "जी", "भाई", "भैया", "दीदी", "आंटी", "अंकल", "साहब",
}


def _strip_honorifics(name: str) -> str:
    words = _norm(name).split()
    kept = [w for w in words if w not in HONORIFICS]
    return " ".join(kept) if kept else " ".join(words)


def match_name(names: list[str], customers: list[Customer]) -> tuple[Customer | None, list[NameOption], str]:
    """Match a written name to the shop's customers (system design 7.1).

    Returns (customer, options, verdict) where verdict is "match", "two_names" (fits more than
    one customer, R8), "which_name" (60 to 85: ask) or "new" (below 60).
    """
    written = [_strip_honorifics(n) for n in names if n and n.strip()]
    if not written:
        return None, [], "new"
    scored = sorted(
        ((max(name_score(n, c) for n in written), c) for c in customers),
        key=lambda x: (-x[0], x[1].id),
    )
    options = [NameOption(c.id, c.display_name, s) for s, c in scored if s >= ASK_SCORE][:4]
    strong = [c for s, c in scored if s >= MATCH_SCORE]
    if len(strong) == 1:
        return strong[0], options[:1], "match"
    if len(strong) > 1:
        exact = [c for c in strong if _exact(names, c)]
        if len(exact) == 1:
            return exact[0], [o for o in options if o.customer_id == exact[0].id], "match"
        return None, [o for o in options if o.score >= MATCH_SCORE], "two_names"
    if options:
        return None, options[:3], "which_name"
    return None, [], "new"


def _entry_date(value: str | None, today: date) -> date:
    d = date.fromisoformat(value) if value else None
    if d is None or d > today or d < today - timedelta(days=MAX_PAST_DAYS):
        return today
    return d


_NUMBER = r"[-:=]?\s*(?:rs\.?|₹|रु\.?)?\s*([\d,]+)"
_LABELS = {
    "amount": r"amount|amt|total|kul|saman|samaan|maal|bill|कुल|सामान|रकम",
    "paid": r"paid|jama|diya|diye|mila|mile|received|recd|जमा|मिला|मिले|दिया|दिए",
    "left": r"udhaar|udhar|udhari|baaki|baki|bakaya|balance|bal|उधार|बाकी|बकाया",
}


def _labelled(raw: str) -> dict[str, int]:
    """Amounts written with a label on one customer's line(s): {"amount": 10000, "paid": 3000, "left": 7000}."""
    found: dict[str, int] = {}
    for key, words in _LABELS.items():
        m = re.search(rf"(?<![\w\u0900-\u097F])(?:{words})(?![\w\u0900-\u097F])\s*" + _NUMBER, raw, flags=re.IGNORECASE)
        if m:
            value = _to_int(m.group(1))
            if value:
                found[key] = value
    return found


def _structured(raw: str) -> tuple[list[tuple[str, int]], bool] | None:
    """Rows decided by Python from labelled amounts, with "sums disagree", or None to keep the AI's reading.

    "Amount - 10,000 Paid - 3000 Udhar - 7000" gives UDHAAR 10000 and PAYMENT 3000 (the udhar line is
    what is left, a check, not a row)."""
    found = _labelled(raw)
    amount, paid, left = found.get("amount"), found.get("paid"), found.get("left")
    numbers = len(re.findall(r"\d[\d,]*", raw))
    if amount and paid:
        return [("UDHAAR", amount), ("PAYMENT", paid)], left is not None and amount - paid != left
    if paid and not amount and not left and numbers == 1:
        return [("PAYMENT", paid)], False
    if (amount or left) and not paid and numbers == 1:
        return [("UDHAAR", amount or left)], False
    return None


def _same_name(a: KhataRow, b: KhataRow) -> bool:
    return _norm(a.name) == _norm(b.name) and bool(a.name.strip())


def split_labelled(rows: list[KhataRow]) -> list[tuple[KhataRow, bool]]:
    """Fix the AI's kind and amount where the page labels them. Consecutive rows with the same name are
    one customer's entry written over several lines, and are read together."""
    out: list[tuple[KhataRow, bool]] = []
    i = 0
    while i < len(rows):
        j = i
        while j + 1 < len(rows) and _same_name(rows[j + 1], rows[i]):
            j += 1
        if j > i:
            block = rows[i:j + 1]
            raw = " ".join(r.raw for r in block)
            decided = _structured(raw)
            if decided is not None and len(decided[0]) == 2:
                parts, disagree = decided
                first = block[0].model_copy(update={"raw": raw, "confidence": min(r.confidence for r in block)})
                out += [(first.model_copy(update={"kind": k, "amount": a}), disagree) for k, a in parts]
                i = j + 1
                continue
        row = rows[i]
        decided = _structured(row.raw)
        if decided is None:
            out.append((row, False))
        else:
            parts, disagree = decided
            out += [(row.model_copy(update={"kind": k, "amount": a}), disagree) for k, a in parts]
        i += 1
    return out


def khata_table(session: Session, scan: Scan) -> KhataTable:
    """The editable table for a read khata page, with R8 review flags. Pure: writes nothing."""
    result = KhataResult.model_validate(scan.extracted_json or {})
    today = now_ist().date()
    customers = list(session.exec(select(Customer).where(Customer.merchant_id == scan.merchant_id)))
    lines = split_labelled(result.rows)

    signed = sum(r.amount if r.kind != "PAYMENT" else -r.amount for r, _ in lines)
    plain = sum(r.amount for r, _ in lines)
    mismatch = result.page_total is not None and result.page_total not in (signed, plain)

    rows: list[TableRow] = []
    for i, (r, sums_disagree) in enumerate(lines):
        customer, options, verdict = match_name([r.name, r.name_latin], customers)
        confidence = min(r.confidence, LOW_CONFIDENCE) if mismatch else r.confidence
        row = TableRow(
            index=i, name=r.name, name_latin=r.name_latin, raw=r.raw, kind=r.kind, amount=r.amount,
            entry_date=_entry_date(r.date, today), confidence=confidence,
            customer_id=customer.id if customer else None, options=options, new=verdict == "new",
        )
        if confidence < REVIEW_CONFIDENCE:
            row.reasons.append(REASONS["unclear"])
            row.name_flag = row.amount_flag = True
        if r.amount <= 0:
            row.reasons.append(REASONS["no_amount"])
            row.amount_flag = True
        elif r.amount > REVIEW_AMOUNT:
            row.reasons.append(REASONS["big"])
            row.amount_flag = True
        if verdict in ("two_names", "which_name"):
            row.reasons.append(REASONS[verdict])
            row.name_flag = True
        if r.kind == "UNCLEAR":
            row.reasons.append(REASONS["kind"])
            row.kind_flag = True
        if sums_disagree:
            row.reasons.append(REASONS["sum"])
            row.amount_flag = row.kind_flag = True
        rows.append(row)
    return KhataTable(rows, result.page_total, mismatch)


# ---------- Bill card ----------


@dataclass
class BillView:
    supplier_name: str
    supplier_id: int | None  # an existing supplier that matches
    gstin: str | None
    bill_number: str | None
    bill_date: date
    amount: int
    due_date: date
    due_assumed: bool
    items: list[BillItem]
    items_total: int | None
    reasons: list[str] = field(default_factory=list)
    supplier_flag: bool = False
    amount_flag: bool = False
    date_flag: bool = False
    duplicate: bool = False


def _supplier_score(a: str, b: str) -> float:
    return fuzz.token_set_ratio(_norm(a), _norm(b))


def find_supplier(session: Session, merchant_id: int, name: str) -> Supplier | None:
    best: tuple[float, Supplier] | None = None
    for s in session.exec(select(Supplier).where(Supplier.merchant_id == merchant_id)):
        score = _supplier_score(name, s.name)
        if score >= MATCH_SCORE and (best is None or score > best[0]):
            best = (score, s)
    return best[1] if best else None


def _is_duplicate(session: Session, merchant_id: int, supplier: Supplier | None, bill_number: str | None) -> bool:
    if supplier is None or not bill_number:
        return False
    return session.exec(
        select(Payable).where(
            Payable.merchant_id == merchant_id, Payable.supplier_id == supplier.id,
            Payable.bill_number == bill_number,
        )
    ).first() is not None


def due_date_for(bill_date: date, due: str | None, terms_days: int | None) -> tuple[date, bool]:
    """(due date, assumed). Written due date, else bill date + written terms, else + 15 days (assumed)."""
    written = date.fromisoformat(due) if due else None
    if written and written >= bill_date:
        return written, False
    if terms_days:
        return bill_date + timedelta(days=terms_days), False
    return bill_date + timedelta(days=DEFAULT_DUE_DAYS), True


def bill_view(session: Session, scan: Scan) -> BillView:
    result = BillResult.model_validate(scan.extracted_json or {})
    today = now_ist().date()
    bill_date = date.fromisoformat(result.bill_date) if result.bill_date else None
    date_flag = bill_date is None or bill_date > today or bill_date < today - timedelta(days=365)
    if date_flag:
        bill_date = today
    due, assumed = due_date_for(bill_date, result.due_date, result.payment_terms_days)
    supplier = find_supplier(session, scan.merchant_id, result.supplier_name)
    priced = [i.amount for i in result.items if i.amount]
    items_total = sum(priced) if priced else None

    view = BillView(
        supplier_name=supplier.name if supplier else result.supplier_name,
        supplier_id=supplier.id if supplier else None,
        gstin=result.supplier_gstin, bill_number=result.bill_number, bill_date=bill_date,
        amount=result.total_amount or 0, due_date=due, due_assumed=assumed, items=result.items,
        items_total=items_total, date_flag=date_flag,
        duplicate=_is_duplicate(session, scan.merchant_id, supplier, result.bill_number),
    )
    if result.confidence < REVIEW_CONFIDENCE:
        view.reasons.append(REASONS["unclear"])
        view.supplier_flag = view.amount_flag = True
    if not view.amount:
        view.reasons.append("Total nahi mila")
        view.amount_flag = True
    elif items_total is not None and items_total != view.amount:
        view.reasons.append(f"Items ka jod {format_inr(items_total)} hai, total {format_inr(view.amount)} likha hai")
        view.amount_flag = True
    if date_flag:
        view.reasons.append("Bill ki date nahi mili, aaj ki date li")
    return view


# ---------- Starting and running a scan ----------


def _review_task(session: Session, scan: Scan, table: KhataTable) -> None:
    n = table.review_count
    if not n:
        return
    lines = "1 line" if n == 1 else f"{n} lines"
    session.add(ReviewTask(
        merchant_id=scan.merchant_id, kind=ReviewKind.ENTRY_CONFIRM,
        question_text=f"Khata photo ki {lines} par AI ko shak hai. Check karke save karein.",
        options=[], payload={"scan_id": scan.id, "rows": [r.index for r in table.rows if r.review]},
    ))


def _close_review_tasks(session: Session, scan: Scan, answer: str) -> None:
    for task in session.exec(
        select(ReviewTask).where(
            ReviewTask.merchant_id == scan.merchant_id, ReviewTask.kind == ReviewKind.ENTRY_CONFIRM,
            ReviewTask.status == ReviewStatus.OPEN,
        )
    ):
        if task.payload.get("scan_id") == scan.id:
            task.status = ReviewStatus.ANSWERED
            task.answer = answer
            session.add(task)


def _mark_ready(session: Session, scan: Scan) -> None:
    scan.status = ScanStatus.READY
    session.add(scan)
    session.flush()
    if scan.kind == ScanKind.KHATA:
        _review_task(session, scan, khata_table(session, scan))


def start_scan(session: Session, merchant_id: int, kind: ScanKind, raw: bytes) -> tuple[Scan, bool]:
    """Store the photo and create the scan. Returns (scan, needs_reading).

    A photo with the same hash that was read before is reused at once (instant re-demo).
    """
    image, sha = prepare_image(raw)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    path = UPLOAD_DIR / f"{sha[:24]}.jpg"
    if not path.exists():
        path.write_bytes(image)

    earlier = session.exec(
        select(Scan).where(
            Scan.merchant_id == merchant_id, Scan.kind == kind, Scan.image_sha256 == sha,
            Scan.extracted_json.is_not(None),
        ).order_by(Scan.id.desc())
    ).first()
    scan = Scan(merchant_id=merchant_id, kind=kind, image_path=str(path), image_sha256=sha,
                status=ScanStatus.PROCESSING)
    if earlier is not None:
        scan.extracted_json = earlier.extracted_json
        scan.ocr_text = earlier.ocr_text
        scan.used_fixture = earlier.used_fixture
        scan.doc_job_id = earlier.doc_job_id
    session.add(scan)
    session.flush()
    if earlier is not None:
        _mark_ready(session, scan)
        audit.log(session, merchant_id, Actor.AI, "scan_reused", scan_id=scan.id, from_scan_id=earlier.id)
    audit.log(session, merchant_id, Actor.SHOPKEEPER, "scan_uploaded", scan_id=scan.id, kind=kind.value)
    session.commit()
    session.refresh(scan)
    if earlier is not None:
        publish("scan.ready", scan_id=scan.id, kind=kind.value)
    return scan, earlier is None


def run_scan(engine: Engine, scan_id: int) -> None:
    """Background task: read the photo and save the result. Never leaves a scan PROCESSING."""
    with Session(engine) as session:
        scan = session.get(Scan, scan_id)
        if scan is None or scan.status != ScanStatus.PROCESSING:
            return
        try:
            image = Path(scan.image_path).read_bytes()
            names = [c.display_name for c in session.exec(select(Customer).where(Customer.merchant_id == scan.merchant_id))]
            result = extract(scan.kind, image, scan.image_sha256, names)
            scan.extracted_json = result.data
            scan.ocr_text = result.ocr_text or None
            scan.doc_job_id = result.job_id
            scan.used_fixture = result.used_fixture
            scan.error = result.error
            _mark_ready(session, scan)
            count = len(result.data.get("rows", [])) if scan.kind == ScanKind.KHATA else 1
            audit.log(session, scan.merchant_id, Actor.AI, "scan_read", scan_id=scan.id, kind=scan.kind.value,
                      rows=count, used_fixture=result.used_fixture, seconds=round(result.seconds, 2))
            session.commit()
        except Exception as exc:  # noqa: BLE001  (show "try again" instead of a stuck screen)
            if isinstance(exc, ScanUnreadable):
                log.warning("scan %s not read: %s", scan_id, exc)
            else:
                log.exception("scan %s failed", scan_id)
            session.rollback()
            scan = session.get(Scan, scan_id)
            scan.status = ScanStatus.FAILED
            scan.error = str(exc)[:300]
            session.add(scan)
            session.commit()
        publish("scan.ready", scan_id=scan_id, kind=scan.kind.value, status=scan.status.value)


def discard_scan(session: Session, scan: Scan) -> None:
    if scan.status not in (ScanStatus.READY, ScanStatus.FAILED, ScanStatus.PROCESSING):
        raise ScanClosed
    scan.status = ScanStatus.FAILED
    scan.error = "discarded"
    _close_review_tasks(session, scan, "discarded")
    audit.log(session, scan.merchant_id, Actor.SHOPKEEPER, "scan_discarded", scan_id=scan.id)
    session.add(scan)
    session.commit()


# ---------- Confirming ----------


class ConfirmRow(BaseModel):
    index: int = Field(ge=0, lt=MAX_ROWS)
    include: bool = True
    customer: str = Field(max_length=12)  # a customer id, or "new"
    name: str = Field(default="", max_length=60)
    kind: Literal["UDHAAR", "PAYMENT"]
    amount: int = Field(ge=1, le=MAX_AMOUNT)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, v: Any) -> str:
        return _clean_text(v, 60)


@dataclass
class KhataSaved:
    count: int
    udhaar: int
    jama: int
    new_customers: list[str]
    customer_ids: list[int]


_DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def _new_customer(session: Session, merchant_id: int, name: str, row: TableRow | None) -> Customer:
    native = name if _DEVANAGARI.search(name) else ""
    if native:
        latin = row.name_latin if row and row.name_latin and not _DEVANAGARI.search(row.name_latin) else name
    else:
        latin = name
        if row and _DEVANAGARI.search(row.name) and _norm(row.name_latin) == _norm(name):
            native = row.name
    display = latin[:1].upper() + latin[1:]
    customer = Customer(
        merchant_id=merchant_id, display_name=display, name_latin=latin.title(), name_native=native,
        greeting_name=f"{latin.split()[0].title()} ji", aliases=[], language="hi-IN",
    )
    session.add(customer)
    session.flush()
    return customer


def confirm_khata(session: Session, scan: Scan, rows: list[ConfirmRow]) -> KhataSaved:
    """Write the confirmed lines to the khata (R6). Raises ScanClosed or ValueError."""
    if scan.kind != ScanKind.KHATA or scan.status != ScanStatus.READY:
        raise ScanClosed
    table = khata_table(session, scan)
    by_index = {r.index: r for r in table.rows}
    chosen = [r for r in rows if r.include]
    if not chosen:
        raise ValueError("Koi line select nahi ki")
    if len({r.index for r in rows}) != len(rows) or any(r.index not in by_index for r in rows):
        raise ValueError("Rows do not match this scan")

    own = {c.id: c for c in session.exec(select(Customer).where(Customer.merchant_id == scan.merchant_id))}
    created: dict[str, Customer] = {}
    saved = KhataSaved(0, 0, 0, [], [])
    for r in chosen:
        source = by_index[r.index]
        if r.customer == "new":
            name = r.name or source.new_name
            if not name:
                raise ValueError("Naye customer ka naam likhein")
            key = _norm(name)
            customer = created.get(key) or next((c for c in own.values() if _exact([name], c)), None)
            if customer is None:
                customer = _new_customer(session, scan.merchant_id, name, source)
                created[key] = customer
                saved.new_customers.append(customer.display_name)
                audit.log(session, scan.merchant_id, Actor.SHOPKEEPER, "customer_created",
                          customer_id=customer.id, name=customer.display_name, from_scan_id=scan.id)
        else:
            customer = own.get(int(r.customer)) if r.customer.isdigit() else None
            if customer is None:
                raise ValueError("Customer chunein")

        kind = EntryKind(r.kind)
        session.add(LedgerEntry(
            merchant_id=scan.merchant_id, customer_id=customer.id, kind=kind, amount=r.amount,
            entry_date=source.entry_date, source=EntrySource.PHOTO, status=EntryStatus.CONFIRMED,
            confidence=source.confidence, raw_text=source.raw or source.name, scan_id=scan.id,
        ))
        other_customer = (r.customer != "new") if source.new else customer.id != source.customer_id
        edited = r.amount != source.amount or r.kind != source.kind or other_customer
        audit.log(session, scan.merchant_id, Actor.SHOPKEEPER, "scan_row_confirmed", scan_id=scan.id,
                  row=r.index, customer_id=customer.id, kind=kind.value, amount=r.amount,
                  ai_amount=source.amount, ai_kind=source.kind, edited=edited)
        saved.count += 1
        if kind == EntryKind.UDHAAR:
            saved.udhaar += r.amount
        else:
            saved.jama += r.amount
        if customer.id not in saved.customer_ids:
            saved.customer_ids.append(customer.id)

    scan.status = ScanStatus.CONFIRMED
    session.add(scan)
    _close_review_tasks(session, scan, "confirmed")
    audit.log(session, scan.merchant_id, Actor.SHOPKEEPER, "scan_confirmed", scan_id=scan.id,
              rows=saved.count, skipped=len(rows) - len(chosen), udhaar=saved.udhaar, jama=saved.jama)
    session.commit()
    publish("khata.updated", customer_ids=saved.customer_ids, scan_id=scan.id)
    return saved


class BillConfirm(BaseModel):
    supplier_name: str = Field(min_length=2, max_length=80)
    bill_number: str = Field(default="", max_length=30)
    bill_date: date
    amount: int = Field(ge=1, le=10_00_000)
    due_date: date

    @field_validator("supplier_name", "bill_number", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str:
        return _clean_text(v, 80)


def confirm_bill(session: Session, scan: Scan, body: BillConfirm) -> tuple[Payable, Supplier, bool]:
    """Save a supplier bill as a payable. Returns (payable, supplier, supplier_is_new)."""
    if scan.kind != ScanKind.BILL or scan.status != ScanStatus.READY:
        raise ScanClosed
    if body.due_date < body.bill_date:
        raise ValueError("Due date bill date se pehle nahi ho sakti")
    view = bill_view(session, scan)
    supplier = find_supplier(session, scan.merchant_id, body.supplier_name)
    if _is_duplicate(session, scan.merchant_id, supplier, body.bill_number or None):
        raise DuplicateBill
    is_new = supplier is None
    if supplier is None:
        supplier = Supplier(merchant_id=scan.merchant_id, name=body.supplier_name,
                            gstin=view.gstin if _supplier_score(body.supplier_name, view.supplier_name) >= MATCH_SCORE else None)
        session.add(supplier)
        session.flush()
    # Still "assumed" only if the shopkeeper kept the date the app picked.
    assumed = view.due_assumed and body.due_date == view.due_date and body.bill_date == view.bill_date
    payable = Payable(
        merchant_id=scan.merchant_id, supplier_id=supplier.id, bill_number=body.bill_number or None,
        bill_date=body.bill_date, amount=body.amount, due_date=body.due_date, due_date_assumed=assumed,
        scan_id=scan.id,
    )
    session.add(payable)
    scan.status = ScanStatus.CONFIRMED
    session.add(scan)
    session.flush()
    audit.log(session, scan.merchant_id, Actor.SHOPKEEPER, "bill_confirmed", scan_id=scan.id,
              payable_id=payable.id, supplier=supplier.name, amount=body.amount,
              due_date=body.due_date.isoformat(), due_date_assumed=assumed, ai_amount=view.amount,
              edited=body.amount != view.amount or body.supplier_name != view.supplier_name)
    session.commit()
    session.refresh(payable)
    publish("khata.updated", payable_id=payable.id, scan_id=scan.id)
    return payable, supplier, is_new


# ---------- After saving ----------


def khata_saved(session: Session, scan: Scan) -> KhataSaved:
    """What a confirmed khata scan wrote, rebuilt from the ledger (for the "saved" screen)."""
    entries = session.exec(select(LedgerEntry).where(LedgerEntry.scan_id == scan.id).order_by(LedgerEntry.id)).all()
    created = [
        e.details.get("name", "") for e in session.exec(
            select(AuditEvent).where(AuditEvent.merchant_id == scan.merchant_id, AuditEvent.action == "customer_created")
        ) if e.details.get("from_scan_id") == scan.id
    ]
    return KhataSaved(
        count=len(entries),
        udhaar=sum(e.amount for e in entries if e.kind == EntryKind.UDHAAR),
        jama=sum(e.amount for e in entries if e.kind == EntryKind.PAYMENT),
        new_customers=created,
        customer_ids=list(dict.fromkeys(e.customer_id for e in entries)),
    )


def bill_saved(session: Session, scan: Scan) -> tuple[Payable, Supplier] | None:
    payable = session.exec(select(Payable).where(Payable.scan_id == scan.id)).first()
    if payable is None:
        return None
    return payable, session.get(Supplier, payable.supplier_id)
