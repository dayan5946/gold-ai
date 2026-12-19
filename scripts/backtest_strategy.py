#!/usr/bin/env python3
"""Conservative multi-timeframe XAUUSD backtest for GOLD AI.

Uses the same EMA/RSI/MACD/ATR signal rules as index.html.
Entries are at the next M5 bar open after a confirmed M15 close.
If SL and TP are both touched in one candle, SL is assumed first.
Results are gross mid-price results; spread, commission and slippage are excluded.
"""
import bisect
import datetime as dt
import json
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://biquote.io/api/XAUUSD/ohlc"
UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC)
LOOKBACK_DAYS = 30
START = NOW - dt.timedelta(days=LOOKBACK_DAYS)
END = NOW
INTERVALS = {"5m": 5, "15m": 15, "1h": 60}


def fetch_bars(interval):
    params = urllib.parse.urlencode({
        "interval": interval,
        "from": START.isoformat().replace("+00:00", "Z"),
        "to": END.isoformat().replace("+00:00", "Z"),
        "limit": 1000,
    })
    url = f"{BASE}?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": "GOLD-AI-Backtest/1.0", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=35) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict) or not isinstance(payload.get("bars"), list):
        raise ValueError(f"Unexpected {interval} OHLC response")
    step = INTERVALS[interval] * 60_000
    rows = {}
    for row in payload["bars"]:
        if not isinstance(row, dict) or row.get("isOpen"):
            continue
        stamp = dt.datetime.fromisoformat(str(row.get("openTime", "")).replace("Z", "+00:00"))
        stamp_ms = int(stamp.timestamp() * 1000)
        values = [float(row[k]) for k in ("open", "high", "low", "close")]
        if not all(map(lambda x: x == x and abs(x) != float("inf"), values)):
            continue
        rows[stamp_ms] = {
            "time": stamp_ms, "close_time": stamp_ms + step,
            "open": values[0], "high": values[1], "low": values[2], "close": values[3],
            "backfilled": bool(row.get("backfilled", False)),
        }
    return sorted(rows.values(), key=lambda x: x["time"])


def ema(values, period):
    out = [None] * len(values)
    k = 2 / (period + 1)
    seed = []
    for i, value in enumerate(values):
        if out[i - 1] is None if i > 0 else True:
            seed.append(value)
            if len(seed) == period:
                out[i] = sum(seed) / period
                seed = []
        else:
            out[i] = value * k + out[i - 1] * (1 - k)
    return out


def rsi(values, period=14):
    out = [None] * len(values)
    if len(values) <= period:
        return out
    gain = loss = 0.0
    for i in range(1, period + 1):
        change = values[i] - values[i - 1]
        gain += max(change, 0)
        loss += max(-change, 0)
    avg_gain, avg_loss = gain / period, loss / period

    def value():
        return 100.0 if avg_loss == 0 else 100 - 100 / (1 + avg_gain / avg_loss)

    out[period] = value()
    for i in range(period + 1, len(values)):
        change = values[i] - values[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(change, 0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0)) / period
        out[i] = value()
    return out


def atr(bars, period=14):
    out = [None] * len(bars)
    tr = []
    for i, bar in enumerate(bars):
        previous = bars[i - 1]["close"] if i else bar["open"]
        tr.append(max(bar["high"] - bar["low"], abs(bar["high"] - previous), abs(bar["low"] - previous)))
    if len(tr) <= period:
        return out
    current = sum(tr[1:period + 1]) / period
    out[period] = current
    for i in range(period + 1, len(tr)):
        current = (current * (period - 1) + tr[i]) / period
        out[i] = current
    return out


def macd(values):
    fast, slow = ema(values, 12), ema(values, 26)
    line = [fast[i] - slow[i] if fast[i] is not None and slow[i] is not None else None for i in range(len(values))]
    signal = [None] * len(line)
    seed, previous, k = [], None, 2 / 10
    for i, item in enumerate(line):
        if item is None:
            continue
        if previous is None:
            seed.append(item)
            if len(seed) == 9:
                previous = sum(seed) / 9
                signal[i] = previous
        else:
            previous = item * k + previous * (1 - k)
            signal[i] = previous
    return line, signal


