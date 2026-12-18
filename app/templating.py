"""Jinja2 setup and display filters."""

import hashlib
import re
from datetime import date, datetime

from fastapi.templating import Jinja2Templates
from markupsafe import Markup, escape

from app.clock import now_ist
from app.config import ROOT_DIR
from app.money import format_inr, format_inr_short, group_inr
from app.services.views import days_ago_label

templates = Jinja2Templates(directory=ROOT_DIR / "app" / "templates")

# Avatar colours: (background, text). Picked by a stable hash of the name.
AVATAR_PALETTE = [
    ("#E8F8FE", "#00648A"),
    ("#EEF2FF", "#3538CD"),
    ("#FDF2FA", "#C11574"),
    ("#ECFDF3", "#067647"),
    ("#FFF6E5", "#9A5B00"),
    ("#F4F3FF", "#5925DC"),
    ("#FEF3F2", "#B42318"),
    ("#F0F9FF", "#026AA2"),
]


def initials(name: str) -> str:
    words = [w for w in name.replace("(", " ").split() if w[0].isalpha()]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def avatar_colors(name: str) -> tuple[str, str]:
    digest = hashlib.md5(name.encode("utf-8")).digest()
    return AVATAR_PALETTE[digest[0] % len(AVATAR_PALETTE)]


def sparkline_path(values: list[int], width: int = 120, height: int = 36) -> str:
    """SVG polyline points for a small sparkline."""
    if not values:
        return ""
    top = max(values) or 1
    step = width / max(1, len(values) - 1)
    pts = [f"{i * step:.1f},{height - (v / top) * (height - 4) - 2:.1f}" for i, v in enumerate(values)]
    return " ".join(pts)


def when(value: datetime | date) -> str:
    today = now_ist().date()
    d = value.date() if isinstance(value, datetime) else value
    label = days_ago_label(d, today)
    if isinstance(value, datetime) and label in ("aaj", "kal"):
        return f"{label}, {value.strftime('%I:%M %p').lstrip('0').lower()}"
    return label


def short_date(value: date) -> str:
    return value.strftime("%d %b").lstrip("0")


URL_RE = re.compile(r"(https?://[^\s<]+)")


def linkify(text: str) -> Markup:
    """Escape the text, then turn URLs into links that open in the same frame."""
    escaped = str(escape(text))
    return Markup(
        URL_RE.sub(r'<a href="\1" class="font-medium text-[#027EB5] underline underline-offset-2">\1</a>', escaped)
    )


def clock_time(value: datetime) -> str:
    return value.strftime("%I:%M %p").lstrip("0").lower()


def day_label(value: datetime) -> str:
    n = (now_ist().date() - value.date()).days
    if n <= 0:
        return "Today"
    if n == 1:
        return "Yesterday"
    return value.strftime("%d %b %Y").lstrip("0")


templates.env.filters.update(
    linkify=linkify,
    clock_time=clock_time,
    day_label=day_label,
    inr=format_inr,
    inr_short=format_inr_short,
    group_inr=group_inr,
    initials=initials,
    avatar_colors=avatar_colors,
    sparkline=sparkline_path,
    when=when,
    short_date=short_date,
)
