#!/usr/bin/env python3
"""Refresh official weekly CFTC gold positioning and WGC monthly ETF flow data.

CFTC is fetched from its public Socrata API. WGC is parsed from its public
monthly research commentary. If WGC changes its page structure or blocks
anonymous access, its status is marked unavailable; no synthetic values are used.
"""
from __future__ import annotations
import json
import re
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

OUT = Path("data/capital-flow.json")
UA = "GOLD-AI-capital-flow/1.0 (public data refresh)"


def get(url: str) -> bytes:
    req = Request(url, headers={"User-Agent": UA, "Accept": "application/json,text/html"})
    with urlopen(req, timeout=30) as response:
        return response.read()


def number(row: dict, key: str) -> float:
    value = float(str(row[key]).replace(",", ""))
    if value < 0:
        raise ValueError(f"negative CFTC value in {key}")
    return value


def fetch_cftc() -> dict:
    params = {
        "$select": "report_date_as_yyyy_mm_dd,noncomm_positions_long_all,noncomm_positions_short_all,open_interest_all",
        "$where": "cftc_contract_market_code='088691'",
        "$order": "report_date_as_yyyy_mm_dd DESC",
        "$limit": "2",
    }
    url = "https://publicreporting.cftc.gov/resource/6dca-aqww.json?" + urlencode(params)
    rows = json.loads(get(url))
    if not isinstance(rows, list) or not rows:
        raise ValueError("CFTC returned no COMEX gold records")
    latest = rows[0]
    long_now = number(latest, "noncomm_positions_long_all")
    short_now = number(latest, "noncomm_positions_short_all")
    oi_now = number(latest, "open_interest_all")
    result = {
        "status": "ok",
        "source": "CFTC Legacy Futures Only",
        "source_url": "https://publicreporting.cftc.gov/Commitments-of-Traders/Legacy-Futures-Only/6dca-aqww",
        "report_date": latest["report_date_as_yyyy_mm_dd"][:10],
        "noncommercial_long": int(long_now),
        "noncommercial_short": int(short_now),
        "net_position": int(long_now - short_now),
        "open_interest": int(oi_now),
    }
    if len(rows) > 1:
        prev = rows[1]
        prev_net = number(prev, "noncomm_positions_long_all") - number(prev, "noncomm_positions_short_all")
        prev_oi = number(prev, "open_interest_all")
        result["net_change"] = int((long_now - short_now) - prev_net)
        result["oi_change"] = int(oi_now - prev_oi)
        result["previous_report_date"] = prev["report_date_as_yyyy_mm_dd"][:10]
    return result


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip:
            self.skip -= 1
    def handle_data(self, data):
        if not self.skip:
            text = " ".join(data.split())
            if text:
                self.parts.append(text)


def fetch_wgc() -> dict:
    base = "https://www.gold.org/goldhub/research/gold-etfs-holdings-and-flows"
    errors = []
    # The WGC publishes a monthly article under /YYYY/MM; probe current and
    # preceding months so the weekly job still works near a publication boundary.
    now = datetime.now(timezone.utc)
    candidates = []
    for offset in range(3):
        month_index = now.year * 12 + now.month - 1 - offset
        year, month0 = divmod(month_index, 12)
        candidates.append(f"{base}/{year}/{month0 + 1:02d}")
    for url in candidates:
        try:
            raw = get(url).decode("utf-8", "replace")
            parser = TextExtractor()
            parser.feed(raw)
            text = " ".join(parser.parts)
            # Match explicit global fund-flow statement; do not infer a value
            # from AUM changes or holdings tonnage.
            patterns = [
                re.compile(r"(?:saw|recorded|posted|experienced)\s+(?:modest\s+|net\s+)?(inflows|outflows)\s+of\s+US\$\s*([0-9]+(?:\.[0-9]+)?)\s*(bn|billion|mn|million)", re.I),
                re.compile(r"(?:global gold ETFs?|global physically-backed gold ETFs?).{0,180}?(inflows|outflows)\s+of\s+US\$\s*([0-9]+(?:\.[0-9]+)?)\s*(bn|billion|mn|million)", re.I),
            ]
            match = next((m for pattern in patterns for m in pattern.finditer(text)), None)
            if not match:
                errors.append(f"{url}: flow statement not parsed")
                continue
            direction, amount, unit = match.groups()
            value = float(amount)
            if unit.lower() in ("mn", "million"):
                value /= 1000.0
            if direction.lower() == "outflows":
                value = -value
            title_match = re.search(r"<title[^>]*>(.*?)</title>", raw, re.I | re.S)
            title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else "World Gold Council Gold ETF flows"
            date_match = re.search(r"(?:Published:|published_time.?content=)[^0-9]*(\d{1,2}\s+[A-Za-z]+,?\s+\d{4}|\d{4}-\d{2}-\d{2})", raw, re.I)
            published = date_match.group(1) if date_match else None
            return {
                "status": "ok",
                "source": "World Gold Council",
                "source_url": url,
                "title": title,
                "published": published,
                "flow_usd_bn": round(value, 3),
                "direction": "inflow" if value > 0 else "outflow" if value < 0 else "flat",
                "unit": "USD billion",
                "note": "Monthly global physically-backed gold ETF fund flows reported by WGC; positive=inflow, negative=outflow.",
            }
        except (HTTPError, URLError, TimeoutError, ValueError) as exc:
            errors.append(f"{url}: {exc}")
    return {
        "status": "unavailable",
        "source": "World Gold Council",
        "source_url": "https://www.gold.org/goldhub/data/gold-etfs-holdings-and-flows",
        "error": "; ".join(errors[-3:]) or "No current WGC report could be parsed",
        "note": "No number is shown unless it can be extracted from an official WGC report.",
    }


def main() -> int:
    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cftc": None,
        "wgc_etf": None,
    }
    try:
        result["cftc"] = fetch_cftc()
        print("CFTC OK:", result["cftc"]["report_date"], result["cftc"]["net_position"])
    except Exception as exc:
        result["cftc"] = {"status": "unavailable", "source": "CFTC", "error": str(exc),
                          "source_url": "https://publicreporting.cftc.gov/Commitments-of-Traders/Legacy-Futures-Only/6dca-aqww"}
        print("CFTC unavailable:", exc)
    result["wgc_etf"] = fetch_wgc()
    print("WGC:", result["wgc_etf"]["status"], result["wgc_etf"].get("flow_usd_bn", result["wgc_etf"].get("error")))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    # Always publish the structured status file, even when one upstream source is
    # temporarily unavailable. The dashboard can then explain the outage instead
    # of receiving a 404 or keeping an indefinitely blank panel.
    if result["cftc"]["status"] != "ok" or result["wgc_etf"]["status"] != "ok":
        print("One or more official sources are unavailable; publishing status without inventing values.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
