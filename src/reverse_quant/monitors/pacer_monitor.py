"""Stub: PACER (federal court dockets) monitor.

PACER is the only authoritative source for federal-court filings; the data is
paid (per-page) but the API is public. When implementing:

  - PACER Case Locator API (search across districts):
      https://pacer.uscourts.gov/help/cm-ecf/case-locator
  - Per-district CM/ECF docket API (deeper detail):
      Each district exposes a similar pattern under https://ecf.<XX>D.uscourts.gov/

Useful for tracking:
  - SEC enforcement actions naming a tracked entity
  - Civil litigation involving a fund (counterparties suing on contract / fraud)
  - Bankruptcy proceedings of fund counterparties

Cost discipline matters here: PACER bills per page fetched. Implementation must:
  - Cache aggressively to disk
  - Only fetch docket-sheet metadata first; only fetch docket entries on triage
    flag "significant"
  - Surface a $-per-poll-cycle estimate before each run

Free alternative: CourtListener (https://www.courtlistener.com/help/api/rest/) —
covers a large subset of PACER for free, slightly delayed.
"""

from __future__ import annotations

from reverse_quant.monitors.base import MonitorEvent


class PacerMonitor:
    source_name: str = "pacer"
    poll_interval_seconds: int = 21600  # 6h — court filings batch overnight

    def __init__(self, tracked_party_names: list[str]) -> None:
        self.tracked_party_names = tracked_party_names

    async def poll(self) -> list[MonitorEvent]:
        raise NotImplementedError(
            "PacerMonitor is a stub. See module docstring for endpoints + "
            "the free CourtListener alternative."
        )

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError("PacerMonitor is a stub.")
