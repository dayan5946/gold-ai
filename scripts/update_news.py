#!/usr/bin/env python3
"""Build a small, source-linked XAUUSD macro news feed from public RSS."""
import datetime as dt
import email.utils
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEEDS = [
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("Bureau of Labor Statistics", "https://www.bls.gov/feed/bls_latest.rss"),
    ("Bureau of Economic Analysis", "https://apps.bea.gov/rss/rss.xml"),
    ("Google News · Gold and US economy", "https://news.google.com/rss/search?q=(gold+OR+XAUUSD)+AND+(Federal+Reserve+OR+inflation+OR+jobs+OR+US+dollar)&hl=en-US&gl=US&ceid=US:en"),
]
KEYWORDS = ("gold", "xau", "federal reserve", "fed ", "interest rate", "inflation",
            "consumer price", "cpi", "pce", "payroll", "employment", "unemployment",
            "jobs", "dollar", "treasury yield", "bond yield", "gdp", "central bank",
            "monetary policy", "fomc")
NOW = dt.datetime.now(dt.timezone.utc)
items, seen = [], set()

def clean(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\\s+", " ", html.unescape(value)).strip()

def parse_date(value):
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except Exception:
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed.astimezone(dt.timezone.utc)
        except Exception:
            return None

for source, url in FEEDS:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "GOLD-AI-NewsBot/1.0"})
        with urllib.request.urlopen(request, timeout=18) as response:
            root = ET.fromstring(response.read())
        entries = root.findall(".//item")
        if not entries:
            entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")
        for entry in entries:
            def child_text(*names):
                for name in names:
                    node = entry.find(name)
                    if node is not None and node.text:
                        return node.text
                return ""
            title = clean(child_text("title", "{http://www.w3.org/2005/Atom}title"))
            link = child_text("link")
            if not link:
                node = entry.find("{http://www.w3.org/2005/Atom}link")
                link = node.attrib.get("href", "") if node is not None else ""
            desc = clean(child_text("description", "summary", "{http://www.w3.org/2005/Atom}summary"))
            date_raw = child_text("pubDate", "published", "updated",
                                  "{http://www.w3.org/2005/Atom}published",
                                  "{http://www.w3.org/2005/Atom}updated")
            published = parse_date(date_raw)
            haystack = (title + " " + desc).lower()
            if not title or not link.startswith("https://") or not any(k in haystack for k in KEYWORDS):
                continue
            if published and (NOW - published).total_seconds() > 10 * 86400:
                continue
            key = link.split("?")[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            items.append({
                "title": title[:240], "description": desc[:500],
                "url": link, "source": source,
                "publishedAt": published.isoformat() if published else None
            })
    except Exception as exc:
        print(f"Feed unavailable: {source}: {exc}")

items.sort(key=lambda x: x["publishedAt"] or "", reverse=True)
output = {"updatedAt": NOW.isoformat(), "items": items[:30],
          "note": "Public RSS headlines. Impact labels are heuristic, not investment advice."}
Path("news.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\\n", encoding="utf-8")
print(f"Wrote {len(output['items'])} relevant headlines")
