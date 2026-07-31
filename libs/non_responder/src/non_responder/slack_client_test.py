from typing import Any

import pytest

from non_responder import slack_client
from non_responder.latchkey import NonResponderError
from non_responder.testing import FakeLatchkey


def _install(monkeypatch: pytest.MonkeyPatch, fake: FakeLatchkey) -> None:
    monkeypatch.setattr(slack_client, "latchkey_curl", fake.curl)


def _member(
    user_id: str, name: str, display_name: str, real_name: str
) -> dict[str, Any]:
    return {
        "id": user_id,
        "name": name,
        "deleted": False,
        "is_bot": False,
        "profile": {"display_name": display_name, "real_name": real_name},
    }


def test_call_raises_on_not_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"ok": False, "error": "invalid_auth"}])
    _install(monkeypatch, fake)
    with pytest.raises(NonResponderError, match="invalid_auth"):
        slack_client.get_history_since("D1", 0.0)


def test_get_dm_channels_by_user_maps_and_paginates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "ok": True,
                "channels": [{"id": "D1", "user": "U1"}],
                "response_metadata": {"next_cursor": "page2"},
            },
            {
                "ok": True,
                "channels": [{"id": "D2", "user": "U2"}],
                "response_metadata": {"next_cursor": ""},
            },
        ]
    )
    _install(monkeypatch, fake)

    mapping = slack_client.get_dm_channels_by_user()

    assert mapping == {"U1": "D1", "U2": "D2"}
    assert "cursor=page2" in fake.calls[1]["url"]


def test_get_history_since_returns_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(
        queue=[{"ok": True, "messages": [{"ts": "200.0", "user": "U1", "text": "hi"}]}]
    )
    _install(monkeypatch, fake)

    messages = slack_client.get_history_since("D1", 100.0)

    assert messages == [{"ts": "200.0", "user": "U1", "text": "hi"}]
    assert "channel=D1" in fake.calls[0]["url"]
    assert "oldest=100.0" in fake.calls[0]["url"]


def test_post_message_returns_ts(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"ok": True, "ts": "12345.6789"}])
    _install(monkeypatch, fake)

    ts = slack_client.post_message("D1", "Thanks, noted.")

    assert ts == "12345.6789"
    assert fake.calls[0]["json_body"] == {"channel": "D1", "text": "Thanks, noted."}


def test_post_message_raises_when_ts_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"ok": True}])
    _install(monkeypatch, fake)
    with pytest.raises(NonResponderError):
        slack_client.post_message("D1", "hi")


def test_get_permalink_returns_link(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"ok": True, "permalink": "https://slack.example/link"}])
    _install(monkeypatch, fake)
    assert slack_client.get_permalink("D1", "200.0") == "https://slack.example/link"


def test_get_permalink_returns_none_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"ok": False, "error": "message_not_found"}])
    _install(monkeypatch, fake)
    assert slack_client.get_permalink("D1", "200.0") is None


def test_close_dm_posts_channel(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(queue=[{"ok": True}])
    _install(monkeypatch, fake)

    slack_client.close_dm("D1")

    assert fake.calls[0]["method"] == "POST"
    assert fake.calls[0]["json_body"] == {"channel": "D1"}


def test_list_members_filters_bots_and_deleted(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "ok": True,
                "members": [
                    _member("U1", "alice", "Alice", "Alice Example"),
                    {"id": "U2", "name": "botty", "is_bot": True, "profile": {}},
                    {"id": "U3", "name": "gone", "deleted": True, "profile": {}},
                ],
                "response_metadata": {"next_cursor": ""},
            }
        ]
    )
    _install(monkeypatch, fake)

    members = slack_client.list_members()

    assert [member["id"] for member in members] == ["U1"]


def test_resolve_person_single_match_by_real_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "ok": True,
                "members": [_member("U1", "alice", "Alice", "Alice Example")],
                "response_metadata": {"next_cursor": ""},
            }
        ]
    )
    _install(monkeypatch, fake)

    match = slack_client.resolve_person("Alice Example")

    assert match == {"id": "U1", "handle": "Alice", "name": "Alice Example"}


def test_resolve_person_matches_handle_with_at_sign(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "ok": True,
                "members": [_member("U1", "alice", "aliced", "Alice Example")],
                "response_metadata": {"next_cursor": ""},
            }
        ]
    )
    _install(monkeypatch, fake)

    match = slack_client.resolve_person("@aliced")

    assert match is not None
    assert match["id"] == "U1"


def test_resolve_person_returns_none_when_ambiguous(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "ok": True,
                "members": [
                    _member("U1", "sam", "Sam", "Sam Smith"),
                    _member("U2", "sammy", "Sam", "Sam Jones"),
                ],
                "response_metadata": {"next_cursor": ""},
            }
        ]
    )
    _install(monkeypatch, fake)

    assert slack_client.resolve_person("Sam") is None


def test_resolve_person_returns_none_when_no_match(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeLatchkey(
        queue=[
            {
                "ok": True,
                "members": [_member("U1", "alice", "Alice", "Alice Example")],
                "response_metadata": {"next_cursor": ""},
            }
        ]
    )
    _install(monkeypatch, fake)

    assert slack_client.resolve_person("nobody") is None


def test_resolve_person_returns_none_for_empty_query() -> None:
    # No API call should be made for an empty query.
    assert slack_client.resolve_person("   ") is None
