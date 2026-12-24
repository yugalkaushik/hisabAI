"""Turn the shopkeeper's words into one intent (system design 8.1, phrases in context.md section 6).

Two parsers, same output:
- parse_rules(): deterministic keyword and number-word parsing. Used for short "haan" / "nahi",
  when live AI is off (demo fixtures), and as the fallback when the AI fails or times out.
- parse_intent(): the Sarvam FAST chat model with a JSON schema, validated, else parse_rules().

The parser only finds the words. Which customer it means is decided in services/voice.py,
and every number in a reply comes from the database (rule R5).
"""

import json
import logging
import re
from enum import Enum

from pydantic import BaseModel, Field, ValidationError, field_validator

from app.services import sarvam_client

log = logging.getLogger("hisabai.intents")

MAX_AMOUNT = 1_00_000


class IntentType(str, Enum):
    ADD_UDHAAR = "ADD_UDHAAR"
    RECORD_PAYMENT = "RECORD_PAYMENT"
    ASK_BALANCE = "ASK_BALANCE"
    SEND_REMINDER = "SEND_REMINDER"
    PREPARE_BATCH = "PREPARE_BATCH"
    ASK_SUMMARY = "ASK_SUMMARY"
    ASK_LOAN = "ASK_LOAN"
    CONFIRM = "CONFIRM"
    CANCEL = "CANCEL"
    UNKNOWN = "UNKNOWN"


class SummaryType(str, Enum):
    TOTAL_UDHAAR = "TOTAL_UDHAAR"
    TODAY_COLLECTION = "TODAY_COLLECTION"
    TOP_DEBTORS = "TOP_DEBTORS"
    SUPPLIER_DUES = "SUPPLIER_DUES"


class Intent(BaseModel):
    intent: IntentType = IntentType.UNKNOWN
    customer_name: str | None = None
    amount: int | None = None
    summary_type: SummaryType | None = None
    exclude_customer_names: list[str] = Field(default_factory=list)
    source: str = "rules"  # rules or ai

    @field_validator("amount")
    @classmethod
    def _amount_in_range(cls, v: int | None) -> int | None:
        return v if v is not None and 1 <= v <= MAX_AMOUNT else None

    @field_validator("customer_name")
    @classmethod
    def _clean_name(cls, v: str | None) -> str | None:
        v = (v or "").strip(" .,?!।")
        return v[:60] or None


SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": [i.value for i in IntentType]},
        "customer_name": {"type": ["string", "null"]},
        "amount": {"type": ["integer", "null"]},
        "summary_type": {"type": ["string", "null"], "enum": [s.value for s in SummaryType] + [None]},
        "exclude_customer_names": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["intent", "customer_name", "amount", "summary_type", "exclude_customer_names"],
    "additionalProperties": False,
}

# ---------- Numbers spoken as words ----------

