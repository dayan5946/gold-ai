#!/usr/bin/env python3
"""Build a free US macro calendar from official BLS, BEA and Federal Reserve schedules.

Official schedules provide release dates/times, not market consensus forecasts or actuals.
All event times are stored in UTC after conversion from America/New_York.
"""
import datetime as dt
import csv
import io
import html
import json
import os
import re
import urllib.parse
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
ET = ZoneInfo("America/New_York")
NOW = dt.datetime.now(UTC)
START = NOW - dt.timedelta(days=3)
END = NOW + dt.timedelta(days=45)
OUT = Path("calendar.json")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; GOLD-AI-EconomicCalendar/1.0)", "Accept": "text/calendar,text/html,application/xhtml+xml"}
MONTHS = {name: i for i, name in enumerate(("January","February","March","April","May","June","July","August","September","October","November","December"), 1)}
MONTH_PATTERN = "|".join(MONTHS)

def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=25) as response:
        return response.read().decode("utf-8", "replace")

def as_utc(local_dt):
    return local_dt.replace(tzinfo=ET).astimezone(UTC)

def in_window(value):
    return START <= value <= END

def event_record(date, title, category, importance, source, source_url, url, reference=""):
    return {
        "date": date.astimezone(UTC).isoformat(),
        "event": title[:180],
        "category": category,
        "country": "United States",
        "reference": reference,
        "actual": "",
        "forecast": "",
        "previous": "",
        "importance": importance,
        "source": source,
        "sourceUrl": source_url,
        "url": url,
        "dataType": "official_release_schedule"
    }

def parse_ics(text):
    unfolded = re.sub(r"\r?\n[ \t]", "", text)
    events, current = [], None
    for line in unfolded.splitlines():
        line = line.strip()
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT" and current is not None:
            events.append(current)
            current = None
        elif current is not None and ":" in line:
            key, value = line.split(":", 1)
            base = key.split(";", 1)[0].upper()
            current[base] = (key, value)
    return events

def decode_ics(value):
    return re.sub(r"\\([,;\\])", r"\1", value).replace("\\n", " ").strip()

