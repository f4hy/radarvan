"""Wrapped: cookie-identified like voting, so not behind the API key."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException

from .. import wrapped
from ..api_types import PlayerName, PlayerWrapped, WrappedStatus
from ..db import User
from ..dependencies import IS_DEV, get_current_user

router = APIRouter(prefix="/api/wrapped", tags=["wrapped"])


@router.get("")
def get_wrapped_status(
    user: User | None = Depends(get_current_user),
) -> WrappedStatus:
    return WrappedStatus(
        year=wrapped.YEAR,
        players=wrapped.players(),
        opens_at=wrapped.OPENS_AT,
        can_open_others=IS_DEV
        or (user is not None and datetime.now(UTC) >= wrapped.OPENS_AT),
    )


@router.get("/{player}")
def get_wrapped(
    player: PlayerName, user: User | None = Depends(get_current_user)
) -> PlayerWrapped:
    # Dev opens everything, so the cards can be reviewed without logging in.
    if not IS_DEV:
        if user is None:
            raise HTTPException(status_code=401, detail="Log in to see your Wrapped")
        if not wrapped.may_open(player, user.player_name, datetime.now(UTC)):
            raise HTTPException(
                status_code=403, detail="Other players' Wrapped opens on Christmas Day"
            )
    data = wrapped.load(player)
    if data is None:
        raise HTTPException(status_code=404, detail=f"No Wrapped for {player}")
    return data
