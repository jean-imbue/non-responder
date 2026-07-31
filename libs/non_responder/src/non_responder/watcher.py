"""Background poller that sends the standing non-response to watched senders.

Runs in a daemon thread. On each pass it reads the current config and people
list, then checks Slack DMs and Gmail for new inbound messages from anyone on
the list. The first message in a given conversation gets one reply; every
matching message (first or later) is then archived so it leaves the user's view.
Cursors and per-conversation markers in :class:`WatcherState` guarantee a message
is never processed twice and that history predating a person's addition is left
alone.
"""

import logging
import threading
import time
from pathlib import Path

from non_responder import gmail_client, slack_client, store
from non_responder.latchkey import NonResponderError
from non_responder.models import LogEntry, LogEntryId, Person, ReplyConfig, WatcherState

_LOGGER = logging.getLogger("non_responder.watcher")

_EXCERPT_LIMIT = 160
_MAX_TRACKED_GMAIL_IDS = 500


def _excerpt(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= _EXCERPT_LIMIT:
        return collapsed
    return collapsed[: _EXCERPT_LIMIT - 1] + "…"


def _slack_pass(
    data_dir: Path, people: list[Person], config: ReplyConfig, state: WatcherState
) -> WatcherState:
    watched = [person for person in people if person.slack_user_id]
    if not watched:
        return state

    dm_by_user = slack_client.get_dm_channels_by_user()
    cursors = dict(state.slack_cursors)
    responded = list(state.responded_slack_channels)

    for person in watched:
        channel = dm_by_user.get(str(person.slack_user_id))
        if channel is None:
            continue
        floor = max(cursors.get(channel, 0.0), person.added_at)
        messages = slack_client.get_history_since(channel, floor)
        inbound = [
            message
            for message in messages
            if message.get("user") == person.slack_user_id
            and message.get("subtype") is None
            and not message.get("bot_id")
            and float(message.get("ts", "0")) > floor
        ]
        newest = max(
            (float(message.get("ts", "0")) for message in messages),
            default=cursors.get(channel, 0.0),
        )

        if inbound:
            latest = max(inbound, key=lambda message: float(message["ts"]))
            if channel not in responded:
                slack_client.post_message(channel, config.reply_text)
                store.append_log(
                    data_dir,
                    LogEntry(
                        id=LogEntryId.generate(),
                        channel="slack",
                        person_id=person.id,
                        person_name=person.name,
                        excerpt=_excerpt(str(latest.get("text", ""))),
                        reply_text=config.reply_text,
                        timestamp=time.time(),
                        source_url=slack_client.get_permalink(
                            channel, str(latest["ts"])
                        ),
                        raw=latest,
                    ),
                )
                responded.append(channel)
                _LOGGER.info("Sent Slack non-response to %s (%s)", person.name, channel)
            slack_client.close_dm(channel)

        cursors[channel] = max(newest, floor)

    return state.model_copy(
        update={"slack_cursors": cursors, "responded_slack_channels": responded}
    )


def _email_pass(
    data_dir: Path, people: list[Person], config: ReplyConfig, state: WatcherState
) -> WatcherState:
    watched = [person for person in people if person.email]
    if not watched:
        return state

    by_email = {str(person.email).lower(): person for person in watched}
    processed = list(state.processed_gmail_message_ids)
    processed_set = set(processed)
    responded = list(state.responded_gmail_threads)
    cursor = state.gmail_cursor

    for item in gmail_client.list_inbound_messages(list(by_email.keys())):
        message_id = item["id"]
        if message_id in processed_set:
            continue
        message = gmail_client.get_message(message_id)
        person = by_email.get(message["from_email"])
        if person is None:
            processed_set.add(message_id)
            processed.append(message_id)
            continue
        if message["internal_date"] <= person.added_at:
            processed_set.add(message_id)
            processed.append(message_id)
            continue

        thread_id = message["thread_id"]
        if thread_id not in responded:
            gmail_client.send_reply(
                to_email=message["from_email"],
                subject=message["subject"],
                in_reply_to=message["message_id_header"],
                references=message["references"],
                thread_id=thread_id,
                body_text=config.reply_text,
            )
            store.append_log(
                data_dir,
                LogEntry(
                    id=LogEntryId.generate(),
                    channel="email",
                    person_id=person.id,
                    person_name=person.name,
                    excerpt=_excerpt(
                        message["snippet"] or message["body_text"] or message["subject"]
                    ),
                    reply_text=config.reply_text,
                    timestamp=time.time(),
                    source_url=gmail_client.message_url(thread_id),
                    raw={
                        "from_name": message["from_name"],
                        "from_email": message["from_email"],
                        "subject": message["subject"],
                        "snippet": message["snippet"],
                        "body_html": message["body_html"],
                        "body_text": message["body_text"],
                        "thread_id": thread_id,
                        "message_id": message_id,
                    },
                ),
            )
            responded.append(thread_id)
            _LOGGER.info(
                "Sent email non-response to %s (%s)", person.name, message["from_email"]
            )

        gmail_client.archive_message(message_id)
        processed_set.add(message_id)
        processed.append(message_id)
        cursor = max(cursor, message["internal_date"])

    return state.model_copy(
        update={
            "processed_gmail_message_ids": processed[-_MAX_TRACKED_GMAIL_IDS:],
            "responded_gmail_threads": responded,
            "gmail_cursor": cursor,
        }
    )


def run_once(data_dir: Path) -> None:
    """Run a single Slack + email pass, persisting updated cursors."""
    config = store.load_config(data_dir)
    people = store.load_people(data_dir)
    state = store.load_state(data_dir)
    if config.slack_enabled:
        state = _slack_pass(data_dir, people, config, state)
    if config.email_enabled:
        state = _email_pass(data_dir, people, config, state)
    store.save_state(data_dir, state)


class Watcher:
    """Owns the daemon thread that runs :func:`run_once` on an interval."""

    def __init__(self, data_dir: Path, interval_seconds: float = 60.0) -> None:
        self._data_dir = data_dir
        self._interval_seconds = interval_seconds
        self._stop_event = threading.Event()
        self._thread = threading.Thread(
            target=self._loop, name="non-responder-watcher", daemon=True
        )

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                run_once(self._data_dir)
            except NonResponderError as error:
                _LOGGER.warning("watcher pass failed: %s", error)
            self._stop_event.wait(self._interval_seconds)