_UNITS = {
    # Hinglish
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "chhah": 6, "che": 6,
    "saat": 7, "aath": 8, "nau": 9, "das": 10, "gyarah": 11, "barah": 12, "baarah": 12, "pandrah": 15,
    "bees": 20, "pachchis": 25, "pachees": 25, "tees": 30, "chalis": 40, "chaalis": 40, "pachas": 50, "pachaas": 50,
    "saath": 60, "sattar": 70, "assi": 80, "nabbe": 90,
    # Devanagari
    "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "दस": 10, "बीस": 20, "पच्चीस": 25, "तीस": 30, "चालीस": 40, "पचास": 50, "साठ": 60, "सत्तर": 70, "अस्सी": 80, "नब्बे": 90,
    # English
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
_HUNDRED = {"sau", "so", "सौ", "hundred"}
_THOUSAND = {"hazaar", "hazar", "hajar", "hazzar", "हज़ार", "हजार", "thousand"}
_FRACTION = {"dedh": 1.5, "dhai": 2.5, "dhaai": 2.5, "paune": 0.75, "sava": 1.25, "sawa": 1.25,
             "डेढ़": 1.5, "डेढ": 1.5, "ढाई": 2.5, "पौने": 0.75, "सवा": 1.25}
# Words that look like numbers but are not in these phrases ("do" = "give", "saath" = "with").
_AMBIGUOUS = {"do", "saath", "so", "दो"}

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_TAMIL_DIGITS = str.maketrans("௦௧௨௩௪௫௬௭௮௯", "0123456789")
_TOKEN = re.compile(r"[\w\u0900-\u097F\u0B80-\u0BFF₹,]+")


def _tokens(text: str) -> list[str]:
    return [t.strip(",").lower() for t in _TOKEN.findall(text) if t.strip(",")]


def parse_amount(text: str) -> int | None:
    """'300', '₹1,500', 'teen sau', 'dedh hazaar', 'तीन सौ' -> rupees. None if there is no number."""
    text = text.translate(_DEVANAGARI_DIGITS).translate(_TAMIL_DIGITS)
    digits = re.search(r"₹?\s*(\d{1,3}(?:,\d{2,3})+|\d+)", text)
    if digits:
        value = int(digits.group(1).replace(",", ""))
        after = _tokens(text[digits.end():])[:1]
        if after and after[0] in _THOUSAND:
            value *= 1000
        elif after and after[0] in _HUNDRED - _AMBIGUOUS:
            value *= 100
        return value or None

    total, current, seen = 0.0, 0.0, False
    factor = None  # dedh / dhai / sava / paune right before "sau" or "hazaar"
    shift = 0.0  # sava (+0.25) or paune (-0.25) right before a number: "paune do sau" = 175
    words = _tokens(text)
    for i, w in enumerate(words):
        nxt = words[i + 1] if i + 1 < len(words) else ""
        if w in _FRACTION and nxt in _HUNDRED | _THOUSAND:
            factor, seen = _FRACTION[w], True
        elif w in _FRACTION and nxt in _UNITS and _FRACTION[w] in (0.75, 1.25):
            shift = -0.25 if _FRACTION[w] == 0.75 else 0.25
        elif w in _UNITS and (w not in _AMBIGUOUS or nxt in _HUNDRED | _THOUSAND):
            current += _UNITS[w] + shift
            shift, seen = 0.0, True
        elif w in _HUNDRED and (seen or factor):
            current = (factor if factor else (current or 1)) * 100
            factor = None
        elif w in _THOUSAND and (seen or factor):
            total += (factor if factor else (current or 1)) * 1000
            current, factor = 0.0, None
    value = int(round(total + current))
    return value if seen and value > 0 else None


# ---------- Rule-based parser ----------

_CONFIRM_WORDS = {"haan", "han", "haa", "ha", "haanji", "hanji", "ji", "yes", "ok", "okay", "theek", "thik", "sahi",
                  "हाँ", "हां", "हा", "जी", "ठीक", "सही", "ஆமாம்", "ஆம்", "aamaam", "aama", "sure"}
_CANCEL_WORDS = {"nahi", "nahin", "nai", "na", "no", "cancel", "mat", "rehne", "rahne", "ruko", "stop",
                 "नहीं", "नही", "मत", "रहने", "இல்லை", "illa", "illai", "vendam", "வேண்டாம்"}
_PRONOUNS = {"uska", "uske", "usko", "use", "unka", "unke", "unko", "inka", "iska", "isko", "him", "her", "his",
             "उसका", "उसके", "उसको", "उन्हें", "उनका", "इसका"}
# Words that are never part of a customer's name in these phrases.
_FILLER = {"aur", "bhi", "to", "toh", "please", "zara", "jara", "abhi", "aaj", "rupaye", "rupaiye", "rupees",
           "rs", "₹", "और", "भी", "रुपये", "रुपए", "the", "a", "an", "much", "how", "does", "add", "for", "send",
           "reminder", "रिमाइंडर", "ek", "naam"}

_SUMMARY_RULES = [
    (SummaryType.TOP_DEBTORS, ("sabse zyada", "sabse jyada", "sabse adhik", "सबसे ज़्यादा", "सबसे ज्यादा", "top", "highest")),
    (SummaryType.SUPPLIER_DUES, ("supplier", "सप्लायर", "distributor", "bill dena")),
    (SummaryType.TODAY_COLLECTION, ("wapas aaya", "wapas aya", "वापस आया", "aaj kitna aaya", "collection",
                                    "came back", "collected today")),
    (SummaryType.TOTAL_UDHAAR, ("kul", "कुल", "total", "sab milake", "sabka")),
]


def _has(text: str, words: set[str] | tuple[str, ...]) -> bool:
    toks = set(_tokens(text))
    return any((w in toks) if " " not in w else (w in text) for w in words)


def _name_before(text: str, particles: tuple[str, ...]) -> str | None:
    """'Ramesh doodh wala ko 300 likh do' -> 'Ramesh doodh wala' (words before the first particle)."""
    words = _TOKEN.findall(text)
    lowered = [w.lower().strip(",") for w in words]
    for i, w in enumerate(lowered):
        if w in particles and i > 0:
            name = [words[j] for j in range(i) if lowered[j] not in _FILLER and parse_amount(words[j]) is None
                    and lowered[j] not in _HUNDRED | _THOUSAND | set(_FRACTION)]
            # Drop number words that came before the name ("Dedh hazaar Gupta ji ke naam").
            while name and (name[0].lower() in _UNITS or name[0].lower() in _FRACTION):
                name.pop(0)
            joined = " ".join(name).strip()
            if joined and joined.lower() not in _PRONOUNS:
                return joined
            return None
    return None


_HI_PARTICLES = ("ko", "ka", "ki", "ke", "ne", "से", "को", "का", "की", "के", "ने", "se")


def _english_name(text: str) -> str | None:
    m = re.search(r"(?:does|for|to|remind|from)\s+([A-Za-z][A-Za-z ]{0,40}?)(?:\s+(?:owe|a reminder|paid|gave)\b|[?.!,]|$)",
                  text, re.IGNORECASE)
    if m:
        name = m.group(1).strip()
        if name.lower() not in _PRONOUNS and name.lower() not in {"me", "him", "her", "them"}:
            return name
    m = re.search(r"^([A-Za-z][A-Za-z ]{0,40}?)\s+(?:paid|gave|owes)\b", text, re.IGNORECASE)
    return m.group(1).strip() if m else None


def _tamil_name(text: str) -> str | None:
    m = re.match(r"\s*([\u0B80-\u0BFF]+?)(?:க்கு|கு|ின்|இடம்)\s", text + " ")
    if m and m.group(1) not in {"நினைவூட்டல்"}:
        return m.group(1)
    return None


def _customer_name(text: str) -> str | None:
    return _name_before(text, _HI_PARTICLES) or _english_name(text) or _tamil_name(text)


def parse_rules(text: str) -> Intent:
    t = " ".join(text.lower().split())
    toks = _tokens(t)
    if not toks:
        return Intent()

    # "Ramesh ko mat bhejo, baaki bhej do": approve the batch without Ramesh.
    excl = re.findall(r"([\w\u0900-\u097F ]+?)\s+(?:ko|को)\s+(?:mat|मत)\s+(?:bhejo|bhejna|भेजो|भेजना)", text, re.IGNORECASE)
    if excl and _has(t, ("baaki", "baki", "बाकी", "sab", "बाक़ी")):
        names = [" ".join(w for w in e.split() if w.lower() not in {"aur", "par", "lekin"}) for e in excl]
        return Intent(intent=IntentType.CONFIRM, exclude_customer_names=[n for n in names if n])

    amount = parse_amount(text)
    reminder = _has(t, ("reminder", "रिमाइंडर", "remind", "yaad", "நினைவூட்டல்"))

    short = len(toks) <= 4 and not reminder and amount is None
    if short and _has(t, _CANCEL_WORDS):
        return Intent(intent=IntentType.CANCEL)
    if short and (_has(t, _CONFIRM_WORDS) or t in {"bhej do", "sab bhej do", "likh do", "kar do"}):
        return Intent(intent=IntentType.CONFIRM)
    if _has(t, (
        "haan sab bhej", "sab bhej do", "haan bhej do", "हाँ सब भेज", "sab bhejo",
        "sabko reminder bhej", "sab reminders bhej",
    )):
        return Intent(intent=IntentType.CONFIRM)

    if reminder and _has(t, ("mat", "मत", "dont", "don't", "nahi")) and not _has(t, ("baaki", "baki", "बाकी")):
        return Intent(intent=IntentType.CANCEL)
    if reminder and _has(t, ("taiyaar", "taiyar", "tayyar", "तैयार", "prepare", "aaj ke", "आज के", "tonight", "sabko")):
        return Intent(intent=IntentType.PREPARE_BATCH)
    if reminder:
        return Intent(intent=IntentType.SEND_REMINDER, customer_name=_customer_name(text))

    if _has(t, ("loan", "karza", "karaz", "कर्ज़ा", "कर्ज", "ऋण", "कितना मिलेगा", "kitna milega", "loan milega",
                "loan chahiye", "loan kitna", "loan status", "readiness")):
        return Intent(intent=IntentType.ASK_LOAN)

    for kind, words in _SUMMARY_RULES:
        if _has(t, words) and (kind != SummaryType.TOTAL_UDHAAR or _has(t, ("udhaar", "udhar", "उधार", "baaki", "बाकी", "pending", "owed"))):
            return Intent(intent=IntentType.ASK_SUMMARY, summary_type=kind)

    if amount and _has(t, ("diye", "diya", "de diye", "de gaye", "jama", "दिए", "दिया", "जमा", "paid", "gave", "கொடுத்தார்")):
        return Intent(intent=IntentType.RECORD_PAYMENT, customer_name=_customer_name(text), amount=amount)
    if amount and _has(t, ("likh", "likho", "likhdo", "udhaar", "udhar", "लिख", "लिखो", "उधार", "add", "naam",
                            "credit", "கடன்", "எழுது")):
        return Intent(intent=IntentType.ADD_UDHAAR, customer_name=_customer_name(text), amount=amount)
    if _has(t, ("kitna", "kitne", "kitni", "baaki", "baki", "कितना", "बाकी", "owe", "owes", "balance", "எவ்வளவு", "பாக்கி")):
        return Intent(intent=IntentType.ASK_BALANCE, customer_name=_customer_name(text))
    # "Pappu ko likh do" without an amount: the app asks how much.
    name = _customer_name(text)
    if name and _has(t, ("likh", "likho", "likhdo", "लिख", "लिखो", "udhaar", "उधार")):
        return Intent(intent=IntentType.ADD_UDHAAR, customer_name=name)
    return Intent()


# ---------- AI parser ----------

SYSTEM_PROMPT = """You turn a kirana shopkeeper's words (Hindi, Hinglish, Tamil or English) into one intent for their khata (udhaar ledger) app.
Return only JSON that follows the schema.

Intents:
- ADD_UDHAAR: write credit for a customer ("Ramesh ko 300 likh do").
- RECORD_PAYMENT: a customer paid ("Sunita aunty ne 500 diye").
- ASK_BALANCE: how much one customer owes ("Ramesh ka kitna udhaar hai?").
- SEND_REMINDER: send one customer a WhatsApp reminder ("Arif ko reminder bhejo").
- PREPARE_BATCH: prepare tonight's reminders for everyone due ("aaj ke reminder taiyaar karo").
- ASK_SUMMARY with summary_type TOTAL_UDHAAR ("kul kitna udhaar hai"), TODAY_COLLECTION ("aaj kitna wapas aaya"), TOP_DEBTORS ("sabse zyada kiska baaki hai"), SUPPLIER_DUES ("supplier ko kitna dena hai").
- ASK_LOAN: asking about loan readiness, loan amount or loan status ("loan kitna milega", "mera loan status", "karza chahiye").
- CONFIRM: yes to the question the app just asked ("haan", "ha", "sahi hai", "bhej do", "haan sab bhej do", "aamaam"). "Ramesh ko mat bhejo, baaki bhej do" is CONFIRM with exclude_customer_names ["Ramesh"].
- CANCEL: no ("nahi", "mat karo", "cancel", "rehne do", "illa").
- UNKNOWN: anything else.

Rules:
- Numbers may be words: "teen sau" = 300, "dedh hazaar" = 1500, "dhai sau" = 250, "sava sau" = 125, "paune do sau" = 175, "तीन सौ" = 300. amount is whole rupees or null.
- customer_name is the name exactly as the shopkeeper said it (keep their script and nicknames like "aunty", "ji", "doodh wala"). Use null for "uska", "him", "unka" or when no name is said. Never invent a name.
- Leave fields that do not apply as null (exclude_customer_names as []).

Examples:
"Ramesh ko 300 aur likh do" -> {"intent":"ADD_UDHAAR","customer_name":"Ramesh","amount":300,"summary_type":null,"exclude_customer_names":[]}
"रमेश को तीन सौ उधार लिख दो" -> {"intent":"ADD_UDHAAR","customer_name":"रमेश","amount":300,"summary_type":null,"exclude_customer_names":[]}
"Dedh hazaar Gupta ji ke naam likho" -> {"intent":"ADD_UDHAAR","customer_name":"Gupta ji","amount":1500,"summary_type":null,"exclude_customer_names":[]}
"Uska kitna baaki hai?" -> {"intent":"ASK_BALANCE","customer_name":null,"amount":null,"summary_type":null,"exclude_customer_names":[]}
"Reminder bhej do" -> {"intent":"SEND_REMINDER","customer_name":null,"amount":null,"summary_type":null,"exclude_customer_names":[]}
"Sabse zyada kiska baaki hai?" -> {"intent":"ASK_SUMMARY","customer_name":null,"amount":null,"summary_type":"TOP_DEBTORS","exclude_customer_names":[]}
"Ramesh ko mat bhejo, baaki bhej do" -> {"intent":"CONFIRM","customer_name":null,"amount":null,"summary_type":null,"exclude_customer_names":["Ramesh"]}
"ரமேஷ்க்கு எவ்வளவு பாக்கி?" -> {"intent":"ASK_BALANCE","customer_name":"ரமேஷ்","amount":null,"summary_type":null,"exclude_customer_names":[]}
"Send him a reminder" -> {"intent":"SEND_REMINDER","customer_name":null,"amount":null,"summary_type":null,"exclude_customer_names":[]}"""


def _quick(text: str) -> Intent | None:
    """Plain yes or no needs no AI call (faster on stage)."""
    parsed = parse_rules(text)
    if parsed.intent in (IntentType.CONFIRM, IntentType.CANCEL) and len(_tokens(text)) <= 3:
        return parsed
    return None


def parse_intent(text: str, customer_names: list[str], last_customer: str | None, waiting_for: str | None) -> Intent:
    """The AI reads the words; on any failure the rules do. Never raises."""
    quick = _quick(text)
    if quick is not None:
        return quick
    context = {
        "customers": customer_names[:80],
        "last_customer_mentioned": last_customer,
        "app_is_waiting_for": waiting_for,
    }
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Context: {json.dumps(context, ensure_ascii=False)}\nShopkeeper said: {text}"},
    ]
    try:
        data = sarvam_client.chat_json(messages, SCHEMA, "voice_intent", max_tokens=200)
        intent = Intent.model_validate({**data, "source": "ai"})
    except (sarvam_client.AIUnavailable, ValidationError, TypeError, ValueError) as exc:
        log.info("intent fallback to rules: %r", exc)
        return parse_rules(text)
    # The AI must not make up money: keep its amount only if the words contain a number.
    if intent.amount is not None and parse_amount(text) is None:
        intent.amount = None
    return intent
