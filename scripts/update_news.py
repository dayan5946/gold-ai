#!/usr/bin/env python3
"""Collect source-linked macro headlines for the GOLD AI dashboard."""
import datetime as dt
import email.utils
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

FEEDS = [
    ("Federal Reserve · official", "https://www.federalreserve.gov/feeds/press_all.xml"),
    ("BLS · CPI official", "https://www.bls.gov/feed/cpi.rss"),
    ("BLS · Employment Situation official", "https://www.bls.gov/feed/empsit.rss"),
    ("BLS · latest indicators official", "https://www.bls.gov/feed/bls_latest.rss"),
    ("BEA · official", "https://apps.bea.gov/rss/rss.xml"),
    ("Google News · secondary coverage", "https://news.google.com/rss/search?q=(gold+OR+XAUUSD)+AND+(Federal+Reserve+OR+inflation+OR+jobs+OR+US+dollar)&hl=en-US&gl=US&ceid=US:en"),
]
KEYWORDS = ("gold", "xau", "federal reserve", "fed ", "interest rate", "inflation",
            "consumer price", "cpi", "pce", "payroll", "employment", "unemployment",
            "jobs", "dollar", "treasury yield", "bond yield", "gdp", "central bank",
            "monetary policy", "fomc", "producer price", "ppi", "job openings")
NOW = dt.datetime.now(dt.timezone.utc)
items, seen = [], set()

def clean(value):
    value = re.sub(r"<[^>]+>", " ", value or "")
    return re.sub(r"\s+", " ", html.unescape(value)).strip()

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

def classify(title, description):
    text = (title + " " + description).lower()
    if any(x in text for x in ("fomc", "federal reserve", "fed funds", "interest rate", "monetary policy", "rate decision", "powell")):
        return "سیاست پولی فدرال رزرو", "high"
    if any(x in text for x in ("consumer price", "cpi", "pce", "inflation", "producer price", "ppi")):
        return "تورم آمریکا", "high"
    if any(x in text for x in ("nonfarm payroll", "employment situation", "unemployment rate", "jobless claims", "job openings", "employment report", "wage growth")):
        return "بازار کار آمریکا", "high"
    if any(x in text for x in ("gdp", "gross domestic product", "retail sales", " ism ", "pmi", "treasury yield", "dollar")):
        return "داده‌های اقتصاد و دلار", "medium"
    return "خبر اقتصادی مرتبط", "medium"

for source, url in FEEDS:
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "GOLD-AI-NewsBot/1.1"})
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
            if published and (NOW - published).total_seconds() > 7 * 86400:
                continue
            key = link.split("?")[0].rstrip("/")
            if key in seen:
                continue
            seen.add(key)
            category, importance = classify(title, desc)
            items.append({
                "title": title[:240], "description": desc[:500],
                "url": link, "source": source, "category": category,
                "importance": importance,
                "publishedAt": published.isoformat() if published else None
            })
    except Exception as exc:
        print(f"Feed unavailable: {source}: {exc}")

items.sort(key=lambda x: x["publishedAt"] or "", reverse=True)
output = {
    "updatedAt": NOW.isoformat(),
    "items": items[:40],
    "sources": [
        {"name": "Federal Reserve", "url": "https://www.federalreserve.gov/feeds/feeds.htm"},
        {"name": "BLS RSS", "url": "https://www.bls.gov/feed/"},
        {"name": "BEA", "url": "https://www.bea.gov/news/blog"}
    ],
    "note": "Official headlines are prioritized. Market impact is heuristic; consensus forecasts are not supplied by these RSS feeds."
}
Path("news.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {len(output['items'])} relevant headlines")
