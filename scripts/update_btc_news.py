#!/usr/bin/env python3
"""Collect source-linked Bitcoin and crypto market news; headline tags are preliminary."""
import datetime as dt, email.utils, html, json, re, urllib.request, xml.etree.ElementTree as ET
from pathlib import Path
FEEDS=[
 ("CoinDesk","https://www.coindesk.com/arc/outboundfeeds/rss/"),
 ("Cointelegraph","https://cointelegraph.com/rss"),
 ("Bitcoin Magazine","https://bitcoinmagazine.com/.rss/full/"),
 ("Google News · Bitcoin macro","https://news.google.com/rss/search?q=Bitcoin+OR+crypto+AND+(ETF+OR+Federal+Reserve+OR+regulation+OR+institutional)&hl=en-US&gl=US&ceid=US:en"),
 ("Federal Reserve","https://www.federalreserve.gov/feeds/press_all.xml"),
]
NOW=dt.datetime.now(dt.timezone.utc); items=[]; seen=set()
def clean(s): return re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",s or ""))).strip()
def date(s):
 try:
  x=email.utils.parsedate_to_datetime(s)
  if x.tzinfo is None:x=x.replace(tzinfo=dt.timezone.utc)
  return x.astimezone(dt.timezone.utc)
 except Exception:
  try:return dt.datetime.fromisoformat(s.replace("Z","+00:00")).astimezone(dt.timezone.utc)
  except Exception:return None
for source,url in FEEDS:
 try:
  req=urllib.request.Request(url,headers={"User-Agent":"GOLD-AI-BTC-News/1.0"})
  with urllib.request.urlopen(req,timeout=20) as r: root=ET.fromstring(r.read())
  entries=root.findall(".//item") or root.findall(".//{http://www.w3.org/2005/Atom}entry")
  for e in entries:
   def get(*tags):
    for tag in tags:
     n=e.find(tag)
     if n is not None and n.text:return n.text
    return ""
   title=clean(get("title","{http://www.w3.org/2005/Atom}title"))
   link=get("link")
   if not link:
    n=e.find("{http://www.w3.org/2005/Atom}link")
    if n is not None:link=n.attrib.get("href","")
   published=date(get("pubDate","published","updated","{http://www.w3.org/2005/Atom}updated"))
   desc=clean(get("description","{http://www.w3.org/2005/Atom}summary"))
   if not title or not link or not published or (NOW-published).total_seconds()>7*86400:continue
   key=link.split("?")[0]
   if key in seen:continue
   seen.add(key)
   text=(title+" "+desc).lower()
   category="بازار رمزارز"
   if any(k in text for k in ("federal reserve","fed ","interest rate","fomc","powell","inflation","cpi","pce","treasury","dollar")):category="سیاست پولی و اقتصاد کلان"
   elif any(k in text for k in ("spot etf","etf flows","institutional","custody","reserve")):category="ETF و سرمایه نهادی"
   elif any(k in text for k in ("sec","regulation","regulator","lawsuit","congress","legislation")):category="قانون‌گذاری"
   elif any(k in text for k in ("hack","exploit","breach","outage","bankruptcy")):category="ریسک و امنیت"
   items.append({"title":title,"description":desc[:500],"link":link,"source":source,"publishedAt":published.isoformat(),"category":category})
 except Exception as ex: print("feed failed",source,str(ex))
items.sort(key=lambda x:x["publishedAt"],reverse=True)
out={"updatedAt":NOW.isoformat(),"status":"ok" if items else "unavailable","source":"RSS public feeds","items":items[:80]}
Path("btc-news.json").write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
print("wrote",len(out["items"]),"BTC headlines")
