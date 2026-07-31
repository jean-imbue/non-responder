from typing import Any

from imbue.imbue_common.mutable_model import MutableModel
from pydantic import Field


class FakeLatchkey(MutableModel):
    """Serves queued JSON responses in place of latchkey_curl and records every call."""

    queue: list[dict[str, Any]] = Field(default_factory=list)
    calls: list[dict[str, Any]] = Field(default_factory=list)

    def curl(
        self, url: str, *, method: str = "GET", json_body: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        self.calls.append({"url": url, "method": method, "json_body": json_body})
        return self.queue.pop(0)
