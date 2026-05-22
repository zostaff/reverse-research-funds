"""Async client for SEC EDGAR.

SEC requires:
  1. A descriptive User-Agent containing contact info.
  2. <= 10 requests / second from any single IP.

We cache every successful fetch under data/raw/edgar/{cik}/{accession}.{ext}
so subsequent runs are free.
"""

from __future__ import annotations

import asyncio
import time
from datetime import date
from pathlib import Path
from typing import Any, Literal

import httpx
import structlog

from reverse_quant.config import Config, get_config

log = structlog.get_logger(__name__)

EDGAR_BASE = "https://www.sec.gov"
EDGAR_DATA = "https://data.sec.gov"
FormType = Literal["13F-HR", "ADV", "13D", "13G"]


class _RateLimiter:
    """Simple token-bucket-style limiter: max_per_sec requests per second."""

    def __init__(self, max_per_sec: int = 10) -> None:
        self.min_interval = 1.0 / max_per_sec
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self.min_interval - (now - self._last)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last = time.monotonic()


class EdgarClient:
    """Async EDGAR client with disk caching and SEC-compliant rate limiting."""

    def __init__(
        self,
        user_agent: str | None = None,
        *,
        config: Config | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config or get_config()
        self.user_agent = user_agent or self.config.edgar_user_agent
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            headers={"User-Agent": self.user_agent, "Accept-Encoding": "gzip, deflate"},
            timeout=httpx.Timeout(30.0),
        )
        self._limiter = _RateLimiter(max_per_sec=10)
        self.cache_dir = self.config.raw_dir / "edgar"

    async def __aenter__(self) -> EdgarClient:
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    # ----- public API ---------------------------------------------------------

    async def get_filings(
        self,
        cik: str,
        form_type: FormType,
        since: date | None = None,
    ) -> list[dict[str, Any]]:
        """Return all filings of a given form type for a CIK, optionally since a date."""
        cik_padded = str(cik).lstrip("0").zfill(10)
        url = f"{EDGAR_DATA}/submissions/CIK{cik_padded}.json"
        payload = await self._get_json(url)

        recent = payload.get("filings", {}).get("recent", {})
        forms = recent.get("form", [])
        accessions = recent.get("accessionNumber", [])
        dates = recent.get("filingDate", [])
        primary_docs = recent.get("primaryDocument", [])

        out: list[dict[str, Any]] = []
        for form, acc, dt, doc in zip(forms, accessions, dates, primary_docs, strict=False):
            if not form.startswith(form_type):
                continue
            if since is not None:
                try:
                    filing_date = date.fromisoformat(dt)
                except ValueError:
                    continue
                if filing_date < since:
                    continue
            out.append(
                {
                    "form": form,
                    "accession_number": acc,
                    "filing_date": dt,
                    "primary_document": doc,
                    "cik": cik_padded,
                }
            )
        return out

    async def fetch_13f(self, accession_number: str, cik: str) -> str:
        """Return raw XML of a 13F's INFORMATION TABLE."""
        cik_int = int(str(cik).lstrip("0"))
        acc_nodashes = accession_number.replace("-", "")
        index_url = (
            f"{EDGAR_BASE}/cgi-bin/browse-edgar"
            f"?action=getcompany&CIK={cik_int}&type=13F&dateb=&owner=include&count=40"
        )
        # The information-table xml is conventionally at:
        # /Archives/edgar/data/{cik}/{acc-nodashes}/{accession}-index.htm
        # We pull the index json directly:
        index_json_url = (
            f"{EDGAR_BASE}/Archives/edgar/data/{cik_int}/{acc_nodashes}/index.json"
        )
        cache_path = self.cache_dir / cik_int.__str__() / f"{accession_number}.xml"
        if cache_path.exists():
            return cache_path.read_text(encoding="utf-8")

        index = await self._get_json(index_json_url)
        xml_name = _find_information_table(index)
        if xml_name is None:
            log.warning("13f.no_information_table", accession=accession_number, browse=index_url)
            raise FileNotFoundError(
                f"No information-table XML found in {accession_number}"
            )
        xml_url = f"{EDGAR_BASE}/Archives/edgar/data/{cik_int}/{acc_nodashes}/{xml_name}"
        xml_text = await self._get_text(xml_url)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(xml_text, encoding="utf-8")
        return xml_text

    async def fetch_adv(self, cik: str, year: int) -> str:
        """Return raw text of Form ADV brochure for a given year (best-effort).

        EDGAR does not host the IARD brochures directly under standard ADV form code; this
        method looks for ADV-related filings on or before the year and returns the most recent
        primary document body. For full annual brochures, the canonical source is the SEC's
        IAPD: https://adviserinfo.sec.gov/  — that path is recommended for production use.
        """
        cutoff = date(year, 12, 31)
        filings = await self.get_filings(cik, form_type="ADV", since=date(year, 1, 1))
        filings = [f for f in filings if date.fromisoformat(f["filing_date"]) <= cutoff]
        if not filings:
            raise FileNotFoundError(f"No ADV filings for CIK {cik} in {year}")
        latest = max(filings, key=lambda f: f["filing_date"])
        cik_int = int(latest["cik"].lstrip("0"))
        acc_nodashes = latest["accession_number"].replace("-", "")
        url = (
            f"{EDGAR_BASE}/Archives/edgar/data/{cik_int}/{acc_nodashes}/"
            f"{latest['primary_document']}"
        )
        cache_path = (
            self.cache_dir / str(cik_int) / f"adv_{year}_{latest['accession_number']}.html"
        )
        if cache_path.exists():
            return cache_path.read_text(encoding="utf-8")
        text = await self._get_text(url)
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(text, encoding="utf-8")
        return text

    # ----- internals ----------------------------------------------------------

    async def _get_text(self, url: str) -> str:
        await self._limiter.wait()
        resp = await self._client.get(url)
        resp.raise_for_status()
        return resp.text

    async def _get_json(self, url: str) -> dict[str, Any]:
        await self._limiter.wait()
        resp = await self._client.get(url)
        resp.raise_for_status()
        data: dict[str, Any] = resp.json()
        return data


def _find_information_table(index_json: dict[str, Any]) -> str | None:
    items = index_json.get("directory", {}).get("item", [])
    for item in items:
        name: str = item.get("name", "")
        if name.endswith(".xml") and "informationtable" in name.lower():
            return name
    # Fallback: any *_information_table.xml-style name
    for item in items:
        name = item.get("name", "")
        if name.endswith(".xml") and "info" in name.lower():
            return name
    return None


def cache_path_for(config: Config, cik: str, accession: str, ext: str = "xml") -> Path:
    return config.raw_dir / "edgar" / str(int(str(cik).lstrip("0"))) / f"{accession}.{ext}"
