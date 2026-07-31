"""Data types persisted by the non-responder service.

The store keeps three collections on disk: the reply configuration, the list of
people to deflect, and a log of every non-response that has been dispatched.
"""

from typing import Any, Literal

from imbue.imbue_common.frozen_model import FrozenModel
from imbue.imbue_common.ids import RandomId
from pydantic import Field


class PersonId(RandomId):
    """Unique identifier for a person on the deflection list."""


class LogEntryId(RandomId):
    """Unique identifier for a dispatched non-response log entry."""


Channel = Literal["slack", "email"]


class Person(FrozenModel):
    """Someone whose Slack DMs and/or emails receive an automatic non-response."""

    id: PersonId = Field(description="Stable identifier for this person")
    name: str = Field(description="Display name shown in the UI")
    slack_user_id: str | None = Field(
        default=None, description="Resolved Slack user id (e.g. U0123ABC)"
    )
    slack_handle: str | None = Field(
        default=None, description="Slack handle as typed, for display"
    )
    email: str | None = Field(default=None, description="Email address to match on")
    added_at: float = Field(
        description="Unix timestamp when added; only later messages are deflected"
    )


class ReplyConfig(FrozenModel):
    """The standing reply and which channels are actively watched."""

    reply_text: str = Field(
        default="Thanks, noted.",
        description="The non-response sent to everyone on the list",
    )
    slack_enabled: bool = Field(
        default=True, description="Whether Slack DMs are watched"
    )
    email_enabled: bool = Field(default=True, description="Whether email is watched")


class LogEntry(FrozenModel):
    """A record of one non-response that was sent, preserving the original message."""

    id: LogEntryId = Field(description="Stable identifier for this log entry")
    channel: Channel = Field(description="Which channel the message arrived on")
    person_id: PersonId | None = Field(
        default=None, description="The person this reply went to, if still on the list"
    )
    person_name: str = Field(description="Name of the sender at the time of the reply")
    excerpt: str = Field(description="Short quote of what they wrote")
    reply_text: str = Field(description="The non-response that was sent")
    timestamp: float = Field(description="Unix timestamp when the reply was dispatched")
    source_url: str | None = Field(
        default=None, description="Link back to the original message in Slack/Gmail"
    )
    raw: dict[str, Any] = Field(
        default_factory=dict, description="Raw upstream payload of the original message"
    )


class WatcherState(FrozenModel):
    """Cursors and dedup markers so the watcher never re-processes a message."""

    slack_cursors: dict[str, float] = Field(
        default_factory=dict, description="Latest seen ts per Slack DM channel"
    )
    responded_slack_channels: list[str] = Field(
        default_factory=list, description="Slack DM channels already replied to"
    )
    gmail_cursor: float = Field(
        default=0.0,
        description="Latest seen internalDate (seconds) across watched email",
    )
    responded_gmail_threads: list[str] = Field(
        default_factory=list, description="Gmail threads already replied to"
    )
    processed_gmail_message_ids: list[str] = Field(
        default_factory=list, description="Gmail message ids already handled"
    )