def get_bls_events():
    """Read the BLS monthly HTML schedules; the ICS feed is not consistently parseable."""
    output = []
    important = (
        ("Consumer Price Index", "Inflation / CPI", 3),
        ("Employment Situation", "Employment / NFP", 3),
        ("Producer Price Index", "Inflation / PPI", 2),
        ("Job Openings and Labor Turnover", "Labor market / JOLTS", 2),
        ("Employment Cost Index", "Wages / Employment Cost", 2),
        ("Productivity and Costs", "Productivity", 2),
    )
    month_cursor = dt.date(START.year, START.month, 1)
    last_month = dt.date(END.year, END.month, 1)
    while month_cursor <= last_month:
        year, month = month_cursor.year, month_cursor.month
        page_url = f"https://www.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"
        raw = fetch(page_url)
        parser = TableParser()
        parser.feed(raw)
        for row in parser.rows:
            joined = " | ".join(row)
            date_match = re.search(rf"\b({MONTH_PATTERN})\s+(\d{{1,2}}),\s*(\d{{4}})\b", joined)
            time_match = re.search(r"\b(\d{{1,2}}):(\d{{2}})\s*(AM|PM)\b", joined, re.I)
            if not date_match:
                continue
            title = next((cell for cell in row if any(x[0].lower() in cell.lower() for x in important)), "")
            if not title:
                continue
            match = next(x for x in important if x[0].lower() in title.lower())
            try:
                day_month, day, event_year = MONTHS[date_match.group(1)], int(date_match.group(2)), int(date_match.group(3))
                if time_match:
                    hour = int(time_match.group(1)) % 12 + (12 if time_match.group(3).upper() == "PM" else 0)
                    minute = int(time_match.group(2))
                else:
                    hour, minute = 8, 30
                date = as_utc(dt.datetime(event_year, day_month, day, hour, minute))
            except ValueError:
                continue
            if in_window(date):
                output.append(event_record(date, title, match[1], match[2], "U.S. Bureau of Labor Statistics", page_url, "https://www.bls.gov/schedule/"))
        if month == 12:
            month_cursor = dt.date(year + 1, 1, 1)
        else:
            month_cursor = dt.date(year, month + 1, 1)
    return output

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows, self.row, self.cell = [], None, None
    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)
    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join(" ".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.rows.append(self.row)
            self.row = None

def get_bea_events():
    base = "https://www.bea.gov/news/schedule"
    output = []
    pages = [(base, NOW.year), (base + "/next-year", NOW.year + 1)]
    for page_url, year in pages:
        raw = fetch(page_url)
        parser = TableParser()
        parser.feed(raw)
        for row in parser.rows:
            joined = " | ".join(row)
            title = next((cell for cell in reversed(row) if any(k in cell.lower() for k in ("gdp", "personal income and outlays", "pce price", "personal consumption expenditures"))), "")
            if not title:
                continue
            date_match = re.search(rf"\b({MONTH_PATTERN})\s+(\d{{1,2}})\b", joined)
            time_match = re.search(r"\b(\d{1,2}):(\d{2})\s*(AM|PM)\b", joined, re.I)
            if not date_match:
                continue
            month, day = MONTHS[date_match.group(1)], int(date_match.group(2))
            try:
                if time_match:
                    hour = int(time_match.group(1)) % 12 + (12 if time_match.group(3).upper() == "PM" else 0)
                    minute = int(time_match.group(2))
                else:
                    hour, minute = 8, 30
                date = as_utc(dt.datetime(year, month, day, hour, minute))
            except ValueError:
                continue
            if not in_window(date):
                continue
            lower = title.lower()
            category = "GDP" if "gdp" in lower else "Inflation / PCE" if ("personal income and outlays" in lower or "pce price" in lower or "personal consumption expenditures" in lower) else "U.S. macroeconomic release"
            output.append(event_record(date, title, category, 3, "U.S. Bureau of Economic Analysis", page_url, page_url))
    return output

class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

def get_fomc_events():
    url = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
    parser = TextParser()
    parser.feed(fetch(url))
    text = " ".join(" ".join(parser.parts).split())
    output = []
    for year in (NOW.year, NOW.year + 1):
        marker = f"{year} FOMC Meetings"
        start = text.find(marker)
        if start < 0:
            continue
        tail = text[start + len(marker):]
        next_heading = re.search(r"\b\d{4} FOMC Meetings\b", tail)
        section = tail[:next_heading.start()] if next_heading else tail[:2500]
        pattern = re.compile(rf"\b({MONTH_PATTERN})\s+(\d{{1,2}})-(\d{{1,2}})(\*)?")
        for match in pattern.finditer(section):
            month = MONTHS[match.group(1)]
            day = int(match.group(3))
            try:
                # The policy statement is normally released on the second meeting day at 2:00 p.m. ET.
                date = as_utc(dt.datetime(year, month, day, 14, 0))
            except ValueError:
                continue
            if not in_window(date):
                continue
            title = "جلسه FOMC و تصمیم سیاست پولی" + (" همراه با پیش‌بینی‌های اقتصادی (SEP)" if match.group(4) else "")
            output.append(event_record(date, title, "سیاست پولی / نرخ بهره", 3, "Federal Reserve", url, url))
    return output

def get_trading_economics_events():
    """Fetch consensus, actual and previous values from Trading Economics when a secret API key is configured."""
    api_key = os.environ.get("TRADING_ECONOMICS_API_KEY", "").strip()
    if not api_key:
        return None
    start = START.date().isoformat()
    end = END.date().isoformat()
    query = urllib.parse.urlencode({"c": api_key, "f": "json"})
    url = f"https://api.tradingeconomics.com/calendar/country/united%20states/{start}/{end}?{query}"
    raw = fetch(url)
    rows = json.loads(raw)
    if not isinstance(rows, list):
        raise ValueError("Trading Economics response is not a JSON list")
    output = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_date = str(row.get("Date") or "").strip()
        if not raw_date:
            continue
        try:
            event_date = dt.datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            if event_date.tzinfo is None:
                event_date = event_date.replace(tzinfo=UTC)
            event_date = event_date.astimezone(UTC)
        except ValueError:
            continue
        if not in_window(event_date):
            continue
        title = str(row.get("Event") or row.get("Category") or "Economic release").strip()
        if not title:
            continue
        source_url = str(row.get("SourceURL") or "https://tradingeconomics.com/calendar")
        detail = str(row.get("URL") or "")
        if detail.startswith("/"):
            detail = "https://tradingeconomics.com" + detail
        elif not detail.startswith("https://"):
            detail = "https://tradingeconomics.com/calendar"
        try:
            importance = int(row.get("Importance") or 1)
        except (TypeError, ValueError):
            importance = 1
        output.append({
            "date": event_date.isoformat(),
            "event": title[:180],
            "category": str(row.get("Category") or "U.S. macroeconomic release"),
            "country": str(row.get("Country") or "United States"),
            "reference": str(row.get("Reference") or ""),
            "actual": str(row.get("Actual") or "").strip(),
            "forecast": str(row.get("Forecast") or "").strip(),
            "previous": str(row.get("Previous") or "").strip(),
            "revised": str(row.get("Revised") or "").strip(),
            "importance": max(1, min(3, importance)),
            "source": "Trading Economics · consensus survey",
            "sourceUrl": source_url,
            "url": detail,
            "dataType": "trading_economics_calendar",
            "lastUpdate": str(row.get("LastUpdate") or ""),
            "unit": str(row.get("Unit") or ""),
            "currency": str(row.get("Currency") or "")
        })
    return output

def get_fred_macro_snapshot():
    """Read recent public FRED observations without an API key."""
    url = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10,DTWEXBGS,DFII10"
    rows = list(csv.DictReader(io.StringIO(fetch(url))))
    labels = {
        "DGS10": ("بازده اوراق خزانه ۱۰ساله", "%", "yield"),
        "DTWEXBGS": ("شاخص گسترده دلار آمریکا", "index", "dollar"),
        "DFII10": ("بازده واقعی اوراق ۱۰ساله (TIPS)", "%", "real_yield"),
    }
    latest = {}
    for row in reversed(rows):
        date = row.get("observation_date") or ""
        if not date:
            continue
        for series, (label, unit, key) in labels.items():
            value = row.get(series, ".")
            if key not in latest and value not in ("", ".", None):
                try:
                    latest[key] = {"label": label, "value": float(value), "unit": unit, "date": date}
                except (TypeError, ValueError):
                    pass
        if len(latest) == len(labels):
            break
    return {"source": "FRED · Federal Reserve Bank of St. Louis", "sourceUrl": "https://fred.stlouisfed.org/graph/", "updatedAt": NOW.isoformat(), "indicators": latest, "note": "آخرین مشاهده منتشرشده؛ ممکن است روزانه و با تأخیر باشد، نه قیمت لحظه‌ای."}
def load_previous():
    try:
        return json.loads(OUT.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

def main():
    previous = load_previous()
    sources = [
        ("BLS", get_bls_events),
        ("BEA", get_bea_events),
        ("Federal Reserve", get_fomc_events),
    ]
    if os.environ.get("TRADING_ECONOMICS_API_KEY", "").strip():
        sources.insert(0, ("Trading Economics", get_trading_economics_events))
    items, successes, failures = [], [], []
    for name, loader in sources:
        try:
            rows = loader()
            items.extend(rows)
            successes.append(name)
            print(f"{name}: {len(rows)} events")
        except Exception as exc:
            failures.append(f"{name}: {type(exc).__name__}: {str(exc)[:180]}")
            print(f"{name} unavailable: {exc}")
    # Preserve still-relevant old events if one or more official feeds temporarily fail.
    if failures:
        for old in previous.get("items", []):
            try:
                when = dt.datetime.fromisoformat(old["date"].replace("Z", "+00:00"))
                if in_window(when) and old.get("dataType") == "official_release_schedule":
                    items.append(old)
            except (KeyError, ValueError, TypeError):
                pass
    unique = {}
    for item in items:
        key = (item["date"], item["event"].lower(), item["source"])
        unique[key] = item
    items = sorted(unique.values(), key=lambda x: x["date"])[:250]
    macro_snapshot = None
    macro_error = None
    try:
        macro_snapshot = get_fred_macro_snapshot()
        print("FRED macro indicators: " + ", ".join(macro_snapshot.get("indicators", {}).keys()))
    except Exception as exc:
        macro_error = f"{type(exc).__name__}: {str(exc)[:180]}"
        print(f"FRED macro indicators unavailable: {exc}")
    if successes:
        status = "partial" if failures else "ok"
        payload = {
            "updatedAt": NOW.isoformat(),
            "macroIndicators": macro_snapshot,
            "macroIndicatorsError": macro_error,
            "checkedAt": NOW.isoformat(),
            "source": "Official U.S. release schedules: BLS, BEA and Federal Reserve",
            "sourceUrl": "https://www.bls.gov/schedule/",
            "status": status,
            "items": items,
            "sourcesAvailable": successes,
            "sourcesFailed": failures,
            "note": "در صورت پیکربندی کلید API، Actual و Previous از داده‌های رسمی و Forecast از اجماع نظرسنجی Trading Economics دریافت می‌شود. در نبود کلید یا داده، فیلدها خالی می‌مانند و حدس زده نمی‌شوند. زمان‌ها در UTC ذخیره و در دستگاه محلی نمایش داده می‌شوند.",
            "consensusProvider": "Trading Economics" if "Trading Economics" in successes else None
        }
    else:
        payload = previous if previous else {
            "updatedAt": None, "items": [], "source": "Official U.S. release schedules",
        }
        payload.update({
            "checkedAt": NOW.isoformat(),
            "status": "unavailable",
            "sourcesFailed": failures,
            "error": "همه منابع رسمی موقتاً در دسترس نیستند؛ داده قبلی حفظ شد و نباید آن را تازه فرض کرد."
        })
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": payload["status"], "items": len(payload.get("items", [])), "available": successes, "failed": failures}, ensure_ascii=False))
    # Make the GitHub Actions run fail visibly when every official source is unavailable.
    if not successes:
        raise SystemExit(1)

if __name__ == "__main__":
    main()
