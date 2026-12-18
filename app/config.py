"""App settings, read from .env. Model ids are config values, never constants in code."""

import ipaddress
import logging
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT_DIR / ".env", extra="ignore")

    # Sarvam
    SARVAM_API_KEY: str = ""
    SARVAM_STT_MODEL: str = "saaras:v4"
    SARVAM_STT_MODE: str = "transcribe"
    SARVAM_TTS_MODEL: str = "bulbul:v3"
    SARVAM_TTS_SPEAKER: str = "shubh"
    SARVAM_LLM_FAST: str = "sarvam-105b-conversations"
    SARVAM_LLM_SMART: str = "sarvam-105b"
    SARVAM_DOC_LANGUAGE: str = "hi-IN"
    SCAN_TIMEOUT_SECONDS: int = 60
    # "parse" (Document AI Parse, then the FAST model makes rows) or "extract" (Document AI Extract)
    SCAN_PIPELINE: str = "parse"
    # In fixtures mode, show the "reading" state this long so the flow looks the same
    SCAN_DEMO_DELAY_SECONDS: float = 1.2

    # WhatsApp Cloud API (optional)
    WHATSAPP_TOKEN: str = ""
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_VERIFY_TOKEN: str = "hisabai-verify"
    WHATSAPP_API_VERSION: str = "v23.0"
    WHATSAPP_TEMPLATE_NAME: str = ""
    WHATSAPP_TEMPLATE_LANG: str = "hi"

    # App
    BASE_URL: str = "http://localhost:8000"
    DEMO_MODE: bool = False
    # false (default): start with only your shop, no made-up customers, and never show sample AI
    # results. true: the sample shop from docs/context.md section 4 for rehearsing the demo script.
    SAMPLE_DATA: bool = False
    # Add a small, synthetic showcase to the existing shop at startup; never replaces user rows.
    SHOWCASE_DATA: bool = False
    # Force reminder delivery to stay in-app even if live WhatsApp credentials are configured.
    SIMULATED_REMINDERS: bool = False
    SIMULATED_PAYMENTS: bool = False
    SHOP_NAME: str = "Meri Dukaan"
    OWNER_NAME: str = ""
    SHOP_CITY: str = ""
    AUTO_BATCH: bool = False
    FAKE_NOW: str = ""
    DEMO_CUSTOMER_PHONE: str = ""
    TIMEZONE: str = "Asia/Kolkata"
    QUIET_HOURS_START: int = 21
    QUIET_HOURS_END: int = 9
    DATABASE_URL: str = f"sqlite:///{(ROOT_DIR / 'hisabai.db').as_posix()}"

    @field_validator("FAKE_NOW")
    @classmethod
    def _fake_now_is_a_time(cls, v: str) -> str:
        """A FAKE_NOW that is not an ISO date and time is ignored (with a warning), not a crash."""
        v = v.strip()
        if not v:
            return ""
        try:
            datetime.fromisoformat(v)
        except ValueError:
            logging.getLogger(__name__).warning("FAKE_NOW in .env is not a date and time (e.g. 2026-12-18T18:30); ignoring it")
            return ""
        return v

    @property
    def ai_live(self) -> bool:
        """True when real Sarvam calls should be made."""
        return bool(self.SARVAM_API_KEY) and not self.DEMO_MODE

    @property
    def ai_mode(self) -> str:
        if self.ai_live:
            return "live"
        return "fixtures" if self.SAMPLE_DATA else "unavailable"

    @property
    def whatsapp_live(self) -> bool:
        return bool(self.WHATSAPP_TOKEN and self.WHATSAPP_PHONE_NUMBER_ID and self.WHATSAPP_TEMPLATE_NAME)

    @property
    def whatsapp_ready(self) -> bool:
        """A usable sender needs complete credentials and an externally reachable HTTPS base URL."""
        if not self.whatsapp_live:
            return False
        parsed = urlsplit(self.BASE_URL)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or not host or host == "localhost" or host.endswith(".localhost"):
            return False
        try:
            if not ipaddress.ip_address(host).is_global:
                return False
        except ValueError:
            pass
        return True

    @property
    def simulated_payments_enabled(self) -> bool:
        return self.DEMO_MODE or self.SAMPLE_DATA or self.SIMULATED_PAYMENTS

    @property
    def simulated_reminders_enabled(self) -> bool:
        return self.simulated_payments_enabled or self.SIMULATED_REMINDERS

    @property
    def whatsapp_test_send_ready(self) -> bool:
        return self.whatsapp_ready and not self.DEMO_MODE and self.SIMULATED_PAYMENTS and bool(self.DEMO_CUSTOMER_PHONE)

    @property
    def whatsapp_mode(self) -> str:
        if self.DEMO_MODE or self.SAMPLE_DATA or self.SIMULATED_REMINDERS:
            return "simulated"
        if self.whatsapp_test_send_ready:
            return "live"
        if self.simulated_payments_enabled:
            return "simulated"
        return "unavailable"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
