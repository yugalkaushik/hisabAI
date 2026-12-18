"""Soundbox announcements (rule R17: amount only, never a balance or a name)."""

from app.events import publish
from app.services import tts
from app.services.matching import soundbox_line


def announce(amount: int, matched: bool) -> None:
    """Make the audio (cached, or the browser voice as fallback), then tell the Soundbox panel.

    Meant to run as a background task so the payment request returns at once.
    """
    line = soundbox_line(amount, matched)
    line["audio_url"] = tts.speak_url(line["speak"], "hi-IN")
    publish("soundbox.say", **line)
