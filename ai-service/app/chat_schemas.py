import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

CHAT_TEXT_MAX_LENGTH = 4000
ChatText = Annotated[
    str, StringConstraints(min_length=1, max_length=CHAT_TEXT_MAX_LENGTH)
]
UUID_TEXT = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


class ChatInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    conversation_id: UUID | None = None
    content: ChatText
    confirm_proposal_id: UUID | None = None

    @field_validator("conversation_id", "confirm_proposal_id", mode="before")
    @classmethod
    def validate_optional_id(cls, value: object) -> UUID:
        # Missing fields use the default. The wire contract requires UUIDs when present.
        if isinstance(value, UUID):
            return value
        if not isinstance(value, str) or UUID_TEXT.fullmatch(value) is None:
            raise ValueError("Expected a UUID in canonical text form.")
        return UUID(value)

    @field_validator("content")
    @classmethod
    def validate_content(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Expected a non-blank message.")
        return value


class ChatCitation(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    source_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    source_version: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    locator: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    content_sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class ChatReply(BaseModel):
    """Stateless success subset of the shared InternalChatReply schema."""

    model_config = ConfigDict(strict=True, extra="forbid")

    conversation_id: UUID
    message_id: UUID
    reply: ChatText
    status: Literal["mock", "answered", "needs_confirmation", "safety", "unavailable"]
    proposal: None
    citations: tuple[ChatCitation, ...] = ()

    @field_validator("citations")
    @classmethod
    def citation_count(
        cls, value: tuple[ChatCitation, ...]
    ) -> tuple[ChatCitation, ...]:
        if len(value) > 5:
            raise ValueError("At most five citations are supported.")
        return value


class MockChatReply(ChatReply):
    status: Literal["mock"]
