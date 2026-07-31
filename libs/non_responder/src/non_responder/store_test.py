from pathlib import Path

from non_responder import store
from non_responder.models import (
    LogEntry,
    LogEntryId,
    Person,
    PersonId,
    ReplyConfig,
    WatcherState,
)


def _person(name: str, email: str) -> Person:
    return Person(id=PersonId.generate(), name=name, email=email, added_at=100.0)


def _log_entry(excerpt: str) -> LogEntry:
    return LogEntry(
        id=LogEntryId.generate(),
        channel="email",
        person_id=None,
        person_name="Alice",
        excerpt=excerpt,
        reply_text="Thanks, noted.",
        timestamp=1.0,
        source_url="https://example.com/x",
        raw={"subject": "hi"},
    )


def test_load_config_returns_defaults_when_missing(tmp_path: Path) -> None:
    config = store.load_config(tmp_path)
    assert config.reply_text == "Thanks, noted."
    assert config.slack_enabled is True
    assert config.email_enabled is True


def test_config_round_trip(tmp_path: Path) -> None:
    saved = ReplyConfig(reply_text="Got it.", slack_enabled=False, email_enabled=True)
    store.save_config(tmp_path, saved)
    loaded = store.load_config(tmp_path)
    assert loaded == saved


def test_load_people_empty_when_missing(tmp_path: Path) -> None:
    assert store.load_people(tmp_path) == []


def test_people_round_trip(tmp_path: Path) -> None:
    people = [_person("Alice", "alice@example.com"), _person("Bob", "bob@example.com")]
    store.save_people(tmp_path, people)
    loaded = store.load_people(tmp_path)
    assert loaded == people


def test_load_log_empty_when_missing(tmp_path: Path) -> None:
    assert store.load_log(tmp_path) == []


def test_append_log_prepends_newest_first(tmp_path: Path) -> None:
    first = _log_entry("first")
    second = _log_entry("second")
    store.append_log(tmp_path, first)
    store.append_log(tmp_path, second)
    log = store.load_log(tmp_path)
    assert [entry.excerpt for entry in log] == ["second", "first"]


def test_append_log_preserves_raw_payload_and_source(tmp_path: Path) -> None:
    entry = _log_entry("hello")
    store.append_log(tmp_path, entry)
    loaded = store.load_log(tmp_path)[0]
    assert loaded.raw == {"subject": "hi"}
    assert loaded.source_url == "https://example.com/x"


def test_find_log_entry_by_id(tmp_path: Path) -> None:
    entry = _log_entry("hello")
    store.append_log(tmp_path, entry)
    found = store.find_log_entry(tmp_path, entry.id)
    assert found is not None
    assert found.id == entry.id


def test_find_log_entry_returns_none_for_unknown_id(tmp_path: Path) -> None:
    assert store.find_log_entry(tmp_path, "does-not-exist") is None


def test_state_returns_defaults_when_missing(tmp_path: Path) -> None:
    state = store.load_state(tmp_path)
    assert state.slack_cursors == {}
    assert state.responded_slack_channels == []
    assert state.gmail_cursor == 0.0
    assert state.responded_gmail_threads == []
    assert state.processed_gmail_message_ids == []


def test_state_round_trip(tmp_path: Path) -> None:
    state = WatcherState(
        slack_cursors={"D1": 12.5},
        responded_slack_channels=["D1"],
        gmail_cursor=99.0,
        responded_gmail_threads=["t1"],
        processed_gmail_message_ids=["m1", "m2"],
    )
    store.save_state(tmp_path, state)
    assert store.load_state(tmp_path) == state


def test_write_is_atomic_leaving_no_temp_file(tmp_path: Path) -> None:
    store.save_config(tmp_path, ReplyConfig())
    assert (tmp_path / "config.json").exists()
    assert list(tmp_path.glob("*.tmp")) == []


def test_raw_snapshot_reflects_all_collections(tmp_path: Path) -> None:
    store.save_config(tmp_path, ReplyConfig(reply_text="Noted."))
    store.save_people(tmp_path, [_person("Alice", "alice@example.com")])
    store.append_log(tmp_path, _log_entry("hi"))
    snapshot = store.raw_snapshot(tmp_path)
    assert snapshot["config"]["reply_text"] == "Noted."
    assert len(snapshot["people"]) == 1
    assert len(snapshot["log"]) == 1
    assert snapshot["state"]["gmail_cursor"] == 0.0
