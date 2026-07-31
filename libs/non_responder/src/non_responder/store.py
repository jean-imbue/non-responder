"""JSON-file persistence for the non-responder service.

All state lives under a single data directory (``DATA_DIR`` in ``runner.py``):
one file each for the reply config, the people list, the dispatched-reply log,
and the watcher cursors. A module-level lock serialises reads and writes so the
background watcher thread and the Flask request threads never corrupt a file.
"""

import threading
from pathlib import Path
from typing import Any

from pydantic import TypeAdapter

from non_responder.models import LogEntry, Person, ReplyConfig, WatcherState

_LOCK = threading.RLock()

_PEOPLE_ADAPTER = TypeAdapter(list[Person])
_LOG_ADAPTER = TypeAdapter(list[LogEntry])


def _config_path(data_dir: Path) -> Path:
    return data_dir / "config.json"


def _people_path(data_dir: Path) -> Path:
    return data_dir / "people.json"


def _log_path(data_dir: Path) -> Path:
    return data_dir / "log.json"


def _state_path(data_dir: Path) -> Path:
    return data_dir / "watcher_state.json"


def _read_text(path: Path) -> str | None:
    if not path.exists():
        return None
    return path.read_text(encoding="utf-8")


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(content, encoding="utf-8")
    temp_path.replace(path)


def load_config(data_dir: Path) -> ReplyConfig:
    with _LOCK:
        raw = _read_text(_config_path(data_dir))
        if raw is None:
            return ReplyConfig()
        return ReplyConfig.model_validate_json(raw)


def save_config(data_dir: Path, config: ReplyConfig) -> None:
    with _LOCK:
        _write_text(_config_path(data_dir), config.model_dump_json(indent=2))


def load_people(data_dir: Path) -> list[Person]:
    with _LOCK:
        raw = _read_text(_people_path(data_dir))
        if raw is None:
            return []
        return _PEOPLE_ADAPTER.validate_json(raw)


def save_people(data_dir: Path, people: list[Person]) -> None:
    with _LOCK:
        _write_text(
            _people_path(data_dir),
            _PEOPLE_ADAPTER.dump_json(people, indent=2).decode("utf-8"),
        )


def load_log(data_dir: Path) -> list[LogEntry]:
    with _LOCK:
        raw = _read_text(_log_path(data_dir))
        if raw is None:
            return []
        return _LOG_ADAPTER.validate_json(raw)


def append_log(data_dir: Path, entry: LogEntry) -> None:
    with _LOCK:
        entries = load_log(data_dir)
        entries.insert(0, entry)
        _write_text(
            _log_path(data_dir),
            _LOG_ADAPTER.dump_json(entries, indent=2).decode("utf-8"),
        )


def load_state(data_dir: Path) -> WatcherState:
    with _LOCK:
        raw = _read_text(_state_path(data_dir))
        if raw is None:
            return WatcherState()
        return WatcherState.model_validate_json(raw)


def save_state(data_dir: Path, state: WatcherState) -> None:
    with _LOCK:
        _write_text(_state_path(data_dir), state.model_dump_json(indent=2))


def find_log_entry(data_dir: Path, entry_id: str) -> LogEntry | None:
    with _LOCK:
        for entry in load_log(data_dir):
            if entry.id == entry_id:
                return entry
        return None


def raw_snapshot(data_dir: Path) -> dict[str, Any]:
    """Return a plain-dict view of everything on disk (used for debugging/tests)."""
    with _LOCK:
        return {
            "config": load_config(data_dir).model_dump(),
            "people": [person.model_dump() for person in load_people(data_dir)],
            "log": [entry.model_dump() for entry in load_log(data_dir)],
            "state": load_state(data_dir).model_dump(),
        }
