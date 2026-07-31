import time
from pathlib import Path

import pytest

from non_responder import runner, slack_client, store
from non_responder.models import LogEntry, LogEntryId, Person, PersonId, ReplyConfig


def _fake_resolve_found(query: str) -> dict[str, str]:
    return {"id": "U1", "handle": "aliced", "name": "Alice Example"}


def _fake_resolve_none(query: str) -> None:
    return None


def _use_data_dir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(runner, "DATA_DIR", tmp_path)


def test_health_returns_ok(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    response = runner.app.test_client().get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_index_serves_html(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    response = runner.app.test_client().get("/")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert b"<" in response.data


def test_state_reports_counts_and_config(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    store.save_config(tmp_path, ReplyConfig(reply_text="Noted."))
    store.save_people(
        tmp_path,
        [
            Person(
                id=PersonId.generate(),
                name="Alice",
                email="alice@example.com",
                added_at=1.0,
            )
        ],
    )
    now = time.time()
    store.append_log(
        tmp_path,
        LogEntry(
            id=LogEntryId.generate(),
            channel="email",
            person_id=None,
            person_name="Alice",
            excerpt="hi",
            reply_text="Noted.",
            timestamp=now,
            source_url=None,
            raw={},
        ),
    )
    store.append_log(
        tmp_path,
        LogEntry(
            id=LogEntryId.generate(),
            channel="email",
            person_id=None,
            person_name="Alice",
            excerpt="old",
            reply_text="Noted.",
            timestamp=now - (30 * 24 * 60 * 60),
            source_url=None,
            raw={},
        ),
    )

    body = runner.app.test_client().get("/api/state").get_json()

    assert body["config"]["reply_text"] == "Noted."
    assert len(body["people"]) == 1
    assert len(body["log"]) == 2
    # Only the recent entry counts toward the rolling week.
    assert body["deflected_this_week"] == 1


def test_config_post_updates_fields(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    response = runner.app.test_client().post(
        "/api/config",
        json={"reply_text": "Away.", "slack_enabled": False, "email_enabled": True},
    )
    assert response.status_code == 200
    saved = store.load_config(tmp_path)
    assert saved.reply_text == "Away."
    assert saved.slack_enabled is False
    assert saved.email_enabled is True


def test_config_post_keeps_current_reply_when_blank(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    store.save_config(tmp_path, ReplyConfig(reply_text="Keep me."))
    runner.app.test_client().post("/api/config", json={"reply_text": "   "})
    assert store.load_config(tmp_path).reply_text == "Keep me."


def test_add_person_by_email_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(slack_client, "resolve_person", _fake_resolve_none)

    response = runner.app.test_client().post(
        "/api/people", json={"query": "Alice@Example.com"}
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["email"] == "alice@example.com"
    assert body["slack_user_id"] is None
    assert body["name"] == "alice"
    assert len(store.load_people(tmp_path)) == 1


def test_add_person_by_name_resolves_slack(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(slack_client, "resolve_person", _fake_resolve_found)

    response = runner.app.test_client().post(
        "/api/people", json={"query": "Alice Example"}
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["slack_user_id"] == "U1"
    assert body["slack_handle"] == "@aliced"
    assert body["name"] == "Alice Example"
    assert body["email"] is None


def test_add_person_combines_name_and_email(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(slack_client, "resolve_person", _fake_resolve_found)

    response = runner.app.test_client().post(
        "/api/people", json={"query": "Alice Example alice@example.com"}
    )

    assert response.status_code == 200
    body = response.get_json()
    assert body["slack_user_id"] == "U1"
    assert body["email"] == "alice@example.com"


def test_add_person_rejects_unresolvable_name(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    monkeypatch.setattr(slack_client, "resolve_person", _fake_resolve_none)

    response = runner.app.test_client().post(
        "/api/people", json={"query": "Nobody Here"}
    )

    assert response.status_code == 400
    assert store.load_people(tmp_path) == []


def test_add_person_rejects_empty_query(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    response = runner.app.test_client().post("/api/people", json={"query": "   "})
    assert response.status_code == 400


def test_remove_person(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    person = Person(
        id=PersonId.generate(), name="Alice", email="alice@example.com", added_at=1.0
    )
    store.save_people(tmp_path, [person])

    response = runner.app.test_client().delete(f"/api/people/{person.id}")

    assert response.status_code == 200
    assert response.get_json() == {"removed": 1}
    assert store.load_people(tmp_path) == []


def test_raw_email_renders_original_html(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    entry = LogEntry(
        id=LogEntryId.generate(),
        channel="email",
        person_id=None,
        person_name="Alice",
        excerpt="hi",
        reply_text="Noted.",
        timestamp=1.0,
        source_url="https://mail.example/t1",
        raw={
            "from_name": "Alice",
            "from_email": "alice@example.com",
            "subject": "Quick question",
            "body_html": "<p>Original body</p>",
            "body_text": "Original body",
        },
    )
    store.append_log(tmp_path, entry)

    response = runner.app.test_client().get(f"/api/raw/{entry.id}")

    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert b"Quick question" in response.data
    # The original HTML is embedded in a sandboxed iframe srcdoc.
    assert b"srcdoc=" in response.data
    assert b"Original body" in response.data


def test_raw_slack_renders_message_text(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    entry = LogEntry(
        id=LogEntryId.generate(),
        channel="slack",
        person_id=None,
        person_name="Bob",
        excerpt="hey",
        reply_text="Noted.",
        timestamp=1.0,
        source_url="https://slack.example/x",
        raw={"text": "hey there boss"},
    )
    store.append_log(tmp_path, entry)

    response = runner.app.test_client().get(f"/api/raw/{entry.id}")

    assert response.status_code == 200
    assert b"hey there boss" in response.data
    assert b"Bob" in response.data


def test_raw_missing_entry_returns_404(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _use_data_dir(monkeypatch, tmp_path)
    response = runner.app.test_client().get("/api/raw/nope")
    assert response.status_code == 404
