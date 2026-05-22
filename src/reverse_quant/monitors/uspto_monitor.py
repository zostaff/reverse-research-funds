"""Stub: USPTO patent / assignment monitor.

When implementing, the working endpoints are:

  - Patent assignments (full data API):
      https://developer.uspto.gov/api-catalog/patent-assignment-search
    The assignment record contains assignee + reel/frame + recordation date —
    useful when a fund or HFT firm is named as assignee on a patent transfer.

  - PatentsView (bulk search/aggregation):
      https://patentsview.org/apis/patent-endpoints
    Better for "who's been granted new patents in X tech area" queries.

Reference implementation pattern:
  - Poll the assignments-search endpoint filtered by assignee_name in
    `tracked_entities.email_domains[]` or `tracked_entities.legal_name`.
  - Hash the JSON payload for source_document_hash.
  - Emit MonitorEvent with event_type='patent_assignment' or 'patent_grant'.

NOTE: USPTO data is generally free but rate-limited to 1 req/sec on the public
endpoint. No API key required.
"""

from __future__ import annotations

from reverse_quant.monitors.base import MonitorEvent


class UsptoMonitor:
    source_name: str = "uspto"
    poll_interval_seconds: int = 86400  # daily — assignments don't move fast

    def __init__(self, tracked_assignee_names: list[str]) -> None:
        self.tracked_assignee_names = tracked_assignee_names

    async def poll(self) -> list[MonitorEvent]:
        raise NotImplementedError(
            "UsptoMonitor is a stub. See module docstring for API endpoints."
        )

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError("UsptoMonitor is a stub.")
