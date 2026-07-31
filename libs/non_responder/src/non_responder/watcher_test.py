from pathlib import Path
from typing import Any

import pytest
from imbue.imbue_common.mutable_model import MutableModel
from pydantic import Field

from non_responder import store, watcher
from non_responder.latchkey import NonResponderError
from non_responder.models import Person, PersonId, ReplyConfig
from non_responder.watcher import Watcher, _excerpt, run_once

# --- Test doubles for the Slack and Gmail client modules ---


class _FakeGmail(MutableModel):
    """Stand-in for non_responder.gmail_client that serves canned messages and records sends."""

    inbound: list[dict[str, str]] = Field(default_factory=list)
    messages_by_id: dict[str, dict[str, Any]] = Field(default_factory=dict)
    sent: list[dict[str, Any]] = Field(default_factory=list)
    archived: list[str] = Field(default_factory=list)

    def list_inbound_messages(self, emails: list[str]) -> list[dict[str, str]]:
        return list(self.inbound)

    def get_message(self, message_id: str) -> dict[str, Any]:
        return self.messages_by_id[message_id]

    def send_reply(
        self,
        *,
        to_email: str,
        subject: str,
        in_reply_to: str,
        references: str,
        thread_id: str,
        body_text: str,
    ) -> None:
        self.sent.append(
            {"to_email": to_email, "thread_id": thread_id, "body_text": body_text}
        )

    def archive_message(self, message_id: str) -> None:
        self.archived.append(message_id)

    def message_url(self, thread_id: str) -> str:
        return f"https://mail.google.com/mail/u/0/#all/{thread_id}"


class _FakeSlack(MutableModel):
    """Stand-in for non_responder.slack_client that serves canned DM history and records posts."""

    dm_by_user: dict[str, str] = Field(default_factory=dict)
    history_by_channel: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    posted: list[dict[str, str]] = Field(default_factory=list)
    closed: list[str] = Field(default_factory=list)

    def get_dm_channels_by_user(self) -> dict[str, str]:
        return dict(self.dm_by_user)

    def get_history_since(self, channel_id: str, oldest: float) -> list[dict[str, Any]]:
        return [
            message
            for message in self.history_by_channel.get(channel_id, [])
            if float(message["ts"]) >= oldest
        ]

    def post_message(self, channel_id: str, text: str) -> str:
        self.posted.append({"channel": channel_id, "text": text})
        return "9999.0001"

    def get_permalink(self, channel_id: str, message_ts: str) -> str | None:
        return f"https://slack.example/{channel_id}/{message_ts}"

    def close_dm(self, channel_id: str) -> None:
        self.closed.append(channel_id)


def _gmail_message(
    *,
    message_id: str,
    thread_id: str,
    from_email: str,
    internal_date: float,
    subject: str = "Question",
    snippet: str = "hello there",
) -> dict[str, Any]:
    return {
        "id": message_id,
        "thread_id": thread_id,
        "from_name": "Sender Name",
        "from_email": from_email,
        "subject": subject,
        "message_id_header": f"<{message_id}@mail>",
        "references": "",
        "internal_date": internal_date,
        "snippet": snippet,
        "body_html": f"<p>{snippet}</p>",
        "body_text": snippet,
    }


def _install(
    monkeypatch: pytest.MonkeyPatch, fake_slack: _FakeSlack, fake_gmail: _FakeGmail
) -> None:
    monkeypatch.setattr(watcher, "slack_client", fake_slack)
    monkeypatch.setattr(watcher, "gmail_client", fake_gmail)


def _person_with_email(email: str, added_at: float) -> Person:
    return Person(
        id=PersonId.generate(), name="Listed Person", email=email, added_at=added_at
    )


def _person_with_slack(slack_user_id: str, added_at: float) -> Person:
    return Person(
        id=PersonId.generate(),
        name="Listed Person",
        slack_user_id=slack_user_id,
        slack_handle="@listed",
        added_at=added_at,
    )


# --- Excerpt truncation ---


