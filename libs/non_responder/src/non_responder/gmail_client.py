"""Gmail API calls, made through latchkey with the user's session token.

Only what the non-responder needs: find recent inbound mail from a set of
addresses, read a message (headers + body), send a threaded reply, and archive
(remove from the inbox) a message once it has been deflected.
"""

import base64
import email.utils
import urllib.parse
from email.message import EmailMessage
from typing import Any

from non_responder.latchkey import NonResponderError, latchkey_curl

_API = "https://gmail.googleapis.com/gmail/v1/users/me"


def _call(
    url: str, *, method: str = "GET", json_body: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call the Gmail API and raise on any API-level error.

    latchkey surfaces permission failures as a JSON ``{"error": ...}`` body with a
    zero exit code, and Gmail itself nests failures under ``{"error": {...}}``;
    both must become a :class:`NonResponderError` so a failed send or archive is
    never silently ignored.
    """
    response = latchkey_curl(url, method=method, json_body=json_body)
    error = response.get("error")
    if error is not None:
        message = error.get("message") if isinstance(error, dict) else error
        raise NonResponderError(f"Gmail API error for {url}: {message}")
    return response


def get_profile_email() -> str:
    response = _call(f"{_API}/profile")
    address = response.get("emailAddress")
    if not address:
        raise NonResponderError(f"Gmail profile returned no address: {response}")
    return str(address)


def _decode_body(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")


def _extract_bodies(payload: dict[str, Any]) -> tuple[str, str]:
    """Walk a Gmail payload tree and return (html_body, text_body)."""
    html_body = ""
    text_body = ""
    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data")
    if body_data:
        decoded = _decode_body(body_data)
        if mime_type == "text/html":
            html_body = decoded
        elif mime_type == "text/plain":
            text_body = decoded
    for part in payload.get("parts", []):
        part_html, part_text = _extract_bodies(part)
        html_body = html_body or part_html
        text_body = text_body or part_text
    return html_body, text_body


def _header(headers: list[dict[str, str]], name: str) -> str:
    for header in headers:
        if header.get("name", "").lower() == name.lower():
            return header.get("value", "")
    return ""


def list_inbound_messages(
    emails: list[str], newer_than_days: int = 2
) -> list[dict[str, str]]:
    """Return [{id, threadId}] for inbox mail from any of ``emails``."""
    if not emails:
        return []
    from_clause = " OR ".join(f"from:{address}" for address in emails)
    query = f"in:inbox newer_than:{newer_than_days}d ({from_clause})"
    encoded = urllib.parse.quote(query)
    response = _call(f"{_API}/messages?q={encoded}&maxResults=50")
    return [
        {"id": item["id"], "threadId": item["threadId"]}
        for item in response.get("messages", [])
    ]


def get_message(message_id: str) -> dict[str, Any]:
    """Fetch and parse a single message into a flat dict of the fields we use."""
    response = _call(f"{_API}/messages/{message_id}?format=full")
    payload = response.get("payload", {})
    headers = payload.get("headers", [])
    from_name, from_email = email.utils.parseaddr(_header(headers, "From"))
    html_body, text_body = _extract_bodies(payload)
    internal_date_ms = int(response.get("internalDate", "0"))
    return {
        "id": message_id,
        "thread_id": response.get("threadId", ""),
        "from_name": from_name,
        "from_email": from_email.lower(),
        "subject": _header(headers, "Subject"),
        "message_id_header": _header(headers, "Message-ID"),
        "references": _header(headers, "References"),
        "internal_date": internal_date_ms / 1000.0,
        "snippet": response.get("snippet", ""),
        "body_html": html_body,
        "body_text": text_body,
    }


def send_reply(
    *,
    to_email: str,
    subject: str,
    in_reply_to: str,
    references: str,
    thread_id: str,
    body_text: str,
) -> None:
    """Send a plain-text reply inside an existing thread."""
    message = EmailMessage()
    message["To"] = to_email
    message["Subject"] = (
        subject if subject.lower().startswith("re:") else f"Re: {subject}"
    )
    if in_reply_to:
        message["In-Reply-To"] = in_reply_to
        message["References"] = (
            (references + " " + in_reply_to).strip() if references else in_reply_to
        )
    message.set_content(body_text)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    _call(
        f"{_API}/messages/send",
        method="POST",
        json_body={"raw": raw, "threadId": thread_id},
    )


def archive_message(message_id: str) -> None:
    """Remove a message from the inbox (Gmail's 'Archive')."""
    _call(
        f"{_API}/messages/{message_id}/modify",
        method="POST",
        json_body={"removeLabelIds": ["INBOX"]},
    )


def message_url(thread_id: str) -> str:
    return f"https://mail.google.com/mail/u/0/#all/{thread_id}"
