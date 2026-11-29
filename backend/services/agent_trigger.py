"""Event-driven trigger to wake arbio-agents ONLY when a conversation state changes."""
from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request

log = logging.getLogger("arbio.trigger")


def trigger_agents(case_id: str) -> None:
    """Fire-and-forget POST /trigger to arbio-agents when a case enters intake or analyzing_agents."""
    base_url = (os.getenv("AGENTS_SERVICE_URL") or "").strip().rstrip("/")
    if not base_url or not case_id:
        return

    def _send() -> None:
        try:
            body = json.dumps({"case_id": case_id}).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/trigger",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60):
                pass
        except Exception as exc:
            log.warning("Failed to trigger arbio-agents for %s: %s", case_id, exc)

    threading.Thread(target=_send, daemon=True).start()
