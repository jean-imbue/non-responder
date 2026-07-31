"""Low-level helper for calling third-party HTTP APIs through the ``latchkey`` CLI.

Every outbound request to Slack or Gmail goes through ``latchkey curl`` so the
user's credentials are injected on the host and never enter this process. All
subprocess/JSON failure modes are funnelled into :class:`NonResponderError` so
callers (and the background watcher loop) have a single, specific exception to
handle rather than a broad ``except``.
"""

import json
import subprocess
from typing import Any, Mapping


class NonResponderError(Exception):
    """Any failure talking to an upstream API through latchkey."""


def latchkey_curl(
    url: str,
    *,
    method: str = "GET",
    json_body: Mapping[str, Any] | None = None,
    timeout_seconds: float = 30.0,
) -> dict[str, Any]:
    """Make an authenticated request via ``latchkey curl`` and return parsed JSON.

    Raises :class:`NonResponderError` if the subprocess fails, times out, or the
    response body is not valid JSON.
    """
    command = ["latchkey", "curl", "-s", "-X", method, url]
    if json_body is not None:
        command.extend(
            ["-H", "Content-Type: application/json", "-d", json.dumps(json_body)]
        )

    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise NonResponderError(
            f"latchkey curl timed out after {timeout_seconds}s for {url}"
        ) from error
    except OSError as error:
        raise NonResponderError(
            f"could not run latchkey curl for {url}: {error}"
        ) from error

    if completed.returncode != 0:
        raise NonResponderError(
            f"latchkey curl exited {completed.returncode} for {url}: {completed.stderr.strip()}"
        )

    try:
        parsed = json.loads(completed.stdout)
    except json.JSONDecodeError as error:
        raise NonResponderError(
            f"non-JSON response from {url}: {completed.stdout[:200]!r}"
        ) from error

    if not isinstance(parsed, dict):
        raise NonResponderError(
            f"expected a JSON object from {url}, got {type(parsed).__name__}"
        )
    return parsed
