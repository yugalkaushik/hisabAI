"""Text to speech with a local cache (saves credits during rehearsals).

speak_url() returns a /static URL for the audio, or None when live AI is off or the call
failed. With None, the browser's own Hindi voice is used instead.
"""

import hashlib

from app.config import ROOT_DIR, settings
from app.services import sarvam_client

CACHE_DIR = ROOT_DIR / "app" / "static" / "audio" / "cache"
CACHE_URL = "/static/audio/cache"


def cache_key(text: str, language_code: str) -> str:
    raw = "|".join([text, language_code, settings.SARVAM_TTS_MODEL, settings.SARVAM_TTS_SPEAKER])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def speak_url(text: str, language_code: str = "hi-IN") -> str | None:
    key = cache_key(text, language_code)
    path = CACHE_DIR / f"{key}.wav"
    if path.exists():
        return f"{CACHE_URL}/{key}.wav"
    try:
        audio = sarvam_client.text_to_speech(text, language_code)
    except sarvam_client.AIUnavailable:
        return None
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(audio)
    tmp.replace(path)
    return f"{CACHE_URL}/{key}.wav"
