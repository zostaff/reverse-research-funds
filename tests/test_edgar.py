"""EDGAR client tests with httpx MockTransport — no real network."""

from __future__ import annotations

import json
from datetime import date

import httpx
import pytest

from reverse_quant.edgar import EdgarClient, parse_13f_holdings, parse_adv_brochure_sections


def _mock_handler(routes: dict[str, tuple[int, str, str]]):
    """Build an httpx MockTransport routing by URL substring."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        for needle, (status, body, ctype) in routes.items():
            if needle in url:
                return httpx.Response(status_code=status, content=body, headers={"content-type": ctype})
        return httpx.Response(404, text=f"no mock for {url}")

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_get_filings_filters_by_form_and_date():
    submissions = {
        "filings": {
            "recent": {
                "form": ["13F-HR", "13F-HR/A", "10-K"],
                "accessionNumber": ["0001-1", "0001-2", "0001-3"],
                "filingDate": ["2024-02-14", "2023-11-14", "2024-03-15"],
                "primaryDocument": ["a.xml", "b.xml", "c.htm"],
            }
        }
    }
    transport = _mock_handler({"submissions/CIK": (200, json.dumps(submissions), "application/json")})
    async with httpx.AsyncClient(transport=transport) as ac:
        edg = EdgarClient(client=ac)
        out = await edg.get_filings("0001234567", "13F-HR", since=date(2024, 1, 1))
        assert len(out) == 1
        assert out[0]["accession_number"] == "0001-1"
        await edg.aclose()


@pytest.mark.asyncio
async def test_fetch_13f_caches_to_disk(tmp_path, monkeypatch):
    # Direct cache dir to tmp_path
    from reverse_quant import config as cfg_mod

    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    cfg_mod.get_config.cache_clear()
    cfg = cfg_mod.get_config()
    cfg.raw_dir = tmp_path / "raw"

    index_payload = {
        "directory": {"item": [{"name": "informationtable.xml"}]}
    }
    xml_body = '<?xml version="1.0"?><informationTable></informationTable>'

    routes = {
        "/index.json": (200, json.dumps(index_payload), "application/json"),
        "informationtable.xml": (200, xml_body, "application/xml"),
    }
    transport = _mock_handler(routes)
    async with httpx.AsyncClient(transport=transport) as ac:
        edg = EdgarClient(client=ac, config=cfg)
        result = await edg.fetch_13f(accession_number="0001234567-25-000001", cik="0001234567")
        assert "informationTable" in result
        # second call must come from disk cache — wipe transport
        empty_transport = _mock_handler({})
        async with httpx.AsyncClient(transport=empty_transport) as ac2:
            edg2 = EdgarClient(client=ac2, config=cfg)
            cached = await edg2.fetch_13f("0001234567-25-000001", "0001234567")
            assert cached == result
            await edg2.aclose()
        await edg.aclose()


def test_parse_13f_holdings():
    xml = """<?xml version="1.0"?>
    <informationTable xmlns="http://www.sec.gov/edgar/document/thirteenf/informationtable">
      <infoTable>
        <nameOfIssuer>ACME CORP</nameOfIssuer>
        <cusip>000000000</cusip>
        <value>123456</value>
        <shrsOrPrnAmt>
          <sshPrnamt>1000</sshPrnamt>
          <sshPrnamtType>SH</sshPrnamtType>
        </shrsOrPrnAmt>
      </infoTable>
    </informationTable>"""
    out = parse_13f_holdings(xml)
    assert len(out) == 1
    assert out[0]["nameOfIssuer"] == "ACME CORP"
    assert out[0]["shrsOrPrnAmt"]["sshPrnamt"] == "1000"


def test_parse_adv_brochure_sections_finds_items():
    text = (
        "Item 4 Advisory Business\n"
        "We advise institutional clients.\n\n"
        "Item 8 Methods of Analysis, Investment Strategies and Risk of Loss\n"
        "We use quantitative methods and machine learning.\n\n"
        "Item 11 Code of Ethics, Participation or Interest in Client Transactions and Personal Trading\n"
        "We maintain a code of ethics."
    )
    sections = parse_adv_brochure_sections(text)
    assert "item_4_advisory_business" in sections
    assert "item_8_methods_of_analysis" in sections
    assert "machine learning" in sections["item_8_methods_of_analysis"]
