"""The ONLY place that talks to Sarvam AI (system design section 8).

Every public function raises AIUnavailable when live AI is off (DEMO_MODE, no key) or the call
fails, so callers can fall back to fixtures or a manual path. Each call logs its latency.
"""

import base64
import io
import json
import logging
import time
import wave

from sarvamai import SarvamAI

from app.config import settings

log = logging.getLogger("hisabai.sarvam")

TTS_TIMEOUT_SECONDS = 8
TTS_MAX_CHARS = 2500
STT_TIMEOUT_SECONDS = 12
CHAT_TIMEOUT_SECONDS = 6
MAX_KEYTERMS = 40


class AIUnavailable(Exception):
    """Live AI is off or the call failed. Use the fallback."""


_client: SarvamAI | None = None


def _get_client() -> SarvamAI:
    global _client
    if not settings.ai_live:
        raise AIUnavailable("live AI is off (DEMO_MODE or no SARVAM_API_KEY)")
    if _client is None:
        _client = SarvamAI(api_subscription_key=settings.SARVAM_API_KEY)
    return _client


def _join_wavs(chunks: list[bytes]) -> bytes:
    """Sarvam may return several WAV chunks. Join their frames into one WAV file."""
    if len(chunks) == 1:
        return chunks[0]
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        for i, chunk in enumerate(chunks):
            with wave.open(io.BytesIO(chunk), "rb") as reader:
                if i == 0:
                    writer.setparams(reader.getparams())
                writer.writeframes(reader.readframes(reader.getnframes()))
    return out.getvalue()


def text_to_speech(text: str, language_code: str = "hi-IN") -> bytes:
    """Return WAV bytes for the text, spoken with the configured Bulbul voice."""
    client = _get_client()
    started = time.perf_counter()
    try:
        res = client.text_to_speech.convert(
            text=text[:TTS_MAX_CHARS],
            language_code=language_code,
            model=settings.SARVAM_TTS_MODEL,
            speaker=settings.SARVAM_TTS_SPEAKER,
            enable_preprocessing=True,
            request_options={"timeout_in_seconds": TTS_TIMEOUT_SECONDS, "max_retries": 1},
        )
        chunks = [base64.b64decode(a) for a in (res.audios or [])]
        if not chunks:
            raise AIUnavailable("TTS returned no audio")
        return _join_wavs(chunks)
    except AIUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001  (any SDK or network error means: use the fallback)
        log.warning("TTS failed after %.2fs: %r", time.perf_counter() - started, exc)
        raise AIUnavailable(str(exc)) from exc
    finally:
        log.info("TTS model=%s lang=%s took %.2fs", settings.SARVAM_TTS_MODEL, language_code,
                 time.perf_counter() - started)


def speech_to_text(audio: bytes, filename: str, mime: str, language_code: str = "unknown",
                   keyterms: list[str] | None = None) -> tuple[str, str]:
    """Transcribe a short recording (max 30 s). Returns (transcript, detected language code).

    keyterms (customer names) help the model spell names the way the khata has them. If the
    API rejects them, the call is repeated without.
    """
    client = _get_client()
    started = time.perf_counter()
    options = {"timeout_in_seconds": STT_TIMEOUT_SECONDS, "max_retries": 1}

    def call(terms: list[str] | None):
        extra = {"keyterms": terms[:MAX_KEYTERMS]} if terms else {}
        return client.speech_to_text.transcribe(
            file=(filename, io.BytesIO(audio), mime),
            model=settings.SARVAM_STT_MODEL,
            mode=settings.SARVAM_STT_MODE,
            language_code=language_code,
            request_options=options,
            **extra,
        )

    try:
        try:
            res = call(keyterms)
        except Exception as exc:  # noqa: BLE001
            if not keyterms:
                raise
            log.warning("STT with keyterms failed (%r), retrying without", exc)
            res = call(None)
        transcript = (res.transcript or "").strip()
        return transcript, (getattr(res, "language_code", None) or language_code or "unknown")
    except AIUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("STT failed after %.2fs: %r", time.perf_counter() - started, exc)
        raise AIUnavailable(str(exc)) from exc
    finally:
        log.info("STT model=%s took %.2fs", settings.SARVAM_STT_MODEL, time.perf_counter() - started)


def _content(res) -> str:
    content = res.choices[0].message.content or ""
    content = content.strip()
    if content.startswith("```"):
        content = content.strip("`")
        content = content[content.find("{"):]
    return content


def chat_json(messages: list[dict], schema: dict, name: str, max_tokens: int = 300,
              timeout: float = CHAT_TIMEOUT_SECONDS) -> dict:
    """Ask the FAST chat model for JSON that follows the schema. Raises AIUnavailable on any failure.

    Tries completions_v2 with json_schema first (checked working), then v1 with json_object.
    The caller still validates the result.
    """
    client = _get_client()
    started = time.perf_counter()
    options = {"timeout_in_seconds": max(1, int(timeout)), "max_retries": 0}
    attempts = [
        (client.chat.completions_v2, {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}}),
        (client.chat.completions, {"type": "json_object"}),
    ]
    last: Exception | None = None
    try:
        for fn, fmt in attempts:
            try:
                res = fn(model=settings.SARVAM_LLM_FAST, messages=messages, response_format=fmt,
                         max_tokens=max_tokens, temperature=0, request_options=options)
                data = json.loads(_content(res))
                if isinstance(data, dict):
                    return data
                last = ValueError("not a JSON object")
            except Exception as exc:  # noqa: BLE001
                last = exc
                log.warning("chat %s failed: %r", getattr(fn, "__name__", "call"), exc)
                if time.perf_counter() - started > timeout:
                    break
        raise AIUnavailable(str(last))
    finally:
        log.info("chat model=%s took %.2fs", settings.SARVAM_LLM_FAST, time.perf_counter() - started)


