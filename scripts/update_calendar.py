#!/usr/bin/env python3
"""Refresh the US high/medium-impact economic calendar from Trading Economics."""
import datetime as dt
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

UTC = dt.timezone.utc
now = dt.datetime.now(UTC)
start = (now - dt.timedelta(days=3)).date().isoformat()
end = (now + dt.timedelta(days=21)).date().isoformat()
api_key = os.environ.get("TRADING_ECONOMICS_API_KEY") or "guest:guest"
country = urllib.parse.quote("united states", safe="")
url = (f"https://api.tradingeconomics.com/calendar/country/{country}/"
       f"{start}/{end}?c={urllib.parse.quote(api_key, safe=':')}&f=json")

output = {
    "updatedAt": now.isoformat(),
    "source": "Trading Economics Calendar API",
    "sourceUrl": "https://tradingeconomics.com/calendar",
    "status": "unavailable",
    "items": [],
    "note": "Consensus forecasts may be limited in guest mode. Empty fields mean the provider did not supply a value."
}
try:
    req = urllib.request.Request(url, headers={"User-Agent": "GOLD-AI-EconomicCalendar/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, list):
        raise ValueError("Calendar API returned an unexpected response")
    items = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        try:
            importance = int(row.get("Importance") or 0)
        except (TypeError, ValueError):
            importance = 0
        if importance < 2:
            continue
        event_date = row.get("Date")
        if not event_date:
            continue
        # Trading Economics normally returns a locale-style date string.
        parsed = None
        for fmt in ("%m/%d/%Y %I:%M:%S %p", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = dt.datetime.strptime(event_date, fmt).replace(tzinfo=UTC)
                break
            except (TypeError, ValueError):
                pass
        if parsed is None:
            try:
                parsed = dt.datetime.fromisoformat(str(event_date).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=UTC)
                parsed = parsed.astimezone(UTC)
            except ValueError:
                continue
        if not (now - dt.timedelta(days=3) <= parsed <= now + dt.timedelta(days=21)):
            continue
        source_url = row.get("SourceURL") or ""
        if source_url and not source_url.startswith("https://"):
            source_url = ""
        path = row.get("URL") or ""
        event_url = "https://tradingeconomics.com" + path if str(path).startswith("/") else "https://tradingeconomics.com/calendar"
        items.append({
            "date": parsed.isoformat(),
            "event": str(row.get("Event") or row.get("Category") or "رویداد اقتصادی")[:180],
            "category": str(row.get("Category") or "")[:120],
            "country": str(row.get("Country") or "United States"),
            "reference": str(row.get("Reference") or ""),
            "actual": str(row.get("Actual") or ""),
            "forecast": str(row.get("Forecast") or ""),
            "previous": str(row.get("Previous") or ""),
            "revised": str(row.get("Revised") or ""),
            "importance": importance,
            "dateSpan": str(row.get("DateSpan") or ""),
            "source": str(row.get("Source") or "Trading Economics"),
            "sourceUrl": source_url,
            "url": event_url
        })
    items.sort(key=lambda x: x["date"])
    output["items"] = items[:250]
    output["status"] = "ok"
    print(f"Fetched {len(output['items'])} US medium/high-impact calendar events")
except Exception as exc:
    output["error"] = str(exc)[:400]
    print(f"Calendar feed unavailable: {exc}")

Path("calendar.json").write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