def enrich(bars):
    closes = [b["close"] for b in bars]
    e20, e50 = ema(closes, 20), ema(closes, 50)
    rsi_values, atr_values = rsi(closes), atr(bars)
    macd_line, macd_signal = macd(closes)
    for i, bar in enumerate(bars):
        bar.update(e20=e20[i], e50=e50[i], rsi=rsi_values[i], atr=atr_values[i],
                   macd=macd_line[i], macd_signal=macd_signal[i])
    return bars


def ready(bar):
    return all(bar.get(k) is not None for k in ("e20", "e50", "rsi", "atr", "macd", "macd_signal"))


def direction(bar):
    return "BUY" if bar["e20"] > bar["e50"] else "SELL" if bar["e20"] < bar["e50"] else "FLAT"


def build_signals(m5, m15, h1):
    m5_close_times = [b["close_time"] for b in m5]
    m15_close_times = [b["close_time"] for b in m15]
    h1_close_times = [b["close_time"] for b in h1]
    signals = []
    skipped = {"no_aligned_bars": 0, "no_next_entry_bar": 0}
    for i15, bar15 in enumerate(m15):
        t = bar15["close_time"]
        i5 = bisect.bisect_right(m5_close_times, t) - 1
        i1 = bisect.bisect_right(h1_close_times, t) - 1
        if i5 < 0 or i1 < 0 or not ready(bar15) or not ready(m5[i5]) or not ready(h1[i1]):
            skipped["no_aligned_bars"] += 1
            continue
        b5, b1 = m5[i5], h1[i1]
        d1 = direction(b1)
        buy_score = sum((bar15["e20"] > bar15["e50"], bar15["close"] > bar15["e20"],
                         52 <= bar15["rsi"] <= 70, bar15["macd"] > bar15["macd_signal"]))
        sell_score = sum((bar15["e20"] < bar15["e50"], bar15["close"] < bar15["e20"],
                          30 <= bar15["rsi"] <= 48, bar15["macd"] < bar15["macd_signal"]))
        m5_buy = b5["close"] > b5["e20"] and b5["macd"] > b5["macd_signal"]
        m5_sell = b5["close"] < b5["e20"] and b5["macd"] < b5["macd_signal"]
        side = "BUY" if d1 == "BUY" and buy_score == 4 and m5_buy else "SELL" if d1 == "SELL" and sell_score == 4 and m5_sell else None
        if not side:
            continue
        # The signal is known only at t; enter at the first M5 open at/after t.
        entry_index = bisect.bisect_left([b["time"] for b in m5], t)
        if entry_index >= len(m5) or m5[entry_index]["time"] - t > 5 * 60_000:
            skipped["no_next_entry_bar"] += 1
            continue
        entry_bar = m5[entry_index]
        risk = bar15["atr"] * 1.5
        if not risk or risk <= 0:
            continue
        entry = entry_bar["open"]
        signals.append({
            "time": t, "entry_time": entry_bar["time"], "entry_index": entry_index,
            "side": side, "entry": entry, "risk": risk,
            "sl": entry - risk if side == "BUY" else entry + risk,
            "atr_m15": bar15["atr"], "m5_time": b5["time"], "m15_time": bar15["time"], "h1_time": b1["time"],
        })
    return signals, skipped


def simulate(signals, m5, target_r):
    results = []
    next_available_time = -1
    for sig in signals:
        if sig["entry_time"] < next_available_time:
            continue
        side = sig["side"]
        target = sig["entry"] + sig["risk"] * target_r if side == "BUY" else sig["entry"] - sig["risk"] * target_r
        outcome = "OPEN"
        exit_price = None
        exit_time = None
        for bar in m5[sig["entry_index"]:]:
            if side == "BUY":
                stop_hit, target_hit = bar["low"] <= sig["sl"], bar["high"] >= target
            else:
                stop_hit, target_hit = bar["high"] >= sig["sl"], bar["low"] <= target
            if stop_hit and target_hit:
                outcome, exit_price = "SL_SAME_BAR", sig["sl"]
            elif stop_hit:
                outcome, exit_price = "SL", sig["sl"]
            elif target_hit:
                outcome, exit_price = "TP", target
            if outcome != "OPEN":
                exit_time = bar["close_time"]
                break
        if outcome == "OPEN":
            results.append({**sig, "target_r": target_r, "outcome": "UNRESOLVED", "exit_price": None, "exit_time": None, "r_multiple": None})
            next_available_time = 2**63 - 1
            continue
        r_multiple = target_r if outcome == "TP" else -1.0
        results.append({**sig, "target_r": target_r, "target": target, "outcome": outcome, "exit_price": exit_price,
                        "exit_time": exit_time, "r_multiple": r_multiple})
        next_available_time = exit_time
    return results