def chat_text(messages: list[dict], max_tokens: int = 200) -> str:
    """Plain text from the FAST chat model (used for Tamil replies, which are checked afterwards)."""
    client = _get_client()
    started = time.perf_counter()
    try:
        res = client.chat.completions_v2(model=settings.SARVAM_LLM_FAST, messages=messages, max_tokens=max_tokens,
                                         temperature=0.2,
                                         request_options={"timeout_in_seconds": CHAT_TIMEOUT_SECONDS, "max_retries": 0})
        return (res.choices[0].message.content or "").strip()
    except Exception as exc:  # noqa: BLE001
        raise AIUnavailable(str(exc)) from exc
    finally:
        log.info("chat text took %.2fs", time.perf_counter() - started)


TRANSLITERATE_TIMEOUT_SECONDS = 4


def transliterate(text: str, source: str = "hi-IN", target: str = "en-IN") -> str:
    """Same sounds, another script: "सागर" -> "sagar". Used for new customer names."""
    client = _get_client()
    started = time.perf_counter()
    try:
        res = client.text.transliterate(
            input=text, source_language_code=source, target_language_code=target,
            request_options={"timeout_in_seconds": TRANSLITERATE_TIMEOUT_SECONDS, "max_retries": 0},
        )
        return (res.transliterated_text or "").strip()
    except Exception as exc:  # noqa: BLE001
        raise AIUnavailable(str(exc)) from exc
    finally:
        log.info("transliterate took %.2fs", time.perf_counter() - started)


# ---------- Document AI (Sarvam Vision) ----------

DOC_POLL_SECONDS = 1.5
DOC_DONE = {"completed", "partially_completed"}
DOC_FAILED = {"failed", "rejected"}


def _wait_for_job(client: SarvamAI, job_id: str, deadline: float) -> None:
    """Poll a Document AI job until it finishes. Raises AIUnavailable on failure or at the deadline."""
    while True:
        status = client.doc_ai.get_status(job_id=job_id, request_options={"timeout_in_seconds": 5, "max_retries": 0})
        state = (status.status or "").lower()
        if state in DOC_DONE:
            return
        if state in DOC_FAILED:
            raise AIUnavailable(f"document job {state}")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AIUnavailable("document job timed out")
        time.sleep(min(DOC_POLL_SECONDS, remaining))


def _blocks_text(results) -> str:
    """Join the text blocks of a Parse result in reading order, one block per line."""
    lines: list[str] = []
    for doc in getattr(results, "documents", None) or []:
        for page in doc.pages or []:
            blocks = sorted(page.blocks or [], key=lambda b: (b.reading_order is None, b.reading_order or 0))
            lines.extend(b.text.strip() for b in blocks if b.text and b.text.strip())
    return "\n".join(lines)


def parse_document(image: bytes, filename: str, mime: str, deadline: float, language: str | None = None,
                   content_type: str = "handwritten") -> tuple[str, str]:
    """Read a photo with Document AI Parse. Returns (text in reading order, job id).

    `deadline` is a time.monotonic() value; the job is abandoned after it.
    """
    client = _get_client()
    started = time.perf_counter()
    try:
        job = client.doc_ai.parse(
            file=[(filename, io.BytesIO(image), mime)],
            language=language or settings.SARVAM_DOC_LANGUAGE,
            output_format="md",
            content_type=content_type,
            request_options={"timeout_in_seconds": 8, "max_retries": 0},
        )
        _wait_for_job(client, job.job_id, deadline)
        results = client.doc_ai.get_results(job_id=job.job_id, request_options={"timeout_in_seconds": 8, "max_retries": 0})
        text = _blocks_text(results)
        if not text:
            raise AIUnavailable("document had no text")
        return text, job.job_id
    except AIUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("doc parse failed after %.2fs: %r", time.perf_counter() - started, exc)
        raise AIUnavailable(str(exc)) from exc
    finally:
        log.info("doc parse took %.2fs", time.perf_counter() - started)


def extract_document(image: bytes, filename: str, mime: str, schema: dict, deadline: float,
                     language: str | None = None) -> tuple[dict, str]:
    """Pull fields out of a photo with Document AI Extract in one step. Returns (result, job id)."""
    client = _get_client()
    started = time.perf_counter()
    try:
        job = client.doc_ai.extract(
            file=[(filename, io.BytesIO(image), mime)],
            schema=json.dumps(schema),
            language=language or settings.SARVAM_DOC_LANGUAGE,
            request_options={"timeout_in_seconds": 8, "max_retries": 0},
        )
        _wait_for_job(client, job.job_id, deadline)
        results = client.doc_ai.get_results(job_id=job.job_id, request_options={"timeout_in_seconds": 8, "max_retries": 0})
        data = getattr(results, "result", None)
        if not isinstance(data, dict):
            raise AIUnavailable("extract returned no result")
        return data, job.job_id
    except AIUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning("doc extract failed after %.2fs: %r", time.perf_counter() - started, exc)
        raise AIUnavailable(str(exc)) from exc
    finally:
        log.info("doc extract took %.2fs", time.perf_counter() - started)
