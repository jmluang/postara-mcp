"""Structured MCP result models for the Postara tools."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class PostaraResult(BaseModel):
    """Allow forward-compatible REST fields while publishing a useful schema."""

    model_config = ConfigDict(extra="allow")


class MailboxHealth(PostaraResult):
    status: str
    checked_at: str | None = None
    detail: str | None = None


class MailboxSummary(PostaraResult):
    name: str
    api_path: str | None = None
    email: str | None = None
    provider: str | None = None
    health: MailboxHealth | None = None


class MailboxListResult(PostaraResult):
    mailboxes: list[MailboxSummary]


class FolderSummary(PostaraResult):
    native_name: str
    semantic_name: str | None = None
    delimiter: str | None = None
    flags: list[str] = Field(default_factory=list)


class FolderListResult(PostaraResult):
    mailbox_id: int | None = None
    mailbox_name: str | None = None
    folders: list[FolderSummary]


class MessageSummary(PostaraResult):
    uid: str
    subject: str | None = None
    from_address: str | None = None
    date: str | None = None
    seen: bool
    has_attachments: bool


class MessageListResult(PostaraResult):
    mailbox_id: int | None = None
    mailbox_name: str | None = None
    folder: str
    messages: list[MessageSummary]
    next_cursor: str | None = None


class MessageDetail(PostaraResult):
    uid: str
    subject: str | None = None
    from_address: str | None = None
    date: str | None = None
    seen: bool
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    text: str | None = None
    html: str | None = None
    body_format: Literal["readable", "text", "html", "both"]
    available_body_formats: list[Literal["readable", "text", "html"]]
    body_characters: dict[str, int]
    text_source: Literal["plain", "html", "none"]
    image_count: int = Field(ge=0)
    remote_image_count: int = Field(ge=0)
    blocked_remote_images: bool
    content_truncated: bool
    untrusted_content: bool = True


class MessageResult(PostaraResult):
    mailbox_id: int | None = None
    mailbox_name: str | None = None
    message: MessageDetail


class SeenResult(PostaraResult):
    mailbox_id: int | None = None
    mailbox_name: str | None = None
    uid: str
    seen: bool
