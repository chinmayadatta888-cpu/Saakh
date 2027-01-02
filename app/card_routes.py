"""Addresses for the cards, the simulated SMS thread, the business card and the sample shop."""

import logging
import re

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel, Field

from app import card_page, card_urls, cards, identity, sample_business
from app.card_text import TEXT

LOG = logging.getLogger(__name__)
router = APIRouter()
limiter = cards.Limiter(60, 60)  # Openings of cards from one address in a minute, wrong links included.


class HideTokens(logging.Filter):
    """The access log shows that a card was opened, never which one."""

    _SECRET = re.compile(r"(/[cb]/)[^\s?]+")

    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(self._SECRET.sub(r"\1***", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(HideTokens())


class Owner(BaseModel):
    browser_token: str = Field(min_length=24, max_length=200)


class ReadRequest(Owner):
    up_to: int = Field(ge=0, le=2 ** 53)


class CardItem(BaseModel):
    item: str = Field(min_length=1, max_length=200)
    show_price: bool = False


class ApproveRequest(Owner):
    name: str = Field("", max_length=cards.MAX_NAME)
    area: str = Field("", max_length=cards.MAX_NAME)
    items: list[CardItem] = Field(default_factory=list, max_length=cards.MAX_ITEMS)


def _founder(request):
    return identity.identify_or_create("browser", browser_token=request.browser_token)


def _base(request):
    return card_urls.address(card_urls.listening_port(request))


def _page(html, status=200):
    return HTMLResponse(html, status_code=status, headers=card_page.HEADERS)


def _blocked(request):
    if limiter.allow(request.client.host if request.client else "unknown"):
        return None
    return _page(card_page.message("en-IN", card_page.BUSY), 429)


@router.get("/c/{token}", include_in_schema=False)
def private_card(token: str, request: Request):
    blocked = _blocked(request)
    if blocked:
        return blocked
    card = cards.find(token)
    if card is None:
        return _page(card_page.message("en-IN", card_page.NOT_FOUND), 404)
    if card["expired"]:
        return _page(card_page.message(card["language"], TEXT[card["language"]]["expired"]), 410)
    base, local_only = _base(request)
    return _page(card_page.render(cards.view(card), f"{base}/c/{token}", local_only))


@router.get("/b/{slug}", include_in_schema=False)
def public_business_card(slug: str, request: Request):
    blocked = _blocked(request)
    if blocked:
        return blocked
    row = cards.business_card(slug=slug)
    if row is None:
        return _page(card_page.message("en-IN", card_page.NOT_FOUND), 404)
    base, local_only = _base(request)
    return _page(card_page.render(cards.public_view(row), f"{base}/b/{slug}", local_only))


@router.post("/api/messages")
def message_thread(owner: Owner, request: Request):
    founder = _founder(owner)
    base, local_only = _base(request)
    found = cards.messages(founder["id"], base)
    return {"ok": True, "messages": found, "unread": sum(m["unread"] for m in found), "local_only": local_only}


@router.post("/api/messages/read")
def messages_read(owner: ReadRequest):
    cards.mark_read(_founder(owner)["id"], owner.up_to)
    return {"ok": True}


def _business_state(founder_id):
    published = cards.business_card(founder_id)
    return {"ok": True, "draft": cards.business_draft(founder_id), "published": published and published["content"],
            "path": published and f"/b/{published['slug']}"}


@router.post("/api/business-card")
def business_state(owner: Owner):
    return _business_state(_founder(owner)["id"])


@router.post("/api/business-card/approve")
def business_approve(approved: ApproveRequest):
    founder = _founder(approved)
    cards.approve_business(founder["id"], founder["language"], name=approved.name, area=approved.area,
                           items=[item.model_dump() for item in approved.items])
    return _business_state(founder["id"])


@router.post("/api/business-card/stop")
def business_stop(owner: Owner):
    founder = _founder(owner)
    cards.unpublish_business(founder["id"])
    return _business_state(founder["id"])


@router.post("/api/sample-business")
def load_sample(owner: Owner):
    """Fill an empty persona with the synthetic shop. Real records are never mixed with it."""
    founder = _founder(owner)
    loaded = sample_business.load(founder["id"], founder["language"])
    LOG.info("Sample business loaded=%s", loaded)
    return JSONResponse({"ok": True, "loaded": loaded})
