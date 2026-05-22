"""Stub: regulator press-release monitor (SEC / SEBI / FCA / ESMA / BaFin).

Most regulators publish a press-release RSS feed. Implementation pattern:

  - SEC:   https://www.sec.gov/news/pressreleases.rss
  - SEBI:  https://www.sebi.gov.in/sebirss.xml  (and per-section variants)
  - FCA:   https://www.fca.org.uk/news/rss.xml
  - ESMA:  https://www.esma.europa.eu/news-events/news/rss.xml
  - BaFin: https://www.bafin.de/SiteGlobals/Functions/RSSNewsfeed/EN/RSSNewsfeed.xml

For each entry:
  - Title + description usually mention named parties; entity match against
    `tracked_entities.legal_name` and aliases.
  - Hash the description for source_document_hash.
  - Emit MonitorEvent with event_type='press_release_<regulator>'.

`feedparser` (already in deps) handles the dialect differences across these feeds.

NOTE: press releases are themselves not the regulatory action — they typically
LINK to the order/notice PDF. The downstream enrichment pipeline should follow
the link and re-cache the PDF for hostile_review / triangulation.
"""

from __future__ import annotations

from reverse_quant.monitors.base import MonitorEvent


class RegulatorPressMonitor:
    source_name: str = "regulator_press"
    poll_interval_seconds: int = 3600

    def __init__(self, tracked_entity_aliases: list[str]) -> None:
        self.tracked_entity_aliases = tracked_entity_aliases

    async def poll(self) -> list[MonitorEvent]:
        raise NotImplementedError(
            "RegulatorPressMonitor is a stub. Feed URLs in module docstring."
        )

    async def fetch_full_content(self, event_id: str) -> str:
        raise NotImplementedError("RegulatorPressMonitor is a stub.")
