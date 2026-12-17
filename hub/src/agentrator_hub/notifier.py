"""Push notifications through ntfy (https://ntfy.sh or self-hosted)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

log = logging.getLogger(__name__)

# state -> (title verb, ntfy priority, ntfy tags)
_STATE_NOTICES = {
    "done": ("finished", "default", "white_check_mark"),
    "blocked": ("needs you", "high", "raising_hand"),
    "error": ("hit an error", "high", "warning"),
}


class Notifier:
    def __init__(self, url: str | None, token: str | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.url = url
        self.token = token
        self._client = client

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    async def close(self) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def on_state(self, agent: dict[str, Any], state: str, message: str | None) -> None:
        notice = _STATE_NOTICES.get(state)
        if not notice or not self.enabled:
            return
        verb, priority, tags = notice
        where = " · ".join(x for x in (agent.get("project"), agent.get("machine")) if x)
        title = f"{agent.get('name') or agent['id']} {verb}"
        body = message or (f"{where}" if where else state)
        await self.send(title, body, priority=priority, tags=tags)

    async def send(self, title: str, body: str, *, priority: str = "default", tags: str = "") -> None:
        if not self.url:
            return
        headers = {"Title": title, "Priority": priority}
        if tags:
            headers["Tags"] = tags
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            if self._client is None:
                self._client = httpx.AsyncClient(timeout=10)
            r = await self._client.post(self.url, content=body.encode(), headers=headers)
            r.raise_for_status()
        except Exception as exc:  # notifications are best-effort
            log.warning("ntfy notification failed: %s", exc)
