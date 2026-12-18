"""Pay links: one per reminder, opened by the customer to pay the shop (demo payment page)."""

import secrets

from sqlmodel import Session

from app.config import settings
from app.models import PayLink, PayLinkStatus
from app.services.khata import customer_status


def pay_link_url(token: str) -> str:
    return f"{settings.BASE_URL.rstrip('/')}/pay/{token}"


def create_pay_link(session: Session, merchant_id: int, customer_id: int, amount: int) -> PayLink:
    link = PayLink(merchant_id=merchant_id, customer_id=customer_id, token=secrets.token_urlsafe(16), amount=amount)
    session.add(link)
    session.flush()
    return link


def amount_due(session: Session, link: PayLink) -> int:
    """What the pay page asks for: the link amount, or less if part of it was paid already."""
    if link.status != PayLinkStatus.OPEN:
        return 0
    balance = customer_status(session, link.customer_id).balance
    return max(0, min(link.amount, balance))


def expire(session: Session, link: PayLink | None) -> None:
    if link is not None and link.status == PayLinkStatus.OPEN:
        link.status = PayLinkStatus.EXPIRED
        session.add(link)

