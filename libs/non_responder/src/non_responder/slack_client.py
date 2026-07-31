"""Slack Web API calls, made through latchkey with the user's session token.

Only the handful of endpoints the non-responder needs: listing the user's DM
channels, reading recent history, sending a reply, fetching a permalink, closing
(archiving) a DM, and looking up workspace members to resolve a typed name or
handle into a stable Slack user id.
"""

from typing import Any

from non_responder.latchkey import NonResponderError, latchkey_curl

_API = "https://slack.com/api"


def _call(
    url: str, *, method: str = "GET", json_body: dict[str, Any] | None = None
) -> dict[str, Any]:
    response = latchkey_curl(url, method=method, json_body=json_body)
    if not response.get("ok"):
        raise NonResponderError(
            f"Slack API error for {url}: {response.get('error', 'unknown')}"
        )
    return response


def get_dm_channels_by_user() -> dict[str, str]:
    """Return a mapping of Slack user id -> direct-message channel id."""
    mapping: dict[str, str] = {}
    cursor = ""
    has_more = True
    while has_more:
        url = f"{_API}/conversations.list?types=im&limit=200"
        if cursor:
            url = f"{url}&cursor={cursor}"
        response = _call(url)
        for channel in response.get("channels", []):
            user_id = channel.get("user")
            channel_id = channel.get("id")
            if user_id and channel_id:
                mapping[user_id] = channel_id
        cursor = response.get("response_metadata", {}).get("next_cursor", "")
        has_more = bool(cursor)
    return mapping


def get_history_since(
    channel_id: str, oldest: float, limit: int = 50
) -> list[dict[str, Any]]:
    """Return messages in a channel at or after ``oldest`` (Slack ts, seconds)."""
    url = f"{_API}/conversations.history?channel={channel_id}&oldest={oldest}&limit={limit}"
    response = _call(url)
    messages: list[dict[str, Any]] = response.get("messages", [])
    return messages


def post_message(channel_id: str, text: str) -> str:
    """Send a message to a channel and return its ts."""
    response = _call(
        f"{_API}/chat.postMessage",
        method="POST",
        json_body={"channel": channel_id, "text": text},
    )
    ts = response.get("ts")
    if not ts:
        raise NonResponderError("Slack chat.postMessage returned no ts")
    return str(ts)


def get_permalink(channel_id: str, message_ts: str) -> str | None:
    """Return a permalink to a specific message, or None if unavailable."""
    try:
        response = _call(
            f"{_API}/chat.getPermalink?channel={channel_id}&message_ts={message_ts}"
        )
    except NonResponderError:
        return None
    return response.get("permalink")


def close_dm(channel_id: str) -> None:
    """Close (archive from the sidebar) a direct-message channel."""
    _call(
        f"{_API}/conversations.close", method="POST", json_body={"channel": channel_id}
    )


def list_members() -> list[dict[str, Any]]:
    """Return all non-deleted, non-bot workspace members with an email and name."""
    members: list[dict[str, Any]] = []
    cursor = ""
    has_more = True
    while has_more:
        url = f"{_API}/users.list?limit=200"
        if cursor:
            url = f"{url}&cursor={cursor}"
        response = _call(url)
        for member in response.get("members", []):
            if member.get("deleted") or member.get("is_bot"):
                continue
            members.append(member)
        cursor = response.get("response_metadata", {}).get("next_cursor", "")
        has_more = bool(cursor)
    return members


def resolve_person(query: str) -> dict[str, str] | None:
    """Resolve a typed name or @handle to a member dict {id, handle, name}.

    Matches against username, display name, and real name, case-insensitively.
    Returns None if there is no unambiguous single match.
    """
    needle = query.lstrip("@").strip().lower()
    if not needle:
        return None
    matches: list[dict[str, str]] = []
    for member in list_members():
        profile = member.get("profile", {})
        candidates = {
            str(member.get("name", "")).lower(),
            str(profile.get("display_name", "")).lower(),
            str(profile.get("real_name", "")).lower(),
        }
        candidates.discard("")
        if needle in candidates or any(needle == candidate for candidate in candidates):
            matches.append(
                {
                    "id": str(member.get("id", "")),
                    "handle": str(
                        profile.get("display_name") or member.get("name") or ""
                    ),
                    "name": str(profile.get("real_name") or member.get("name") or ""),
                }
            )
    if len(matches) == 1:
        return matches[0]
    return None
