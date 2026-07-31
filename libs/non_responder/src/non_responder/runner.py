"""Non-responder web service: manage a deflection list and watch Slack + email.

Serves the management UI and a small JSON API, and starts the background
:class:`~non_responder.watcher.Watcher` that sends the standing non-response to
anyone on the list who messages the user.

Services run from /mngr/code (the repo root). Persistent state lives under
``DATA_DIR`` (defaults to ``runtime/non-responder/``, overridable via
``NON_RESPONDER_DATA_DIR``); the listen port is ``PORT`` (defaults to this
service's assigned port, overridable via ``NON_RESPONDER_PORT``). Both overrides
let an editing agent boot a throwaway instance against a copy of the data on a
spare port -- see the update-service skill.
"""

import html
import os
import re
import time
from pathlib import Path

from flask import Flask, Response, jsonify, request
from werkzeug.serving import run_simple

from non_responder import slack_client, store
from non_responder.latchkey import NonResponderError
from non_responder.models import LogEntry, Person, PersonId
from non_responder.watcher import Watcher

DATA_DIR = Path(os.environ.get("NON_RESPONDER_DATA_DIR", "runtime/non-responder"))
PORT = int(os.environ.get("NON_RESPONDER_PORT", "8082"))

_ASSETS = Path(__file__).parent / "assets"
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_WEEK_SECONDS = 7 * 24 * 60 * 60

app = Flask("non_responder", static_folder=None)


@app.route("/")
def index() -> Response:
    return Response(
        (_ASSETS / "index.html").read_text(encoding="utf-8"), mimetype="text/html"
    )


@app.route("/health")
def health() -> Response:
    return Response('{"status": "ok"}', mimetype="application/json")


def _log_to_dict(entry: LogEntry) -> dict[str, object]:
    return {
        "id": entry.id,
        "channel": entry.channel,
        "person_name": entry.person_name,
        "excerpt": entry.excerpt,
        "reply_text": entry.reply_text,
        "timestamp": entry.timestamp,
        "source_url": entry.source_url,
    }


def _person_to_dict(person: Person) -> dict[str, object]:
    return {
        "id": person.id,
        "name": person.name,
        "slack_handle": person.slack_handle,
        "slack_user_id": person.slack_user_id,
        "email": person.email,
    }


@app.route("/api/state")
def api_state() -> Response:
    config = store.load_config(DATA_DIR)
    people = store.load_people(DATA_DIR)
    log = store.load_log(DATA_DIR)
    now = time.time()
    deflected_this_week = sum(
        1 for entry in log if entry.timestamp >= now - _WEEK_SECONDS
    )
    return jsonify(
        {
            "config": config.model_dump(),
            "people": [_person_to_dict(person) for person in people],
            "log": [_log_to_dict(entry) for entry in log],
            "deflected_this_week": deflected_this_week,
        }
    )


@app.route("/api/config", methods=["POST"])
def api_config() -> Response:
    body = request.get_json(silent=True) or {}
    current = store.load_config(DATA_DIR)
    updated = current.model_copy(
        update={
            "reply_text": str(body.get("reply_text", current.reply_text)).strip()
            or current.reply_text,
            "slack_enabled": bool(body.get("slack_enabled", current.slack_enabled)),
            "email_enabled": bool(body.get("email_enabled", current.email_enabled)),
        }
    )
    store.save_config(DATA_DIR, updated)
    return jsonify(updated.model_dump())


def _resolve_slack(token: str) -> dict[str, str] | None:
    try:
        return slack_client.resolve_person(token)
    except NonResponderError:
        return None


@app.route("/api/people", methods=["POST"])
def api_add_person() -> Response | tuple[Response, int]:
    body = request.get_json(silent=True) or {}
    query = str(body.get("query", "")).strip()
    if not query:
        return jsonify({"error": "Type a name, @handle, or email address."}), 400

    email_match = _EMAIL_RE.search(query)
    email = email_match.group(0).lower() if email_match else None

    remainder = query.replace(email, "").strip(" ,") if email else query
    slack_match = _resolve_slack(remainder) if remainder else None

    if slack_match is None and email is None:
        return jsonify(
            {
                "error": f"Couldn't find anyone matching “{query}” in Slack. Try their exact @handle or their email."
            }
        ), 400

    if slack_match is not None:
        name = slack_match["name"] or (email.split("@")[0] if email else remainder)
        slack_user_id = slack_match["id"]
        slack_handle = "@" + slack_match["handle"] if slack_match["handle"] else None
    else:
        name = email.split("@")[0] if email else remainder
        slack_user_id = None
        slack_handle = None

    person = Person(
        id=PersonId.generate(),
        name=name,
        slack_user_id=slack_user_id,
        slack_handle=slack_handle,
        email=email,
        added_at=time.time(),
    )
    people = store.load_people(DATA_DIR)
    people.append(person)
    store.save_people(DATA_DIR, people)
    return jsonify(_person_to_dict(person))


@app.route("/api/people/<person_id>", methods=["DELETE"])
def api_remove_person(person_id: str) -> Response:
    people = store.load_people(DATA_DIR)
    remaining = [person for person in people if person.id != person_id]
    store.save_people(DATA_DIR, remaining)
    return jsonify({"removed": len(people) - len(remaining)})


@app.route("/api/raw/<log_id>")
def api_raw(log_id: str) -> Response:
    entry = store.find_log_entry(DATA_DIR, log_id)
    if entry is None:
        return Response(
            "<p>That message is no longer available.</p>",
            mimetype="text/html",
            status=404,
        )

    if entry.channel == "email":
        body_html = str(entry.raw.get("body_html") or "")
        body_text = str(entry.raw.get("body_text") or "")
        subject = html.escape(str(entry.raw.get("subject") or "(no subject)"))
        sender = html.escape(
            f"{entry.raw.get('from_name', '')} <{entry.raw.get('from_email', '')}>"
        )
        inner = body_html if body_html else f"<pre>{html.escape(body_text)}</pre>"
        srcdoc = html.escape(inner, quote=True)
        page = (
            "<!doctype html><meta charset='utf-8'>"
            "<style>body{font:14px/1.5 system-ui,sans-serif;margin:0;background:#f4f5f6;color:#1c2226}"
            ".hdr{padding:16px 20px;background:#fff;border-bottom:1px solid #d3d7da}"
            ".hdr .s{font-weight:600;font-size:16px}.hdr .m{color:#6d767c;font-size:13px;margin-top:4px}"
            "iframe{border:0;width:100%;height:calc(100vh - 78px);background:#fff}</style>"
            f"<div class='hdr'><div class='s'>{subject}</div><div class='m'>From {sender}</div></div>"
            f'<iframe sandbox srcdoc="{srcdoc}"></iframe>'
        )
        return Response(page, mimetype="text/html")

    text = html.escape(str(entry.raw.get("text") or entry.excerpt))
    page = (
        "<!doctype html><meta charset='utf-8'>"
        "<style>body{font:14px/1.6 system-ui,sans-serif;margin:0;background:#f4f5f6;color:#1c2226}"
        ".hdr{padding:16px 20px;background:#fff;border-bottom:1px solid #d3d7da;font-weight:600}"
        ".msg{padding:20px;white-space:pre-wrap}</style>"
        f"<div class='hdr'>Slack message from {html.escape(entry.person_name)}</div>"
        f"<div class='msg'>{text}</div>"
    )
    return Response(page, mimetype="text/html")


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    watcher = Watcher(DATA_DIR)
    watcher.start()
    run_simple(
        "127.0.0.1", PORT, app, threaded=True, use_reloader=False, use_debugger=False
    )


if __name__ == "__main__":
    main()
