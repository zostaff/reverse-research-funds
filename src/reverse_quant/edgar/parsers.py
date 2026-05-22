"""XML / HTML parsers for EDGAR filings."""

from __future__ import annotations

import re
from typing import Any
from xml.etree import ElementTree as ET

from bs4 import BeautifulSoup

# 13F information-table XML uses a namespace; ElementTree wants the prefix stripped.
_NS_STRIP_RE = re.compile(r"\{[^}]+\}")


def _strip_ns(tag: str) -> str:
    return _NS_STRIP_RE.sub("", tag)


def parse_13f_holdings(xml_text: str) -> list[dict[str, Any]]:
    """Parse a 13F information-table XML into a list of holding dicts."""
    root = ET.fromstring(xml_text)
    holdings: list[dict[str, Any]] = []
    for info in root.iter():
        if _strip_ns(info.tag) != "infoTable":
            continue
        row: dict[str, Any] = {}
        for child in info:
            key = _strip_ns(child.tag)
            if list(child):
                # nested element: e.g. shrsOrPrnAmt
                nested: dict[str, str] = {}
                for sub in child:
                    nested[_strip_ns(sub.tag)] = (sub.text or "").strip()
                row[key] = nested
            else:
                row[key] = (child.text or "").strip()
        holdings.append(row)
    return holdings


# Standard Form ADV Part 2A item headings — case-insensitive substring match.
_ADV_PART_2A_ITEMS: list[tuple[str, str]] = [
    ("item_2_material_changes", "material changes"),
    ("item_4_advisory_business", "advisory business"),
    ("item_5_fees_and_compensation", "fees and compensation"),
    ("item_6_performance_based_fees", "performance"),
    ("item_8_methods_of_analysis", "methods of analysis"),
    ("item_10_other_financial_industry", "other financial industry"),
    ("item_11_code_of_ethics", "code of ethics"),
    ("item_12_brokerage_practices", "brokerage practices"),
    ("item_13_review_of_accounts", "review of accounts"),
    ("item_14_client_referrals", "client referrals"),
    ("item_17_voting_client_securities", "voting client securities"),
]


def parse_adv_brochure_sections(html_or_text: str) -> dict[str, str]:
    """Best-effort split of a Form ADV Part 2A brochure into standard items.

    Strategy: pull all visible text via BeautifulSoup (falls back to raw input if not HTML),
    locate each item heading by substring match, slice the text between heading boundaries.
    Designed for downstream LLM consumption, not legal-grade parsing.
    """
    # If it looks like HTML, extract text.
    if "<" in html_or_text and ">" in html_or_text:
        soup = BeautifulSoup(html_or_text, "lxml")
        text = soup.get_text("\n", strip=True)
    else:
        text = html_or_text

    # Find anchor positions for each item heading.
    lower = text.lower()
    anchors: list[tuple[str, int]] = []
    for key, needle in _ADV_PART_2A_ITEMS:
        idx = lower.find(needle)
        if idx != -1:
            anchors.append((key, idx))
    anchors.sort(key=lambda t: t[1])

    sections: dict[str, str] = {}
    for i, (key, start) in enumerate(anchors):
        end = anchors[i + 1][1] if i + 1 < len(anchors) else len(text)
        sections[key] = text[start:end].strip()

    if not sections:
        sections["full_text"] = text
    return sections
