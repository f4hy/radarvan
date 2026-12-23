"""LLM-generated matchup commentary."""

from __future__ import annotations

from pydantic import BaseModel, Field, ConfigDict


class MatchupCommentaryResponse(BaseModel):
    """``pending`` while generation runs in the background; poll until it clears."""

    commentary: str | None = None
    pending: bool = False


class MatchupCommentaryPromptPreview(BaseModel):
    """The exact prompt the active LLM provider would get, for free inspection."""

    model_config = ConfigDict(populate_by_name=True)

    system: str
    user_message: str = Field(alias="userMessage")
    system_chars: int = Field(alias="systemChars")
    user_message_chars: int = Field(alias="userMessageChars")
