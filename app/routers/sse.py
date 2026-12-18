"""GET /events: one SSE stream of {type, data} JSON events.

The demo stage holds one connection and forwards events to its iframes, so the browser's
per-host connection limit is not used up. Pages opened on their own connect directly.
"""

import json

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse

from app.events import bus

router = APIRouter(tags=["events"])


@router.get("/events")
async def events(request: Request) -> EventSourceResponse:
    async def stream():
        yield {"data": json.dumps({"type": "hello", "data": {}})}
        async for event in bus.subscribe():
            if await request.is_disconnected():
                break
            yield {"data": json.dumps(event, ensure_ascii=False)}

    return EventSourceResponse(stream(), ping=15)
