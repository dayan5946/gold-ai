#!/usr/bin/env python3
"""Fetch verified US macro releases from official RSS feeds for GOLD AI.
This module reports headlines only. Direction is determined later from XAUUSD
price reaction, never guessed from headline keywords.
"""
import email.utils
import hashlib
import json
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from pathlib import Path

FEEDS = [
    ("Federal Reserve · Monetary Policy", "https://www.federalreserve.gov/feeds/press_monetary.xml", "federalreserve.gov"),
    ("BLS · CPI inflation", "https://blsmon1.bls.gov/feed/cpi.rss", "blsmon1.bls.gov"),
    ("BLS · Employment", "https://blsmon1.bls.gov/feed/empsit.rss", "blsmon1.bls.gov"),
    ("BLS · PPI inflation", "https://blsmon1.bls.gov/feed/ppi.rss", "blsmon1.bls.gov"),
    ("BEA · Economic releases", "https://apps.bea.gov/rss/rss.xml", "bea.gov"),
    ("ECB · Press releases", "https://www.ecb.europa.eu/rss/press.html", "ecb.europa.eu"),
    ("Bank of Japan · News", "https://www.boj.or.jp/en/rss/whatsnew.xml", "boj.or.jp"),
]
KEYWORDS = re.compile(r"fed|fomc|interest rate|monetary|inflation|consumer price|producer price|employment|payroll|unemployment|jobs report|pce|gdp|treasury|economic growth|central bank|ecb|boj|bank of japan|euro area|tariff|sanction|geopolit|war|conflict|ceasefire|safe haven|safe-haven", re.I)
NOW = datetime.now(timezone.utc)
CUTOFF = NOW - timedelta(hours=72)

def text_of(node, names):
    for name in names:
        found = node.find(name)
        if found is not None and found.text:
            return found.text.strip()
    return ""

def parse_date(value):
    if not value:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(value)
    except Exception:
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except Exception:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

items, errors = [], []
for source, url, domain in FEEDS:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "GOLD-AI-NewsMonitor/1.0 (+https://github.com/dayan5946/gold-ai)", "Accept": "application/rss+xml, application/xml, text/xml"})
        with urllib.request.urlopen(req, timeout=15) as response:
            raw = response.read(2_000_000)
        root = ET.fromstring(raw)
        nodes = root.findall(".//item")
        if not nodes:
            nodes = root.findall(".//{*}entry")
        for node in nodes:
            title = text_of(node, ["title", "{*}title"])
            link = text_of(node, ["link", "{*}link"])
            if not link:
                link_node = node.find("{*}link")
                if link_node is not None:
                    link = link_node.attrib.get("href", "")
            summary = text_of(node, ["description", "summary", "{*}summary", "{*}content"])
            date_text = text_of(node, ["pubDate", "published", "updated", "{*}published", "{*}updated"])
            published = parse_date(date_text)
            if not title or not link or not published or published < CUTOFF or published > NOW + timedelta(minutes=10):
                continue
            if not KEYWORDS.search(title + " " + summary):
                continue
            identity = hashlib.sha256((domain + "|" + link).encode()).hexdigest()[:20]
            items.append({
                "id": identity, "title": re.sub(r"\s+", " ", title)[:350],
                "summary": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", summary))[:700],
                "url": link, "source": source, "domain": domain,
                "publishedAt": int(published.timestamp() * 1000),
                "verifiedSource": True, "direction": "PENDING",
            })
    except Exception as exc:
        errors.append({"source": source, "error": str(exc)[:180]})

unique = {item["id"]: item for item in items}
ordered = sorted(unique.values(), key=lambda item: item["publishedAt"], reverse=True)[:60]
payload = {
    "generatedAt": int(time.time() * 1000),
    "status": "error" if not ordered and errors else ("partial" if errors else "ok"),
    "provider": "Official central-bank and statistical-agency RSS feeds",
    "items": ordered,
    "sourceErrors": errors,
    "directionMethod": "Headline sentiment is not guessed. XAUUSD price reaction after publication determines the live bias.",
}
out = Path("data/gold-news.json")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Published {len(ordered)} recent macro headlines; {len(errors)} feed errors")