def summarize(rows, target_r):
    closed = [x for x in rows if x["outcome"] != "UNRESOLVED"]
    wins = [x for x in closed if x["outcome"] == "TP"]
    losses = [x for x in closed if x["outcome"] != "TP"]
    gross_r = sum(x["r_multiple"] for x in closed)
    count = len(closed)
    return {
        "target": f"{target_r}R",
        "trades_closed": count,
        "wins": len(wins),
        "losses": len(losses),
        "unresolved": sum(x["outcome"] == "UNRESOLVED" for x in rows),
        "win_rate_percent": round(100 * len(wins) / count, 2) if count else None,
        "gross_net_R": round(gross_r, 2) if count else None,
        "average_R_per_trade": round(gross_r / count, 3) if count else None,
        "profit_factor": round(sum(x["r_multiple"] for x in wins) / abs(sum(x["r_multiple"] for x in losses)), 3) if losses and wins else None,
    }


def main():
    report = {
        "generatedAt": NOW.isoformat(),
        "symbol": "XAUUSD",
        "source": "biquote OHLC mid-price",
        "lookbackRequestedDays": LOOKBACK_DAYS,
        "status": "unavailable",
        "notes": [
            "This is a historical simulation, not a promise of future performance.",
            "Entry is next M5 bar open after a confirmed M15 close.",
            "If SL and TP are touched in the same M5 candle, SL is counted first.",
            "Historical bid/ask spread, commission, swap and slippage are not included; results are gross mid-price.",
            "biquote is a CFD/MT5 feed and may differ from the user's IC Markets feed.",
            "The API documents rolling OHLC windows; the actual returned date coverage is reported below."
        ],
        "results": []
    }
    try:
        datasets = {tf: fetch_bars(tf) for tf in INTERVALS}
        report["data"] = {
            tf: {
                "bars": len(rows),
                "first": dt.datetime.fromtimestamp(rows[0]["time"] / 1000, UTC).isoformat() if rows else None,
                "last": dt.datetime.fromtimestamp(rows[-1]["close_time"] / 1000, UTC).isoformat() if rows else None,
                "backfilledBars": sum(1 for b in rows if b["backfilled"])
            } for tf, rows in datasets.items()
        }
        if any(len(datasets[tf]) < minimum for tf, minimum in (("5m", 100), ("15m", 60), ("1h", 60))):
            report["status"] = "insufficient_data"
            report["error"] = "Returned history is too short for a minimally useful multi-timeframe test."
        else:
            enriched = {tf: enrich(rows) for tf, rows in datasets.items()}
            signals, skipped = build_signals(enriched["5m"], enriched["15m"], enriched["1h"])
            report["signalCount"] = len(signals)
            report["skipped"] = skipped
            report["results"] = []
            for target_r in (1, 2, 3):
                trades = simulate(signals, enriched["5m"], target_r)
                report["results"].append(summarize(trades, target_r))
            report["status"] = "complete" if len(signals) >= 30 else "small_sample"
            report["sampleWarning"] = None if len(signals) >= 30 else "Fewer than 30 signals: metrics are descriptive only and not statistically reliable."
            report["signals"] = [
                {
                    "time": dt.datetime.fromtimestamp(s["time"] / 1000, UTC).isoformat(),
                    "entryTime": dt.datetime.fromtimestamp(s["entry_time"] / 1000, UTC).isoformat(),
                    "side": s["side"], "entry": round(s["entry"], 3), "sl": round(s["sl"], 3),
                    "risk": round(s["risk"], 3)
                } for s in signals[-100:]
            ]
    except Exception as exc:
        report["status"] = "error"
        report["error"] = str(exc)[:500]
    Path("backtest-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report.get(k) for k in ("status", "data", "signalCount", "results", "sampleWarning", "error")}, ensure_ascii=False))
    if report["status"] in ("error", "unavailable"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
