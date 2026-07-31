import base64
import json
from typing import Any

import pytest

from non_responder import gmail_client
from non_responder.latchkey import NonResponderError
from non_responder.testing import FakeLatchkey


def _b64url(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


# A realistic Gmail users.messages.get (format=full) payload: multipart/alternative with
# both a text/plain and a text/html part, base64url-encoded, plus the headers we read.
_FULL_MESSAGE_FIXTURE: dict[str, Any] = {
    "id": "18e0abc",
    "threadId": "18e0thread",
    "internalDate": "1700000000000",
    "snippet": "Can you review this by Friday?",
    "payload": {
        "mimeType": "multipart/alternative",
        "headers": [
            {"name": "From", "value": "Alice Example <Alice@Example.COM>"},
            {"name": "Subject", "value": "Quick question"},
            {"name": "Message-ID", "value": "<abc123@mail.example.com>"},
            {"name": "References", "value": "<prior@mail.example.com>"},
        ],
        "parts": [
            {
                "mimeType": "text/plain",
                "body": {"data": _b64url("Can you review this by Friday?")},
            },
            {
                "mimeType": "text/html",
                "body": {"data": _b64url("<p>Can you review this by Friday?</p>")},
            },
        ],
    },
}


def _install(monkeypatch: pytest.MonkeyPatch, fake: FakeLatchkey) -> None:
    monkeypatch.setattr(gmail_client, "latchkey_curl", fake.curl)


def test_call_raises_on_gmail_error_body(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(
        queue=[{"error": {"code": 403, "message": "Insufficient Permission"}}]
    )
    _install(monkeypatch, fake)
    with pytest.raises(NonResponderError, match="Insufficient Permission"):
        gmail_client.get_profile_email()


def test_get_profile_email_returns_address(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"emailAddress": "me@example.com"}])
    _install(monkeypatch, fake)
    assert gmail_client.get_profile_email() == "me@example.com"


def test_get_profile_email_raises_when_address_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(queue=[{}])
    _install(monkeypatch, fake)
    with pytest.raises(NonResponderError):
        gmail_client.get_profile_email()


def test_get_message_parses_full_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[_FULL_MESSAGE_FIXTURE])
    _install(monkeypatch, fake)

    message = gmail_client.get_message("18e0abc")

    assert message["thread_id"] == "18e0thread"
    assert message["from_name"] == "Alice Example"
    # Address must be lowercased so it matches the stored list entry.
    assert message["from_email"] == "alice@example.com"
    assert message["subject"] == "Quick question"
    assert message["message_id_header"] == "<abc123@mail.example.com>"
    assert message["references"] == "<prior@mail.example.com>"
    # internalDate is milliseconds upstream; we expose seconds.
    assert message["internal_date"] == 1700000000.0
    assert message["body_text"] == "Can you review this by Friday?"
    assert message["body_html"] == "<p>Can you review this by Friday?</p>"


def test_list_inbound_messages_builds_query_and_returns_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "messages": [
                    {"id": "m1", "threadId": "t1"},
                    {"id": "m2", "threadId": "t2"},
                ]
            }
        ]
    )
    _install(monkeypatch, fake)

    result = gmail_client.list_inbound_messages(
        ["alice@example.com", "bob@example.com"]
    )

    assert result == [{"id": "m1", "threadId": "t1"}, {"id": "m2", "threadId": "t2"}]
    query = fake.calls[0]["url"]
    assert "in%3Ainbox" in query
    assert "from%3Aalice%40example.com" in query
    assert "from%3Abob%40example.com" in query


def test_list_inbound_messages_short_circuits_on_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(queue=[])
    _install(monkeypatch, fake)
    assert gmail_client.list_inbound_messages([]) == []
    assert fake.calls == []


def test_send_reply_prefixes_subject_and_sets_threading_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(queue=[{"id": "sent1", "threadId": "t1"}])
    _install(monkeypatch, fake)

    gmail_client.send_reply(
        to_email="alice@example.com",
        subject="Quick question",
        in_reply_to="<abc123@mail.example.com>",
        references="<prior@mail.example.com>",
        thread_id="t1",
        body_text="Thanks, noted.",
    )

    call = fake.calls[0]
    assert call["method"] == "POST"
    assert call["json_body"]["threadId"] == "t1"
    raw_bytes = base64.urlsafe_b64decode(call["json_body"]["raw"])
    raw_text = raw_bytes.decode("utf-8")
    # A bare subject is prefixed with "Re: " since this is a reply.
    assert "Subject: Re: Quick question" in raw_text
    assert "In-Reply-To: <abc123@mail.example.com>" in raw_text
    assert "<prior@mail.example.com> <abc123@mail.example.com>" in raw_text
    assert "Thanks, noted." in raw_text


def test_send_reply_does_not_double_prefix_re(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"id": "sent1", "threadId": "t1"}])
    _install(monkeypatch, fake)

    gmail_client.send_reply(
        to_email="alice@example.com",
        subject="Re: Quick question",
        in_reply_to="<abc123@mail.example.com>",
        references="",
        thread_id="t1",
        body_text="Thanks, noted.",
    )

    raw_text = base64.urlsafe_b64decode(fake.calls[0]["json_body"]["raw"]).decode(
        "utf-8"
    )
    assert "Subject: Re: Quick question" in raw_text
    assert "Subject: Re: Re:" not in raw_text


def test_archive_message_removes_inbox_label(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"id": "m1"}])
    _install(monkeypatch, fake)

    gmail_client.archive_message("m1")

    call = fake.calls[0]
    assert call["method"] == "POST"
    assert call["url"].endswith("/messages/m1/modify")
    assert call["json_body"] == {"removeLabelIds": ["INBOX"]}


def test_message_url_points_at_thread() -> None:
    assert gmail_client.message_url("t1") == "https://mail.google.com/mail/u/0/#all/t1"


def test_call_surfaces_latchkey_permission_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # latchkey itself can return a top-level {"error": "..."} string body on a grant failure.
    fake = FakeLatchkey(queue=[{"error": "missing grant for google-gmail-send"}])
    _install(monkeypatch, fake)
    with pytest.raises(NonResponderError, match="missing grant"):
        gmail_client.archive_message("m1")


def test_fixture_is_valid_json() -> None:
    # Guard against accidental corruption of the parse fixture.
    assert json.loads(json.dumps(_FULL_MESSAGE_FIXTURE))["id"] == "18e0abc"
