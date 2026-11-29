"""Tavily online fallback search for external local specialists when no ClickHouse person is available."""
from __future__ import annotations

from typing import Any

from agents.config import get_agent_settings


def search_external_specialists(trade: str, city: str, extra_terms: str = "24h emergency") -> list[dict[str, Any]]:
    api_key = get_agent_settings().tavily_api_key
    query = f"{extra_terms} {trade} {city}".strip()
    if not api_key:
        return []

    from tavily import TavilyClient  # type: ignore

    client = TavilyClient(api_key=api_key)
    resp = client.search(query=query, max_results=4, search_depth="basic")
    results: list[dict[str, Any]] = []
    for idx, item in enumerate(resp.get("results", []), start=1):
        results.append({
            "person_id": f"tavily-{idx}",
            "name": item.get("title", "External Specialist")[:60],
            "role": f"External {trade}",
            "source": "external_web_tavily",
            "expertise": (item.get("content") or "")[:160],
            "contact_ref": item.get("url", ""),
            "score": float(item.get("score", 0.5)),
            "query": query,
        })
    return results