def test_excerpt_leaves_short_text_untouched() -> None:
    assert _excerpt("a short message") == "a short message"


def test_excerpt_collapses_whitespace() -> None:
    assert _excerpt("lots   of\n\n  space") == "lots of space"


def test_excerpt_truncates_long_text_with_ellipsis() -> None:
    result = _excerpt("x" * 300)
    assert len(result) == 160
    assert result.endswith("…")


# --- Email pass: happy path and invariants ---


def test_email_sends_one_reply_and_archives(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=100.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="alice@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)

    run_once(tmp_path)

    assert len(fake_gmail.sent) == 1
    assert fake_gmail.sent[0]["to_email"] == "alice@example.com"
    assert fake_gmail.archived == ["m1"]


def test_email_log_entry_preserves_raw_and_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=100.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="alice@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)

    run_once(tmp_path)

    entry = store.load_log(tmp_path)[0]
    assert entry.channel == "email"
    assert entry.source_url == "https://mail.google.com/mail/u/0/#all/t1"
    assert entry.raw["message_id"] == "m1"
    assert entry.raw["body_html"] == "<p>hello there</p>"
    assert entry.raw["from_email"] == "alice@example.com"


def test_email_does_not_reply_before_person_was_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # internal_date predates added_at -> this is history, must be left alone.
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=500.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="alice@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)

    run_once(tmp_path)

    assert fake_gmail.sent == []
    assert store.load_log(tmp_path) == []


def test_email_ignores_sender_not_on_list(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A message whose from_email is not on the list must never be answered.
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=100.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="stranger@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)

    run_once(tmp_path)

    assert fake_gmail.sent == []
    assert store.load_log(tmp_path) == []


def test_email_replies_at_most_once_per_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=100.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="alice@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)
    run_once(tmp_path)

    # A second, later message in the same thread arrives: archived but NOT replied again.
    fake_gmail.inbound = [{"id": "m2", "threadId": "t1"}]
    fake_gmail.messages_by_id["m2"] = _gmail_message(
        message_id="m2",
        thread_id="t1",
        from_email="alice@example.com",
        internal_date=300.0,
    )
    run_once(tmp_path)

    assert len(fake_gmail.sent) == 1
    assert fake_gmail.archived == ["m1", "m2"]


def test_email_does_not_reprocess_same_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=100.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="alice@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)
    run_once(tmp_path)
    run_once(tmp_path)

    assert len(fake_gmail.sent) == 1
    assert fake_gmail.archived == ["m1"]


# --- Slack pass: happy path and invariants ---


def test_slack_sends_one_reply_and_closes_dm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(tmp_path, [_person_with_slack("U1", added_at=100.0)])
    store.save_config(tmp_path, ReplyConfig(slack_enabled=True, email_enabled=False))
    fake_slack = _FakeSlack(
        dm_by_user={"U1": "D1"},
        history_by_channel={
            "D1": [{"ts": "200.0001", "user": "U1", "text": "hey there"}]
        },
    )
    _install(monkeypatch, fake_slack, _FakeGmail())

    run_once(tmp_path)

    assert len(fake_slack.posted) == 1
    assert fake_slack.posted[0]["channel"] == "D1"
    assert fake_slack.closed == ["D1"]
    entry = store.load_log(tmp_path)[0]
    assert entry.channel == "slack"
    assert entry.source_url == "https://slack.example/D1/200.0001"
    assert entry.raw["text"] == "hey there"


def test_slack_ignores_messages_before_person_added(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(tmp_path, [_person_with_slack("U1", added_at=500.0)])
    store.save_config(tmp_path, ReplyConfig(slack_enabled=True, email_enabled=False))
    fake_slack = _FakeSlack(
        dm_by_user={"U1": "D1"},
        history_by_channel={
            "D1": [{"ts": "200.0001", "user": "U1", "text": "old message"}]
        },
    )
    _install(monkeypatch, fake_slack, _FakeGmail())

    run_once(tmp_path)

    assert fake_slack.posted == []
    assert store.load_log(tmp_path) == []


def test_slack_ignores_bot_and_own_messages(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(tmp_path, [_person_with_slack("U1", added_at=100.0)])
    store.save_config(tmp_path, ReplyConfig(slack_enabled=True, email_enabled=False))
    fake_slack = _FakeSlack(
        dm_by_user={"U1": "D1"},
        history_by_channel={
            "D1": [
                {"ts": "210.0", "user": "U1", "text": "from a bot", "bot_id": "B1"},
                {"ts": "220.0", "user": "SELF", "text": "not from the listed user"},
            ]
        },
    )
    _install(monkeypatch, fake_slack, _FakeGmail())

    run_once(tmp_path)

    assert fake_slack.posted == []


def test_slack_replies_at_most_once_per_channel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(tmp_path, [_person_with_slack("U1", added_at=100.0)])
    store.save_config(tmp_path, ReplyConfig(slack_enabled=True, email_enabled=False))
    fake_slack = _FakeSlack(
        dm_by_user={"U1": "D1"},
        history_by_channel={"D1": [{"ts": "200.0", "user": "U1", "text": "first"}]},
    )
    _install(monkeypatch, fake_slack, _FakeGmail())
    run_once(tmp_path)

    # A later inbound message in the same DM must not trigger a second reply.
    fake_slack.history_by_channel["D1"].append(
        {"ts": "300.0", "user": "U1", "text": "second"}
    )
    run_once(tmp_path)

    assert len(fake_slack.posted) == 1


# --- Channel toggles ---


def test_slack_disabled_skips_slack_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(tmp_path, [_person_with_slack("U1", added_at=100.0)])
    store.save_config(tmp_path, ReplyConfig(slack_enabled=False, email_enabled=True))
    fake_slack = _FakeSlack(
        dm_by_user={"U1": "D1"},
        history_by_channel={"D1": [{"ts": "200.0", "user": "U1", "text": "hi"}]},
    )
    _install(monkeypatch, fake_slack, _FakeGmail())

    run_once(tmp_path)

    assert fake_slack.posted == []


def test_email_disabled_skips_email_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.save_people(
        tmp_path, [_person_with_email("alice@example.com", added_at=100.0)]
    )
    store.save_config(tmp_path, ReplyConfig(slack_enabled=True, email_enabled=False))
    fake_gmail = _FakeGmail(
        inbound=[{"id": "m1", "threadId": "t1"}],
        messages_by_id={
            "m1": _gmail_message(
                message_id="m1",
                thread_id="t1",
                from_email="alice@example.com",
                internal_date=200.0,
            )
        },
    )
    _install(monkeypatch, _FakeSlack(), fake_gmail)

    run_once(tmp_path)

    assert fake_gmail.sent == []


# --- Watcher daemon-thread lifecycle ---


def test_watcher_runs_a_pass_then_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The daemon loop invokes run_once and exits cleanly once stopped.
    calls: list[Path] = []
    watcher_instance = Watcher(tmp_path, interval_seconds=0.0)

    def _record_then_stop(data_dir: Path) -> None:
        calls.append(data_dir)
        watcher_instance.stop()

    monkeypatch.setattr(watcher, "run_once", _record_then_stop)
    watcher_instance.start()
    watcher_instance._thread.join(timeout=5.0)

    assert calls == [tmp_path]
    assert not watcher_instance._thread.is_alive()


def test_watcher_survives_upstream_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A NonResponderError from a pass must be swallowed, not crash the daemon thread.
    calls: list[Path] = []
    watcher_instance = Watcher(tmp_path, interval_seconds=0.0)

    def _raise_then_stop(data_dir: Path) -> None:
        calls.append(data_dir)
        watcher_instance.stop()
        raise NonResponderError("upstream is down")

    monkeypatch.setattr(watcher, "run_once", _raise_then_stop)
    watcher_instance.start()
    watcher_instance._thread.join(timeout=5.0)

    assert calls == [tmp_path]
    assert not watcher_instance._thread.is_alive()
