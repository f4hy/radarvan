"""Turning phone and browser notifications on and off; no login needed."""

from fastapi import APIRouter, Depends, HTTPException

from .. import push
from ..api_types import PushConfig, PushSubscribeRequest, PushUnsubscribeRequest
from ..dependencies import get_push_subscription_repo
from ..repositories import PushSubscriptionRepo, PushTarget

router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/config")
def push_config() -> PushConfig:
    """The key a browser needs to subscribe."""
    return PushConfig(public_key=push.public_key())


@router.post("/subscribe", status_code=204)
def subscribe(
    req: PushSubscribeRequest,
    repo: PushSubscriptionRepo = Depends(get_push_subscription_repo),
) -> None:
    """Send this browser every announcement from now on."""
    if push.public_key() is None:
        raise HTTPException(status_code=503, detail="Notifications are not set up")
    repo.save(PushTarget(req.endpoint, req.p256dh, req.auth))


@router.post("/unsubscribe", status_code=204)
def unsubscribe(
    req: PushUnsubscribeRequest,
    repo: PushSubscriptionRepo = Depends(get_push_subscription_repo),
) -> None:
    """Stop sending to this browser."""
    # The endpoint is an unguessable URL only that browser knows, so it is proof enough.
    repo.remove([req.endpoint])
