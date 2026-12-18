"""Voice API: one push-to-talk turn, the Haan / Nahi answer, and the "which one?" chip.

Audio is transcribed and then dropped. It is never written to disk (rule R19); only the
transcript goes to the audit log. Every response has the same shape, so the mic sheet can
render it the same way:

    {"transcript", "language", "intent", "reply": {"text", "speak", "lang", "audio_url"}, "card"}
"""

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.db import get_session
from app.models import Customer
from app.services import sarvam_client, tts, voice
from app.services.views import get_merchant

router = APIRouter(prefix="/api/voice", tags=["voice"])

MAX_AUDIO_BYTES = 3 * 1024 * 1024  # about 25 s of opus is far less than this
MAX_TEXT = 300
AUDIO_TYPES = {
    "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "mp4", "audio/mpeg": "mp3", "audio/wav": "wav",
    "audio/x-wav": "wav", "audio/aac": "aac", "audio/x-m4a": "m4a", "video/webm": "webm",
}


def _payload(reply: voice.Reply, transcript: str) -> dict:
    return {
        "transcript": transcript,
        "language": reply.lang,
        "intent": reply.intent,
        "reply": {"text": reply.text, "speak": reply.speak, "lang": reply.lang,
                  "audio_url": tts.speak_url(reply.speak, reply.lang)},
        "card": reply.card,
    }


def _keyterms(session: Session, merchant_id: int) -> list[str]:
    """Customer names, to help speech to text spell them like the khata does."""
    names: list[str] = []
    for c in session.exec(select(Customer).where(Customer.merchant_id == merchant_id, Customer.whatsapp_opt_in)):
        names += [c.display_name, c.name_latin.split()[0]]
    return list(dict.fromkeys(n for n in names if n))


@router.post("/turn")
async def turn(
    audio: UploadFile | None = File(default=None),
    text: str | None = Form(default=None, max_length=MAX_TEXT),
    language: str = Form(default="unknown", max_length=10),
    session: Session = Depends(get_session),
):
    """A recording (multipart `audio`) or typed words (`text`)."""
    merchant = get_merchant(session)
    stt_language = None
    if audio is not None and audio.filename:
        mime = (audio.content_type or "").split(";")[0].strip().lower()
        if mime not in AUDIO_TYPES:
            raise HTTPException(415, "Unsupported audio type")
        data = await audio.read(MAX_AUDIO_BYTES + 1)
        if len(data) > MAX_AUDIO_BYTES:
            raise HTTPException(413, "Recording is too long")
        if len(data) < 200:
            return JSONResponse({"error": "empty", "message": "Kuch sunai nahi diya. Phir se boliye."}, status_code=422)
        hint = language if language in voice.LANGUAGES else "unknown"
        try:
            transcript, stt_language = sarvam_client.speech_to_text(
                data, f"turn.{AUDIO_TYPES[mime]}", mime, hint, _keyterms(session, merchant.id))
        except sarvam_client.AIUnavailable:
            return JSONResponse({"error": "stt_unavailable",
                                 "message": "Awaaz samajh nahi aayi. Type karke likhiye."}, status_code=503)
        finally:
            del data  # the recording is never stored
        if not transcript:
            return JSONResponse({"error": "empty", "message": "Kuch sunai nahi diya. Phir se boliye."}, status_code=422)
        source = "audio"
    elif text and text.strip():
        transcript, source = text.strip(), "text"
    else:
        raise HTTPException(422, "Send audio or text")

    lang = voice.detect_language(transcript, stt_language, voice.conversation_language(merchant.id, merchant.language))
    reply = voice.handle_text(session, merchant.id, transcript, lang, source)
    return _payload(reply, transcript)


class ConfirmBody(BaseModel):
    pending_action_id: int
    answer: str = Field(pattern="^(yes|no)$")
    language: str = Field(default="hi-IN", max_length=10)


@router.post("/confirm")
def confirm(body: ConfirmBody, session: Session = Depends(get_session)):
    """Haan / Nahi tapped on the action card."""
    merchant = get_merchant(session)
    lang = body.language if body.language in voice.LANGUAGES else "hi-IN"
    reply = voice.answer_pending(session, merchant.id, body.pending_action_id, body.answer == "yes", lang)
    return _payload(reply, "")


class PickBody(BaseModel):
    customer_id: int
    language: str = Field(default="hi-IN", max_length=10)


@router.post("/pick")
def pick(body: PickBody, session: Session = Depends(get_session)):
    """A tap on a "which one?" chip."""
    merchant = get_merchant(session)
    lang = body.language if body.language in voice.LANGUAGES else "hi-IN"
    try:
        reply = voice.pick_customer(session, merchant.id, body.customer_id, lang)
    except LookupError:
        raise HTTPException(404, "Customer not found")
    return _payload(reply, "")
