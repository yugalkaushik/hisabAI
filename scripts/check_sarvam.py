"""Make one real call to each Sarvam API, to check the key and the model ids in .env.

Usage (from the repo root):
    .venv/bin/python scripts/check_sarvam.py                 # TTS, STT, chat
    .venv/bin/python scripts/check_sarvam.py page.jpg        # also Document AI on a photo
    .venv/bin/python scripts/check_sarvam.py --no-audio      # chat only (skip TTS and STT)

Uses a few paise of credit. Never prints the key.
"""

import base64
import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sarvamai import SarvamAI  # noqa: E402

from app.config import settings  # noqa: E402

INTENT_SCHEMA = {
    "type": "object",
    "properties": {
        "intent": {"type": "string", "enum": ["ADD_UDHAAR", "ASK_BALANCE", "CONFIRM", "CANCEL", "UNKNOWN"]},
        "customer_name": {"type": ["string", "null"]},
        "amount": {"type": ["integer", "null"]},
    },
    "required": ["intent", "customer_name", "amount"],
    "additionalProperties": False,
}


def step(name: str):
    print(f"\n== {name}")
    return time.perf_counter()


def done(start: float, ok: bool, note: str = "") -> bool:
    print(f"   {'OK' if ok else 'FAILED'} in {time.perf_counter() - start:.2f}s {note}")
    return ok


def check_tts(client: SarvamAI) -> bytes | None:
    t = step(f"Text to speech ({settings.SARVAM_TTS_MODEL}, speaker {settings.SARVAM_TTS_SPEAKER})")
    try:
        res = client.text_to_speech.convert(
            text="रमेश को तीन सौ रुपये उधार लिख दो।",
            language_code="hi-IN",
            model=settings.SARVAM_TTS_MODEL,
            speaker=settings.SARVAM_TTS_SPEAKER,
            enable_preprocessing=True,
        )
        audio = b"".join(base64.b64decode(a) for a in res.audios)
        done(t, bool(audio), f"({len(audio)} bytes of audio)")
        return audio
    except Exception as e:  # noqa: BLE001
        done(t, False, repr(e)[:300])
        return None


def check_stt(client: SarvamAI, audio: bytes | None) -> None:
    t = step(f"Speech to text ({settings.SARVAM_STT_MODEL}, mode {settings.SARVAM_STT_MODE})")
    if not audio:
        done(t, False, "(skipped: no audio from TTS)")
        return
    try:
        res = client.speech_to_text.transcribe(
            file=("check.wav", io.BytesIO(audio), "audio/wav"),
            model=settings.SARVAM_STT_MODEL,
            mode=settings.SARVAM_STT_MODE,
            language_code="hi-IN",
        )
        done(t, bool(res.transcript), f"transcript: {res.transcript!r}")
    except Exception as e:  # noqa: BLE001
        done(t, False, repr(e)[:300])


def check_chat(client: SarvamAI) -> None:
    messages = [
        {"role": "system", "content": "Turn the shopkeeper's words into one intent as JSON. Numbers may be words."},
        {"role": "user", "content": "Ramesh ko teen sau aur likh do"},
    ]
    attempts = [
        ("completions_v2 + json_schema", client.chat.completions_v2,
         {"type": "json_schema", "json_schema": {"name": "intent", "schema": INTENT_SCHEMA, "strict": True}}),
        ("completions (v1) + json_schema", client.chat.completions,
         {"type": "json_schema", "json_schema": {"name": "intent", "schema": INTENT_SCHEMA, "strict": True}}),
        ("completions (v1) + json_object", client.chat.completions, {"type": "json_object"}),
    ]
    t = step(f"Chat ({settings.SARVAM_LLM_FAST})")
    for label, fn, fmt in attempts:
        try:
            res = fn(model=settings.SARVAM_LLM_FAST, messages=messages, response_format=fmt, max_tokens=300)
            content = res.choices[0].message.content
            parsed = json.loads(content)
            done(t, True, f"via {label}: {parsed}")
            return
        except Exception as e:  # noqa: BLE001
            print(f"   {label} did not work: {repr(e)[:200]}")
    done(t, False)


def check_doc_ai(client: SarvamAI, image: Path) -> None:
    t = step(f"Document AI on {image.name}")
    try:
        with image.open("rb") as fh:
            job = client.doc_ai.parse(
                file=[(image.name, fh, "image/jpeg")],
                language=settings.SARVAM_DOC_LANGUAGE,
                output_format="md",
                content_type="handwritten",
            )
        job_id = getattr(job, "job_id", None) or job
        print(f"   job: {job_id}")
        deadline = time.perf_counter() + 60
        status = None
        while time.perf_counter() < deadline:
            status = client.doc_ai.get_status(job_id=job_id)
            state = str(getattr(status, "job_state", None) or getattr(status, "status", status)).lower()
            if any(s in state for s in ("completed", "failed", "rejected")):
                break
            time.sleep(1.5)
        print(f"   status: {str(status)[:300]}")
        results = client.doc_ai.get_results(job_id=job_id)
        done(t, True, f"results: {str(results)[:500]}")
    except Exception as e:  # noqa: BLE001
        done(t, False, repr(e)[:300])


def main() -> None:
    if not settings.SARVAM_API_KEY:
        print("SARVAM_API_KEY is empty. Put your key in .env first.")
        sys.exit(1)
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    client = SarvamAI(api_subscription_key=settings.SARVAM_API_KEY)
    if "--no-audio" not in sys.argv:
        audio = check_tts(client)
        check_stt(client, audio)
    check_chat(client)
    if args:
        check_doc_ai(client, Path(args[0]))


if __name__ == "__main__":
    main()
