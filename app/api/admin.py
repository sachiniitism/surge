import secrets
from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from app.api.dependencies import get_outbox_repo
from app.config import get_settings
from app.core.outbox.repository import OutboxRepository

def require_admin_key(
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Gate for every /admin route: a static key sent as a Bearer token.

    With no key configured the admin API is switched off (503) rather than
    left open. An empty key counts as not configured."""
    key = get_settings().admin_api_key
    if key is None or not key.get_secret_value():
        raise HTTPException(503, "admin API is disabled: no ADMIN_API_KEY configured")

    scheme, _, token = (authorization or "").partition(" ")
    # compare_digest takes the same time however many leading characters match
    if scheme.lower() != "bearer" or not secrets.compare_digest(
        token.encode(), key.get_secret_value().encode()
    ):
        raise HTTPException(
            401,
            "invalid or missing admin credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin_key)]
)

class FailedEventResponse(BaseModel):
    id: UUID
    event_type: str
    pool_id: UUID
    attempts: int
    last_error: str | None
    created_at: datetime

@router.get("/outbox/failed", response_model=list[FailedEventResponse])
async def list_failed(
    outbox: Annotated[OutboxRepository, Depends(get_outbox_repo)],
) -> list[FailedEventResponse]:
    events = await outbox.list_failed()
    return [
        FailedEventResponse(
            id=e.id,
            event_type=e.event_type,
            pool_id=e.pool_id,
            attempts=e.attempts,
            last_error=e.last_error,
            created_at=e.created_at,
        )
        for e in events
    ]

@router.post("/outbox/{event_id}/requeue", status_code=202)
async def requeue(
    event_id: UUID,
    outbox: Annotated[OutboxRepository, Depends(get_outbox_repo)],
) -> dict[str, str]:
    if not await outbox.requeue(event_id):
        raise HTTPException(404, "no failed event with that id")
    return {"status": "requeued"}