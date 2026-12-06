"""Small JSON-over-HTTPS helper shared by the data tools. Standard library only."""
from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timezone

TIMEOUT = 20
USER_AGENT = "agents-mechanic-team/1 (+https://github.com/rodrigodeutsch/agents-mechanic-team)"


def get_json(url: str, headers: dict | None = None):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json",
                                               **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:  # noqa: S310 - fixed https hosts
        return json.loads(resp.read().decode("utf-8"))


def stamp(url: str, data) -> dict:
    """Wrap a result with its source URL and retrieval time, so a claim can cite it."""
    return {"source": url, "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "data": data}


def emit(result) -> None:
    print(json.dumps(result, ensure_ascii=False, indent=1))
