#!/usr/bin/env python3
"""Conservative 180-day XAUUSD M5/M15/H1 backtest using Dukascopy bid/ask candles.

Signals are calculated on bid/ask midpoint candles, matching the GOLD AI rules.
Execution is side-aware: BUY enters ask and exits bid; SELL enters bid and exits ask.
If SL and TP are both touched in one M5 candle, SL is assumed first.
"""
import bisect
import csv
import datetime as dt
import json
import os
from pathlib import Path

UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC)
LOOKBACK_DAYS = 180
try:
    COMMISSION_USD_PER_LOT_ROUND_TURN = float(os.environ.get("XAUUSD_COMMISSION_USD_PER_LOT_ROUND_TURN", "0") or 0)
    CONTRACT_SIZE_OZ = float(os.environ.get("XAUUSD_CONTRACT_SIZE_OZ", "100") or 100)
except ValueError as exc:
    raise SystemExit(f"Invalid commission configuration: {exc}")
if COMMISSION_USD_PER_LOT_ROUND_TURN < 0 or CONTRACT_SIZE_OZ <= 0:
    raise SystemExit("Commission must be >= 0 and contract size must be > 0")
COMMISSION_PER_ROUND_TURN_USD_PER_OZ = COMMISSION_USD_PER_LOT_ROUND_TURN / CONTRACT_SIZE_OZ
DATA_DIR = Path("data")
INTERVALS = {"m1": 1, "m5": 5, "m15": 15, "h1": 60}


def load_side(interval, side):
    path = DATA_DIR / f"xauusd-{interval}-{side}.csv"
    if not path.exists():
        raise FileNotFoundError(f"Missing Dukascopy data file: {path}")
    rows = {}
    duplicates = 0
    invalid_rows = 0
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        required = {"timestamp", "open", "high", "low", "close"}
        if not required.issubset(set(reader.fieldnames or [])):
            raise ValueError(f"Unexpected CSV columns in {path}: {reader.fieldnames}")
        for row in reader:
            try:
                timestamp = int(float(row["timestamp"]))
                values = [float(row[k]) for k in ("open", "high", "low", "close")]
            except (TypeError, ValueError, KeyError):
                invalid_rows += 1
                continue
            if not all(v == v and abs(v) != float("inf") for v in values):
                invalid_rows += 1
                continue
            if timestamp in rows:
                duplicates += 1
            rows[timestamp] = dict(zip(("open", "high", "low", "close"), values))
    return rows, {"duplicate_timestamps": duplicates, "invalid_rows": invalid_rows}


def load_mid_bars(interval):
    bid, bid_audit = load_side(interval, "bid")
    ask, ask_audit = load_side(interval, "ask")
    step = INTERVALS[interval] * 60_000
    bars = []
    paired_timestamps = sorted(set(bid) & set(ask))
    for timestamp in paired_timestamps:
        b, a = bid[timestamp], ask[timestamp]
        mid = {k: (b[k] + a[k]) / 2 for k in ("open", "high", "low", "close")}
        bars.append({
            "time": timestamp, "close_time": timestamp + step, **mid,
            "bid_open": b["open"], "bid_high": b["high"], "bid_low": b["low"], "bid_close": b["close"],
            "ask_open": a["open"], "ask_high": a["high"], "ask_low": a["low"], "ask_close": a["close"],
        })
    step = INTERVALS[interval] * 60_000
    gaps = []
    for previous, current in zip(paired_timestamps, paired_timestamps[1:]):
        delta = current - previous
        if delta > step * 1.5:
            gaps.append({"after": iso(previous), "before": iso(current), "gap_minutes": round(delta / 60_000, 1)})
    audit = {
        "bid_rows": len(bid), "ask_rows": len(ask), "paired_bars": len(bars),
        "bid_only_timestamps": len(set(bid) - set(ask)),
        "ask_only_timestamps": len(set(ask) - set(bid)),
        "bid": bid_audit, "ask": ask_audit,
        "discontinuities_over_1_5_intervals": len(gaps),
        "largest_gaps": sorted(gaps, key=lambda x: x["gap_minutes"], reverse=True)[:10],
    }
    return bars, audit


def ema(values, period):
    out = [None] * len(values)
    k = 2 / (period + 1)
    seed = []
    for i, value in enumerate(values):
        if i == 0 or out[i - 1] is None:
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

    def current():
        # Keep historical backtest RSI identical to the live dashboard on edge cases.
        if avg_gain == 0 and avg_loss == 0:
            return 50.0
        if avg_loss == 0:
            return 100.0
        if avg_gain == 0:
            return 0.0
        return 100 - 100 / (1 + avg_gain / avg_loss)

    out[period] = current()
    for i in range(period + 1, len(values)):
        change = values[i] - values[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(change, 0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0)) / period
        out[i] = current()
    return out


def atr(bars, period=14):
    out = [None] * len(bars)
    true_ranges = []
    for i, bar in enumerate(bars):
        previous = bars[i - 1]["close"] if i else bar["open"]
        true_ranges.append(max(bar["high"] - bar["low"], abs(bar["high"] - previous), abs(bar["low"] - previous)))
    if len(true_ranges) <= period:
        return out
    value = sum(true_ranges[1:period + 1]) / period
    out[period] = value
    for i in range(period + 1, len(true_ranges)):
        value = (value * (period - 1) + true_ranges[i]) / period
        out[i] = value
    return out


def supertrend(bars, period=10, multiplier=3.0):
    """Causal Supertrend(10,3) direction and trailing line from closed OHLC bars."""
    atr_values = atr(bars, period)
    line, direction_values = [None] * len(bars), [None] * len(bars)
    upper = lower = None
    trend = 1
    for i, bar in enumerate(bars):
        value = atr_values[i]
        if value is None:
            continue
        midpoint = (bar["high"] + bar["low"]) / 2
        basic_upper = midpoint + multiplier * value
        basic_lower = midpoint - multiplier * value
        if upper is None or lower is None:
            upper, lower, trend = basic_upper, basic_lower, 1
        else:
            previous_upper, previous_lower = upper, lower
            previous_close = bars[i - 1]["close"]
            upper = basic_upper if basic_upper < previous_upper or previous_close > previous_upper else previous_upper
            lower = basic_lower if basic_lower > previous_lower or previous_close < previous_lower else previous_lower
            if trend == -1 and bar["close"] > upper:
                trend = 1
            elif trend == 1 and bar["close"] < lower:
                trend = -1
        direction_values[i] = trend
        line[i] = lower if trend == 1 else upper
    return line, direction_values


def macd(values):
    fast, slow = ema(values, 12), ema(values, 26)
    line = [fast[i] - slow[i] if fast[i] is not None and slow[i] is not None else None for i in range(len(values))]
    signal = [None] * len(line)
    seed, previous, k = [], None, 2 / 10
    for i, value in enumerate(line):
        if value is None:
            continue
        if previous is None:
            seed.append(value)
            if len(seed) == 9:
                previous = sum(seed) / 9
                signal[i] = previous
        else:
            previous = value * k + previous * (1 - k)
            signal[i] = previous
    return line, signal



def adx(bars, period=14):
    """Wilder ADX; returns None until a full smoothed DX window exists."""
    n = len(bars)
    out = [None] * n
    if n <= period * 2:
        return out
    tr, plus_dm, minus_dm = [0.0] * n, [0.0] * n, [0.0] * n
    for i in range(1, n):
        up = bars[i]["high"] - bars[i - 1]["high"]
        down = bars[i - 1]["low"] - bars[i]["low"]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
        tr[i] = max(bars[i]["high"] - bars[i]["low"],
                    abs(bars[i]["high"] - bars[i - 1]["close"]),
                    abs(bars[i]["low"] - bars[i - 1]["close"]))
    smooth_tr = sum(tr[1:period + 1])
    smooth_plus = sum(plus_dm[1:period + 1])
    smooth_minus = sum(minus_dm[1:period + 1])
    dx_values = []
    for i in range(period, n):
        if i > period:
            smooth_tr = smooth_tr - smooth_tr / period + tr[i]
            smooth_plus = smooth_plus - smooth_plus / period + plus_dm[i]
            smooth_minus = smooth_minus - smooth_minus / period + minus_dm[i]
        pdi = 100 * smooth_plus / smooth_tr if smooth_tr else 0.0
        mdi = 100 * smooth_minus / smooth_tr if smooth_tr else 0.0
        denom = pdi + mdi
        dx = 100 * abs(pdi - mdi) / denom if denom else 0.0
        dx_values.append(dx)
        if len(dx_values) == period:
            out[i] = sum(dx_values) / period
        elif len(dx_values) > period and out[i - 1] is not None:
            out[i] = (out[i - 1] * (period - 1) + dx) / period
    return out

def enrich(bars):
    closes = [bar["close"] for bar in bars]
    e20, e50 = ema(closes, 20), ema(closes, 50)
    rsi_values, atr_values = rsi(closes), atr(bars)
    macd_line, macd_signal = macd(closes)
    adx_values = adx(bars)
    supertrend_line, supertrend_direction = supertrend(bars, 10, 3.0)
    e9, e21 = ema(closes, 9), ema(closes, 21)
    for i, bar in enumerate(bars):
        bar.update(e20=e20[i], e50=e50[i], e9=e9[i], e21=e21[i],
                   rsi=rsi_values[i], atr=atr_values[i], macd=macd_line[i],
                   macd_signal=macd_signal[i], adx=adx_values[i],
                   supertrend=supertrend_line[i], supertrend_direction=supertrend_direction[i])
    return bars


def ready(bar):
    return all(bar.get(k) is not None for k in ("e20", "e50", "rsi", "atr", "macd", "macd_signal", "adx"))


def candle_pressure(bars, end_index, window=3):
    """Estimate directional pressure from candle body and close location; not true order-flow volume."""
    start = max(0, end_index - window + 1)
    weighted = []
    for bar in bars[start:end_index + 1]:
        span = max(bar["high"] - bar["low"], 1e-12)
        close_location = max(0.0, min(1.0, (bar["close"] - bar["low"]) / span))
        body_bias = max(-1.0, min(1.0, (bar["close"] - bar["open"]) / span))
        buyer_share = 0.65 * close_location + 0.35 * (0.5 + 0.5 * body_bias)
        weighted.append((buyer_share, span))
    if not weighted:
        return 50.0, 50.0
    buyer = sum(v * w for v, w in weighted) / sum(w for _, w in weighted)
    buyer = max(0.0, min(1.0, buyer))
    return round(buyer * 100, 1), round((1 - buyer) * 100, 1)


def direction(bar):
    return "BUY" if bar["e20"] > bar["e50"] else "SELL" if bar["e20"] < bar["e50"] else "FLAT"


def build_signals(m5, m15, h1, quality_filter=False, m1=None, require_m1=False):
    m5_closes = [b["close_time"] for b in m5]
    h1_closes = [b["close_time"] for b in h1]
    m5_opens = [b["time"] for b in m5]
    m1_closes = [b["close_time"] for b in m1] if m1 else []
    m15_opens = [b["time"] for b in m15]
    signals = []
    skipped = {"no_aligned_bars": 0, "range_filter": 0, "no_structure_break": 0, "no_next_entry_bar": 0,
               "quality_adx": 0, "quality_ema_separation": 0, "quality_m5_trend": 0,
               "quality_overextension": 0, "quality_pressure": 0, "m1_confirmation": 0}
    for i15, bar15 in enumerate(m15):
        signal_time = bar15["close_time"]
        i5 = bisect.bisect_right(m5_closes, signal_time) - 1
        i1 = bisect.bisect_right(h1_closes, signal_time) - 1
        if i5 < 0 or i1 < 0 or not ready(bar15) or not ready(m5[i5]) or not ready(h1[i1]):
            skipped["no_aligned_bars"] += 1
            continue
        b5, b1 = m5[i5], h1[i1]
        buy_m5_pressure, sell_m5_pressure = candle_pressure(m5, i5)
        buy_m15_pressure, sell_m15_pressure = candle_pressure(m15, i15)
        buy_h1_pressure, sell_h1_pressure = candle_pressure(h1, i1)
        trend = direction(b1)
        buy_score = sum((bar15["e20"] > bar15["e50"], bar15["close"] > bar15["e20"],
                         52 <= bar15["rsi"] <= 70, bar15["macd"] > bar15["macd_signal"]))
        sell_score = sum((bar15["e20"] < bar15["e50"], bar15["close"] < bar15["e20"],
                          30 <= bar15["rsi"] <= 48, bar15["macd"] < bar15["macd_signal"]))
        buy_m5 = b5["close"] > b5["e20"] and b5["macd"] > b5["macd_signal"] and buy_m5_pressure >= 55 and buy_m15_pressure >= 55 and buy_h1_pressure >= 55
        sell_m5 = b5["close"] < b5["e20"] and b5["macd"] < b5["macd_signal"] and sell_m5_pressure >= 55 and sell_m15_pressure >= 55 and sell_h1_pressure >= 55
        # Avoid sideways H1 regimes: ADX(14) must show at least modest trend strength.
        if b1["adx"] < 18:
            skipped["range_filter"] += 1
            continue
        # Require a confirmed M15 close beyond the prior five completed M15 candle extremes.
        m15_index = bisect.bisect_left(m15_opens, bar15["time"])
        lookback = m15[max(0, m15_index - 5):m15_index]
        if len(lookback) < 5:
            continue
        broke_up = bar15["close"] > max(x["high"] for x in lookback)
        broke_down = bar15["close"] < min(x["low"] for x in lookback)
        side = "BUY" if trend == "BUY" and buy_score == 4 and buy_m5 and broke_up else (
            "SELL" if trend == "SELL" and sell_score == 4 and sell_m5 and broke_down else None)
        if side and require_m1:
            i_m1 = bisect.bisect_right(m1_closes, signal_time) - 1
            if i_m1 < 1 or not ready(m1[i_m1]) or not ready(m1[i_m1 - 1]):
                skipped["m1_confirmation"] += 1
                side = None
            else:
                now, prev = m1[i_m1], m1[i_m1 - 1]
                pb, ps = candle_pressure(m1, i_m1)
                pm = prev["macd"] - prev["macd_signal"]
                nm = now["macd"] - now["macd_signal"]
                bc = (prev["rsi"] < 50 <= now["rsi"]) or (pm <= 0 < nm)
                sc = (prev["rsi"] > 50 >= now["rsi"]) or (pm >= 0 > nm)
                mb = now["close"] > now["open"] and pb >= 60 and now["close"] > now["e9"] and now["e9"] > now["e21"] and bc
                ms = now["close"] < now["open"] and ps >= 60 and now["close"] < now["e9"] and now["e9"] < now["e21"] and sc
                if not ((side == "BUY" and mb) or (side == "SELL" and ms)):
                    skipped["m1_confirmation"] += 1
                    side = None
        if side and quality_filter:
            # Research candidate: stronger H1 trend, aligned M5 trend,
            # avoid chasing an extended M15 close, and require stronger candle pressure.
            gap_atr = abs(b1["e20"] - b1["e50"]) / max(b1["atr"], 1e-12)
            if b1["adx"] < 22:
                skipped["quality_adx"] += 1
                side = None
            elif gap_atr < 0.35:
                skipped["quality_ema_separation"] += 1
                side = None
            elif direction(b5) != trend:
                skipped["quality_m5_trend"] += 1
                side = None
            elif abs(bar15["close"] - bar15["e20"]) > bar15["atr"]:
                skipped["quality_overextension"] += 1
                side = None
            else:
                pressure_ok = (buy_m5_pressure >= 58 and buy_m15_pressure >= 55 and buy_h1_pressure >= 55) if trend == "BUY" else (sell_m5_pressure >= 58 and sell_m15_pressure >= 55 and sell_h1_pressure >= 55)
                if not pressure_ok:
                    skipped["quality_pressure"] += 1
                    side = None
        if not side:
            if (trend == "BUY" and buy_score == 4 and buy_m5) or (trend == "SELL" and sell_score == 4 and sell_m5):
                skipped["no_structure_break"] += 1
            continue
        entry_index = bisect.bisect_left(m5_opens, signal_time)
        if entry_index >= len(m5) or m5[entry_index]["time"] - signal_time > 5 * 60_000:
            skipped["no_next_entry_bar"] += 1
            continue
        entry_bar = m5[entry_index]
        entry = entry_bar["ask_open"] if side == "BUY" else entry_bar["bid_open"]
        risk = bar15["atr"] * 1.5
        if not risk or risk <= 0:
            continue
        ema_gap_atr_h1 = abs(b1["e20"] - b1["e50"]) / b1["atr"] if b1["atr"] else 0.0
        adx_bucket = "18-25" if b1["adx"] < 25 else "25-35" if b1["adx"] < 35 else "35+"
        gap_bucket = "<0.5 ATR" if ema_gap_atr_h1 < 0.5 else "0.5-1 ATR" if ema_gap_atr_h1 < 1.0 else ">=1 ATR"
        utc_hour = dt.datetime.fromtimestamp(signal_time / 1000, UTC).hour
        utc_block = "00-06 UTC" if utc_hour < 7 else "07-12 UTC" if utc_hour < 13 else "13-20 UTC" if utc_hour < 21 else "21-23 UTC"
        rsi_bucket = "<40" if bar15["rsi"] < 40 else "40-50" if bar15["rsi"] < 50 else "50-60" if bar15["rsi"] < 60 else "60+"
        signals.append({
            "time": signal_time, "entry_time": entry_bar["time"], "entry_index": entry_index,
            "side": side, "entry": entry, "risk": risk,
            "sl": entry - risk if side == "BUY" else entry + risk,
            "m15_atr": bar15["atr"], "h1_adx": b1["adx"], "h1_adx_bucket": adx_bucket,
            "h1_ema_gap_atr": round(ema_gap_atr_h1, 3), "h1_gap_bucket": gap_bucket,
            "m15_rsi": bar15["rsi"], "m15_rsi_bucket": rsi_bucket, "utc_time_block": utc_block,
            "buyer_pressure_m5": buy_m5_pressure, "seller_pressure_m5": sell_m5_pressure,
            "buyer_pressure_m15": buy_m15_pressure, "seller_pressure_m15": sell_m15_pressure,
            "buyer_pressure_h1": buy_h1_pressure, "seller_pressure_h1": sell_h1_pressure,
        })
    return signals, skipped



def build_entry_signal(side, bar15, entry_bar, entry_index, signal_time, risk, h1_bar, strategy):
    if not risk or risk <= 0:
        return None
    return {
        "time": signal_time, "entry_time": entry_bar["time"], "entry_index": entry_index,
        "side": side, "entry": entry_bar["ask_open"] if side == "BUY" else entry_bar["bid_open"],
        "risk": risk, "sl": (entry_bar["ask_open"] if side == "BUY" else entry_bar["bid_open"]) - risk if side == "BUY" else (entry_bar["bid_open"] if side == "SELL" else 0) + risk,
        "strategy": strategy, "m15_atr": bar15["atr"], "h1_adx": h1_bar["adx"],
    }


def bollinger(values, index, period=20, deviations=2.0):
    if index + 1 < period:
        return None, None, None
    window = values[index - period + 1:index + 1]
    mean = sum(window) / period
    variance = sum((x - mean) ** 2 for x in window) / period
    width = deviations * variance ** 0.5
    return mean, mean + width, mean - width


def build_style_signals(m5, m15, h1):
    """Independent, causal strategy candidates. No macro strategy is fabricated without historical macro data."""
    m5_closes = [b["close_time"] for b in m5]
    h1_closes = [b["close_time"] for b in h1]
    m5_opens = [b["time"] for b in m5]
    closes15 = [b["close"] for b in m15]
    outputs = {"trend_following": [], "liquidity_sweep": [], "mean_reversion": [], "quant_regime": [], "confluence_score_60": [], "confluence_score_75": [], "breakout_pullback": [], "supertrend_10_3": []}
    skipped = {key: 0 for key in outputs}
    # Both strategy counters are initialized in the outputs dictionary above.
    for i15, bar15 in enumerate(m15):
        signal_time = bar15["close_time"]
        i5 = bisect.bisect_right(m5_closes, signal_time) - 1
        i1 = bisect.bisect_right(h1_closes, signal_time) - 1
        if i5 < 0 or i1 < 0 or not ready(bar15) or not ready(m5[i5]) or not ready(h1[i1]):
            continue
        b5, b1 = m5[i5], h1[i1]
        entry_index = bisect.bisect_left(m5_opens, signal_time)
        if entry_index >= len(m5) or m5[entry_index]["time"] - signal_time > 5 * 60_000:
            continue
        entry_bar = m5[entry_index]
        pressure_buy, pressure_sell = candle_pressure(m15, i15)
        prior = m15[max(0, i15 - 20):i15]
        if len(prior) < 20:
            continue
        prior_high = max(x["high"] for x in prior)
        prior_low = min(x["low"] for x in prior)
        prev = m15[i15 - 1] if i15 else None
        side = None
        risk = bar15["atr"] * 1.5

        # Trend following: H1 trend + ADX, M15 pullback/reclaim of EMA20 and momentum confirmation.
        if prev and b1["adx"] >= 20 and direction(b1) != "FLAT":
            if (direction(b1) == "BUY" and bar15["close"] > bar15["e20"] and prev["close"] <= prev["e20"]
                    and bar15["macd"] > bar15["macd_signal"] and 50 <= bar15["rsi"] <= 68 and pressure_buy >= 52):
                side = "BUY"
            elif (direction(b1) == "SELL" and bar15["close"] < bar15["e20"] and prev["close"] >= prev["e20"]
                    and bar15["macd"] < bar15["macd_signal"] and 32 <= bar15["rsi"] <= 50 and pressure_sell >= 52):
                side = "SELL"
            if side:
                row = build_entry_signal(side, bar15, entry_bar, entry_index, signal_time, risk, b1, "trend_following")
                if row: outputs["trend_following"].append(row)
        else:
            skipped["trend_following"] += 1

        # Liquidity sweep: take prior 20-bar high/low, close back inside, confirm candle pressure.
        side = None
        if bar15["low"] < prior_low and bar15["close"] > prior_low and pressure_buy >= 55:
            side = "BUY"
        elif bar15["high"] > prior_high and bar15["close"] < prior_high and pressure_sell >= 55:
            side = "SELL"
        if side:
            row = build_entry_signal(side, bar15, entry_bar, entry_index, signal_time, bar15["atr"] * 1.25, b1, "liquidity_sweep")
            if row: outputs["liquidity_sweep"].append(row)

        # Mean reversion: only in low-ADX regime, outer Bollinger band + RSI extreme + close back inside.
        mean, upper, lower = bollinger(closes15, i15)
        side = None
        if mean is not None and b1["adx"] < 18:
            if bar15["low"] < lower and bar15["close"] > lower and bar15["rsi"] <= 35:
                side = "BUY"
            elif bar15["high"] > upper and bar15["close"] < upper and bar15["rsi"] >= 65:
                side = "SELL"
        if side:
            row = build_entry_signal(side, bar15, entry_bar, entry_index, signal_time, bar15["atr"] * 1.25, b1, "mean_reversion")
            if row: outputs["mean_reversion"].append(row)

        # Quant/regime model: volatility-normalized trend breakout, not an ML model.
        side = None
        gap_atr = abs(b1["e20"] - b1["e50"]) / b1["atr"] if b1["atr"] else 0
        if b1["adx"] >= 25 and gap_atr >= 0.5:
            if direction(b1) == "BUY" and bar15["close"] > prior_high and bar15["macd"] > bar15["macd_signal"] and pressure_buy >= 55:
                side = "BUY"
            elif direction(b1) == "SELL" and bar15["close"] < prior_low and bar15["macd"] < bar15["macd_signal"] and pressure_sell >= 55:
                side = "SELL"
        if side:
            row = build_entry_signal(side, bar15, entry_bar, entry_index, signal_time, bar15["atr"] * 1.5, b1, "quant_regime")
            if row: outputs["quant_regime"].append(row)

        # Reproduce the dashboard's chart-only confluence score causally.
        # Historical macro/news bias is deliberately excluded (no timestamped
        # actual-vs-consensus archive exists); therefore the maximum is 90, not 100.
        pressure5_buy, pressure5_sell = candle_pressure(m5, i5)
        pressure1_buy, pressure1_sell = candle_pressure(h1, i1)
        m5_prior = m5[max(0, i5 - 20):i5]
        h1_prior = h1[max(0, i1 - 20):i1]
        m5_sweep_buy = len(m5_prior) == 20 and m5[i5]["low"] < min(x["low"] for x in m5_prior) and m5[i5]["close"] > min(x["low"] for x in m5_prior)
        m5_sweep_sell = len(m5_prior) == 20 and m5[i5]["high"] > max(x["high"] for x in m5_prior) and m5[i5]["close"] < max(x["high"] for x in m5_prior)
        h1_sweep_buy = len(h1_prior) == 20 and b1["low"] < min(x["low"] for x in h1_prior) and b1["close"] > min(x["low"] for x in h1_prior)
        h1_sweep_sell = len(h1_prior) == 20 and b1["high"] > max(x["high"] for x in h1_prior) and b1["close"] < max(x["high"] for x in h1_prior)
        trend_buy = direction(b1) == "BUY" and direction(bar15) == "BUY"
        trend_sell = direction(b1) == "SELL" and direction(bar15) == "SELL"
        buy_score = 25 if trend_buy else 0
        sell_score = 25 if trend_sell else 0
        if trend_buy:
            buy_score += 10 if b1["adx"] >= 25 else 6 if b1["adx"] >= 20 else 0
        if trend_sell:
            sell_score += 10 if b1["adx"] >= 25 else 6 if b1["adx"] >= 20 else 0
        buy_score += 15 if pressure5_buy >= 60 else 10 if pressure5_buy >= 55 else 0
        sell_score += 15 if pressure5_sell >= 60 else 10 if pressure5_sell >= 55 else 0
        buy_score += 15 if pressure_buy >= 60 else 10 if pressure_buy >= 55 else 0
        sell_score += 15 if pressure_sell >= 60 else 10 if pressure_sell >= 55 else 0
        if bar15["low"] < prior_low and bar15["close"] > prior_low: buy_score += 12
        if bar15["high"] > prior_high and bar15["close"] < prior_high: sell_score += 12
        if m5_sweep_buy: buy_score += 4
        if m5_sweep_sell: sell_score += 4
        if h1_sweep_buy: buy_score += 4
        if h1_sweep_sell: sell_score += 4
        if bar15["close"] > prior_high: buy_score += 5
        if bar15["close"] < prior_low: sell_score += 5

        for threshold, family_name in ((60, "confluence_score_60"), (75, "confluence_score_75")):
            candidate_side = None
            if buy_score > sell_score and buy_score >= threshold:
                candidate_side = "BUY"
            elif sell_score > buy_score and sell_score >= threshold:
                candidate_side = "SELL"
            if candidate_side:
                row = build_entry_signal(candidate_side, bar15, entry_bar, entry_index, signal_time,
                                         bar15["atr"] * 1.5, b1, family_name)
                if row:
                    row["confluence_score"] = buy_score if candidate_side == "BUY" else sell_score
                    row["score_threshold"] = threshold
                    outputs[family_name].append(row)
            else:
                skipped[family_name] += 1


    # Causal dashboard-equivalent breakout/retest candidate:
    # close beyond prior 20 M15 bars, retest within 1-6 completed candles,
    # rejection close, H1 EMA direction and >=55% M5 candle-pressure proxy.
    for i15, bar15 in enumerate(m15):
        signal_time = bar15["close_time"]
        i5 = bisect.bisect_right(m5_closes, signal_time) - 1
        i1 = bisect.bisect_right(h1_closes, signal_time) - 1
        if i5 < 0 or i1 < 0 or not ready(bar15) or not ready(m5[i5]) or not ready(h1[i1]):
            skipped["breakout_pullback"] += 1
            continue
        entry_index = bisect.bisect_left(m5_opens, signal_time)
        if entry_index >= len(m5) or m5[entry_index]["time"] - signal_time > 5 * 60_000 or i15 < 21:
            skipped["breakout_pullback"] += 1
            continue

        tolerance = max(bar15["atr"] * 0.20, 0.10)
        break_buffer = max(bar15["atr"] * 0.05, 0.03)
        setup = None
        for breakout_index in range(i15 - 1, max(19, i15 - 8) - 1, -1):
            prior_breakout = m15[breakout_index - 20:breakout_index]
            if len(prior_breakout) != 20:
                continue
            level_high = max(x["high"] for x in prior_breakout)
            level_low = min(x["low"] for x in prior_breakout)
            breakout_bar = m15[breakout_index]
            if breakout_bar["close"] > level_high + break_buffer:
                later = m15[breakout_index + 1:i15]
                if any(x["close"] < level_high - tolerance for x in later):
                    continue
                setup = ("BUY", level_high, breakout_index)
                break
            if breakout_bar["close"] < level_low - break_buffer:
                later = m15[breakout_index + 1:i15]
                if any(x["close"] > level_low + tolerance for x in later):
                    continue
                setup = ("SELL", level_low, breakout_index)
                break

        if setup is None:
            skipped["breakout_pullback"] += 1
            continue
        side, level, breakout_index = setup
        age = i15 - breakout_index
        if age < 1 or age > 6:
            skipped["breakout_pullback"] += 1
            continue

        if side == "BUY":
            retest = (bar15["low"] <= level + tolerance
                      and bar15["low"] >= level - tolerance * 1.5
                      and bar15["close"] > level and bar15["close"] > bar15["open"])
            trend_ok = direction(h1[i1]) == "BUY"
            pressure_buy, _ = candle_pressure(m5, i5)
            momentum_ok = pressure_buy >= 55
        else:
            retest = (bar15["high"] >= level - tolerance
                      and bar15["high"] <= level + tolerance * 1.5
                      and bar15["close"] < level and bar15["close"] < bar15["open"])
            trend_ok = direction(h1[i1]) == "SELL"
            _, pressure_sell = candle_pressure(m5, i5)
            momentum_ok = pressure_sell >= 55

        if not (retest and trend_ok and momentum_ok):
            skipped["breakout_pullback"] += 1
            continue
        row = build_entry_signal(side, bar15, m5[entry_index], entry_index,
                                 signal_time, bar15["atr"] * 1.5, h1[i1],
                                 "breakout_pullback")
        if row:
            row.update({"breakout_level": round(level, 5),
                        "breakout_age_m15_bars": age,
                        "pullback_tolerance": round(tolerance, 5)})
            outputs["breakout_pullback"].append(row)

    # Supertrend(10,3): M15 direction flip, with closed M5 and H1 direction
    # aligned and H1 ADX>=18. Entry is next M5 open; stop uses 1.5x M15 ATR.
    for i15, bar15 in enumerate(m15):
        signal_time = bar15["close_time"]
        i5 = bisect.bisect_right(m5_closes, signal_time) - 1
        i1 = bisect.bisect_right(h1_closes, signal_time) - 1
        entry_index = bisect.bisect_left(m5_opens, signal_time)
        if (i15 < 1 or i5 < 0 or i1 < 0 or entry_index >= len(m5)
                or m5[entry_index]["time"] - signal_time > 5 * 60_000
                or not ready(bar15) or not ready(m5[i5]) or not ready(h1[i1])
                or bar15.get("supertrend_direction") is None
                or m15[i15 - 1].get("supertrend_direction") is None
                or m5[i5].get("supertrend_direction") is None
                or h1[i1].get("supertrend_direction") is None):
            skipped["supertrend_10_3"] += 1
            continue
        current = bar15["supertrend_direction"]
        previous = m15[i15 - 1]["supertrend_direction"]
        if current == previous or current != m5[i5]["supertrend_direction"] or current != h1[i1]["supertrend_direction"] or h1[i1]["adx"] < 18:
            skipped["supertrend_10_3"] += 1
            continue
        side = "BUY" if current == 1 else "SELL"
        row = build_entry_signal(side, bar15, m5[entry_index], entry_index,
                                 signal_time, bar15["atr"] * 1.5, h1[i1],
                                 "supertrend_10_3")
        if row:
            row.update({"supertrend_line_m15": round(bar15["supertrend"], 5),
                        "supertrend_parameters": "10,3"})
            outputs["supertrend_10_3"].append(row)

    return outputs, skipped


def backtest_strategy_family(name, signals, m5, split_time):
    holdout_signals = [s for s in signals if s["entry_time"] >= split_time]
    report = {"strategy": name, "signalCount": len(signals), "all": {}, "holdout": {},
              "bySide": {}, "executionCostScenarios": [], "syntheticSpreadScenarios": synthetic_spread_scenarios(signals, m5, split_time), "results": []}
    for target_r in (1, 2, 3):
        full = simulate(signals, m5, target_r)
        holdout = simulate(holdout_signals, m5, target_r)
        by_side = {}
        for side in ("BUY", "SELL"):
            by_side[side] = {
                "all": summarize([x for x in full if x["side"] == side], f"{side} all"),
                "holdout": summarize([x for x in holdout if x["side"] == side], f"{side} holdout"),
            }
        costs = []
        for slip in (0.00, 0.05, 0.10, 0.20):
            costs.append({
                "extra_slippage_per_side_usd_per_oz": slip,
                "all": summarize_net_cost(full, "all", slip),
                "holdout": summarize_net_cost(holdout, "holdout", slip),
                "bySide": {
                    side: {
                        "all": summarize_net_cost([x for x in full if x["side"] == side], f"{side} all", slip),
                        "holdout": summarize_net_cost([x for x in holdout if x["side"] == side], f"{side} holdout", slip),
                    } for side in ("BUY", "SELL")
                }
            })
        report["results"].append({
            "target": f"{target_r}R", "all": summarize(full, "all"),
            "holdout": summarize(holdout, "holdout"), "bySide": by_side,
            "executionCostScenarios": costs,
        })
    return report


def simulate(signals, m5, target_r, end_time=None):
    results = []
    next_available_time = -1
    for signal in signals:
        if signal["entry_time"] < next_available_time:
            continue
        side, entry, stop = signal["side"], signal["entry"], signal["sl"]
        target = entry + signal["risk"] * target_r if side == "BUY" else entry - signal["risk"] * target_r
        outcome, exit_price, exit_time = "UNRESOLVED", None, None
        for bar in m5[signal["entry_index"]:]:
            if end_time is not None and bar["close_time"] > end_time:
                break
            if side == "BUY":
                stop_hit, target_hit = bar["bid_low"] <= stop, bar["bid_high"] >= target
                stop_fill = min(stop, bar["bid_open"])  # adverse gap-through
            else:
                stop_hit, target_hit = bar["ask_high"] >= stop, bar["ask_low"] <= target
                stop_fill = max(stop, bar["ask_open"])  # adverse gap-through
            if stop_hit and target_hit:
                outcome, exit_price = "SL_SAME_BAR", stop_fill
            elif stop_hit:
                outcome, exit_price = "SL", stop_fill
            elif target_hit:
                outcome, exit_price = "TP", target
            if outcome != "UNRESOLVED":
                exit_time = bar["close_time"]
                break
        if outcome == "UNRESOLVED":
            results.append({**signal, "target_r": target_r, "outcome": outcome, "exit_price": None, "exit_time": None, "r_multiple": None})
            next_available_time = 2**63 - 1
            continue
        r_multiple = (exit_price - entry) / signal["risk"] if side == "BUY" else (entry - exit_price) / signal["risk"]
        results.append({**signal, "target_r": target_r, "target": target, "outcome": outcome,
                        "exit_price": exit_price, "exit_time": exit_time, "r_multiple": r_multiple})
        next_available_time = exit_time
    return results


def synthetic_spread_inputs(signals, m5, full_spread):
    half = full_spread / 2.0
    execution_bars = []
    for bar in m5:
        row = dict(bar)
        for key in ("open", "high", "low", "close"):
            row["bid_" + key] = bar[key] - half
            row["ask_" + key] = bar[key] + half
        execution_bars.append(row)
    adjusted_signals = []
    for signal in signals:
        row = dict(signal)
        mid_open = m5[signal["entry_index"]]["open"]
        row["entry"] = mid_open + half if row["side"] == "BUY" else mid_open - half
        row["sl"] = row["entry"] - row["risk"] if row["side"] == "BUY" else row["entry"] + row["risk"]
        adjusted_signals.append(row)
    return adjusted_signals, execution_bars


def synthetic_spread_scenarios(signals, m5, split_time):
    scenarios = []
    for full_spread in (0.10, 0.20, 0.30):
        adjusted, execution_bars = synthetic_spread_inputs(signals, m5, full_spread)
        holdout_signals = [x for x in adjusted if x["entry_time"] >= split_time]
        targets = []
        for target_r in (1, 2, 3):
            full = simulate(adjusted, execution_bars, target_r)
            holdout = simulate(holdout_signals, execution_bars, target_r)
            slip_rows = []
            for slip in (0.00, 0.05, 0.10):
                slip_rows.append({
                    "extra_slippage_per_side_usd_per_oz": slip,
                    "all": summarize_net_cost(full, "all history", slip),
                    "holdout": summarize_net_cost(holdout, "holdout", slip),
                    "bySide": {side: {
                        "all": summarize_net_cost([x for x in full if x["side"] == side], side + " all", slip),
                        "holdout": summarize_net_cost([x for x in holdout if x["side"] == side], side + " holdout", slip)
                    } for side in ("BUY", "SELL")}
                })
            targets.append({"target": str(target_r) + "R", "slippage_scenarios": slip_rows})
        scenarios.append({"synthetic_full_spread_usd_per_oz": full_spread, "spread_is_full_bid_ask_difference": True, "targets": targets})
    return scenarios

def walk_forward_evaluation(signals, m5, warmup_days=60, fold_days=30):
    """Chronological rolling test: 60-day indicator warmup, then non-overlapping 30-day test folds."""
    if not m5:
        return {"status": "insufficient_data", "folds": []}
    day_ms = 86_400_000
    first_time, last_time = m5[0]["time"], m5[-1]["close_time"]
    fold_start = first_time + warmup_days * day_ms
    folds = []
    fold_number = 1
    while fold_start < last_time:
        fold_end = min(fold_start + fold_days * day_ms, last_time)
        fold_signals = [x for x in signals if fold_start <= x["entry_time"] < fold_end]
        spread_results = []
        for spread in (0.10, 0.20, 0.30):
            adjusted, execution_bars = synthetic_spread_inputs(signals, m5, spread)
            selected = [x for x in adjusted if fold_start <= x["entry_time"] < fold_end]
            targets = []
            for target_r in (1, 2, 3):
                trades = simulate(selected, execution_bars, target_r, end_time=fold_end)
                targets.append({
                    "target": f"{target_r}R",
                    "stats": summarize_net_cost(trades, "fold", 0.05),
                    "bySide": {
                        side: summarize_net_cost([x for x in trades if x["side"] == side], side, 0.05)
                        for side in ("BUY", "SELL")
                    }
                })
            spread_results.append({
                "synthetic_full_spread_usd_per_oz": spread,
                "extra_slippage_per_side_usd_per_oz": 0.05,
                "targets": targets
            })
        folds.append({
            "fold": fold_number, "test_start": iso(fold_start), "test_end": iso(fold_end),
            "candidate_signals": len(fold_signals), "spreads": spread_results
        })
        fold_number += 1
        fold_start = fold_end
    return {
        "status": "complete" if len(folds) >= 3 else "limited_folds",
        "method": "60-day warmup followed by sequential, non-overlapping 30-day out-of-sample folds; no parameter fitting on test folds",
        "warmup_days": warmup_days, "fold_days": fold_days, "fold_count": len(folds),
        "folds": folds
    }


def path_metrics(values):
    """Equity-path diagnostics in R, ordered by trade close; initial equity is 0R."""
    equity = peak = max_drawdown = 0.0
    losing_streak = longest_losing_streak = 0
    for value in values:
        equity += value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, peak - equity)
        if value < 0:
            losing_streak += 1
            longest_losing_streak = max(longest_losing_streak, losing_streak)
        else:
            losing_streak = 0
    return round(max_drawdown, 2), longest_losing_streak


def holding_metrics(closed):
    durations = [(x["exit_time"] - x["entry_time"]) / 3_600_000 for x in closed
                 if x.get("exit_time") is not None and x.get("entry_time") is not None]
    if not durations:
        return {"average_holding_hours": None, "median_holding_hours": None}
    ordered = sorted(durations)
    middle = len(ordered) // 2
    median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
    return {"average_holding_hours": round(sum(ordered) / len(ordered), 2),
            "median_holding_hours": round(median, 2)}


def summarize(rows, label):
    closed = sorted((x for x in rows if x["outcome"] != "UNRESOLVED"), key=lambda x: x["exit_time"])
    wins = [x for x in closed if x["outcome"] == "TP"]
    losses = [x for x in closed if x["outcome"] != "TP"]
    values = [x["r_multiple"] for x in closed]
    gross_r = sum(values)
    gross_wins = sum(x["r_multiple"] for x in wins)
    gross_losses = abs(sum(x["r_multiple"] for x in losses))
    count = len(closed)
    max_dd, longest_streak = path_metrics(values)
    return {
        "sample": label, "trades_closed": count, "wins": len(wins), "losses": len(losses),
        "unresolved": sum(x["outcome"] == "UNRESOLVED" for x in rows),
        "win_rate_percent": round(100 * len(wins) / count, 2) if count else None,
        "gross_net_R": round(gross_r, 2) if count else None,
        "average_R_per_trade": round(gross_r / count, 3) if count else None,
        "profit_factor": round(gross_wins / gross_losses, 3) if gross_losses else None,
        "max_drawdown_R": max_dd if count else None,
        "longest_losing_streak": longest_streak if count else None,
        **holding_metrics(closed),
    }




def diagnostic_breakdown(rows, field):
    """Descriptive, non-optimizing breakdown; small groups are explicitly flagged."""
    values = sorted({row.get(field, "unknown") for row in rows})
    output = []
    for value in values:
        group = [row for row in rows if row.get(field, "unknown") == value]
        stats = summarize(group, str(value))
        stats["small_sample_warning"] = len(group) < 20
        output.append(stats)
    return output


def summarize_net_cost(rows, label, slippage_per_side):
    """Estimate results after additional per-side slippage in XAUUSD dollars/oz.
    Bid/ask spread is already represented in execution prices; commission and swap are separate.
    """
    closed = sorted((x for x in rows if x["outcome"] != "UNRESOLVED"), key=lambda x: x["exit_time"])
    net_r = [x["r_multiple"] - ((2 * slippage_per_side + COMMISSION_PER_ROUND_TURN_USD_PER_OZ) / x["risk"]) for x in closed]
    positive = [value for value in net_r if value > 0]
    negative = [value for value in net_r if value <= 0]
    count = len(net_r)
    total = sum(net_r)
    return {
        "sample": label,
        "trades_closed": count,
        "wins_after_cost": len(positive),
        "losses_after_cost": len(negative),
        "win_rate_percent": round(100 * len(positive) / count, 2) if count else None,
        "net_R_after_cost": round(total, 2) if count else None,
        "average_net_R_per_trade": round(total / count, 3) if count else None,
        "profit_factor_after_cost": round(sum(positive) / abs(sum(negative)), 3) if negative and sum(negative) else None,
        "extra_slippage_per_side_usd_per_oz": slippage_per_side,
        "commission_included": COMMISSION_USD_PER_LOT_ROUND_TURN > 0,
        "commission_usd_per_lot_round_turn": COMMISSION_USD_PER_LOT_ROUND_TURN,
        "contract_size_oz": CONTRACT_SIZE_OZ,
        "commission_round_turn_usd_per_oz": COMMISSION_PER_ROUND_TURN_USD_PER_OZ,
        "max_drawdown_R": path_metrics(net_r)[0] if count else None,
        "longest_losing_streak": path_metrics(net_r)[1] if count else None,
        **holding_metrics(closed),
    }

def iso(ms):
    return dt.datetime.fromtimestamp(ms / 1000, UTC).isoformat()


def main():
    report = {
        "generatedAt": NOW.isoformat(), "symbol": "XAUUSD", "source": "Dukascopy bid/ask historical candles",
        "execution_validation": "research_only", "execution_broker": None,
        "commission_included": COMMISSION_USD_PER_LOT_ROUND_TURN > 0,
        "commission_usd_per_lot_round_turn": COMMISSION_USD_PER_LOT_ROUND_TURN,
        "contract_size_oz": CONTRACT_SIZE_OZ,
        "commission_round_turn_usd_per_oz": COMMISSION_PER_ROUND_TURN_USD_PER_OZ,
        "lookbackDays": LOOKBACK_DAYS, "status": "error", "results": [], "strategy_results": [],
        "notes": [
            "Signals use bid/ask midpoint OHLC, with the same EMA/RSI/MACD/ATR rules as the GOLD AI dashboard.",
            "BUY opens at ask and closes at bid; SELL opens at bid and closes at ask.",
            "Entry is the next M5 candle open after the confirmed M15 close; no future candle is used for the signal.",
            "If SL and TP are both touched in one M5 candle, SL is assumed first; adverse stop gaps are filled at the worse candle open.",
            "Bid/ask spread is modeled from Dukascopy; extra slippage sensitivity is reported separately. Optional round-turn commission is converted from USD/lot to USD/oz using configured contract size. Swap is excluded. Dukascopy is not the user IC Markets feed; this report remains research-only and cannot authorize live signals.",
            "Data-quality audit reports duplicate/invalid rows, bid/ask timestamp mismatches, and large timestamp discontinuities. Weekend and market-closure gaps are expected and are not automatically treated as missing trading bars.",
            "Risk diagnostics include realized R-equity maximum drawdown, longest losing streak, and average/median holding duration. They are trade-sequence diagnostics, not portfolio-level sizing or margin simulations.",
            "H1 ADX(14) must be >=18 to filter sideways markets; M15 close must break the prior five completed M15 candle highs/lows in the signal direction.",
            "The final 30% of the chronological signal period is reported separately as a holdout sample; it is not used to tune parameters.",
            "Four separate historical strategy families are tested: trend following, OHLC-based liquidity sweep proxy, mean reversion and a volatility-normalized quant/regime rule. These are candidate rule sets, not representations of actual institutional order flow or proprietary fund strategies.",
            "Macro/news trading is intentionally not backtested: the repository lacks timestamped historical actual-vs-consensus releases, and replaying current RSS would introduce look-ahead bias.",
            "The final 30% chronological period is held out and reported separately. No parameters are tuned against that holdout.",
            "OHLC candle pressure is only a price-action proxy, not true order flow, volume delta, or order-book data.",
            "quality_filtered_composite is an experimental stricter candidate (H1 ADX>=22, H1 EMA separation>=0.35 ATR, M5 trend alignment, M15 extension<=1 ATR, and stronger candle-pressure proxy); it must pass multi-fold OOS and execution-cost gates before any live use.",
            "confluence_score_60 and confluence_score_75 reproduce the dashboard's chart-only weighted score on historical closed M5/M15/H1 bars. Macro/news points are excluded because no timestamped historical surprise archive is available; maximum chart-only score is 90. Both thresholds are research candidates, not live entry rules.",
            "breakout_pullback reproduces the dashboard breakout/retest logic causally on M15: close beyond prior 20-bar high/low, retest within 1-6 bars, rejection close, H1 EMA direction and >=55% M5 candle-pressure proxy. It is a candidate rule, not proven edge; Dukascopy bid/ask execution and slippage scenarios are applied.",
            "supertrend_10_3 tests a causal M15 Supertrend(10,3) direction flip only when closed M5 and H1 Supertrend directions agree and H1 ADX>=18; entry next M5 open, stop 1.5x M15 ATR. This is a separate candidate, not an assumed improvement."
            "m1_entry_filter applies a confirmed, closed M1 candle direction/pressure/EMA alignment and momentum-cross filter to baseline M15 signals. For a fair paired comparison, both baseline and M1-filtered signals enter at the next M5 open; this tests M1 as a signal filter, not exact M1 execution. Dukascopy data and excluded commission mean research-only."
        ]
    }
    try:
        loaded = {tf: load_mid_bars(tf) for tf in ("m1", *INTERVALS)}
        datasets = {tf: enrich(value[0]) for tf, value in loaded.items()}
        report["data_quality"] = {tf: value[1] for tf, value in loaded.items()}
        for tf, bars in datasets.items():
            if len(bars) < 100:
                raise ValueError(f"Insufficient paired bid/ask {tf} bars: {len(bars)}")
        report["data"] = {
            tf: {"bars": len(bars), "first": iso(bars[0]["time"]), "last": iso(bars[-1]["close_time"])}
            for tf, bars in datasets.items()
        }
        earliest = min(bars[0]["time"] for bars in datasets.values())
        latest = max(bars[-1]["close_time"] for bars in datasets.values())
        coverage_days = round((latest - earliest) / 86_400_000, 2)
        report["coverageDays"] = coverage_days
        report["coverageTargetDays"] = LOOKBACK_DAYS
        if coverage_days < LOOKBACK_DAYS - 10:
            raise ValueError(
                f"Historical data coverage is only {coverage_days} days; "
                f"expected at least {LOOKBACK_DAYS - 10} days for a {LOOKBACK_DAYS}-day test."
            )
        baseline_signals, skipped = build_signals(datasets["m5"], datasets["m15"], datasets["h1"])
        m1_signals, m1_skipped = build_signals(datasets["m5"], datasets["m15"], datasets["h1"], m1=datasets["m1"], require_m1=True)
        quality_signals, quality_skipped = build_signals(datasets["m5"], datasets["m15"], datasets["h1"], quality_filter=True)
        style_signals, style_skipped = build_style_signals(datasets["m5"], datasets["m15"], datasets["h1"])
        report["signalCount"] = len(baseline_signals)
        report["skipped"] = skipped
        report["strategySignalCounts"] = {"baseline_composite": len(baseline_signals),
                                           "m1_entry_filter": len(m1_signals),
                                           "quality_filtered_composite": len(quality_signals),
                                           **{key: len(value) for key, value in style_signals.items()}}
        report["strategySkipped"] = {**style_skipped, "m1_entry_filter": m1_skipped, "quality_filtered_composite": quality_skipped}
        if not baseline_signals and not m1_signals and not any(style_signals.values()):
            report["status"] = "no_signals"
        else:
            split_time = datasets["m15"][int(len(datasets["m15"]) * 0.70)]["close_time"]
            report["holdoutStart"] = iso(split_time)
            report["macro_strategy"] = {
                "status": "not_backtested",
                "reason": "No timestamped historical macro surprises/consensus dataset is available in this repository. Current RSS headlines cannot be replayed historically without look-ahead bias.",
                "required_data": ["release timestamp", "actual", "consensus forecast", "previous", "revision", "source"]
            }
            families = {"baseline_composite": baseline_signals,
                        "m1_entry_filter": m1_signals,
                        "quality_filtered_composite": quality_signals, **style_signals}
            report["strategy_results"] = []
            report["walk_forward"] = {}
            for name, candidates in families.items():
                report["walk_forward"][name] = walk_forward_evaluation(candidates, datasets["m5"])
                family = backtest_strategy_family(name, candidates, datasets["m5"], split_time)
                family["sample_warning"] = "Fewer than 30 closed trades in all or holdout means weak evidence; do not optimize from this sample." if family["signalCount"] < 30 else None
                report["strategy_results"].append(family)
            # Preserve the original baseline results for the live signal safety gate.
            base = backtest_strategy_family("baseline_composite", baseline_signals, datasets["m5"], split_time)
            report["results"] = []
            for target_r in (1, 2, 3):
                full = simulate(baseline_signals, datasets["m5"], target_r)
                holdout_signals = [sig for sig in baseline_signals if sig["entry_time"] >= split_time]
                holdout = simulate(holdout_signals, datasets["m5"], target_r)
                by_side = {}
                for side in ("BUY", "SELL"):
                    by_side[side] = {
                        "all": summarize([x for x in full if x["side"] == side], f"{side} all available history"),
                        "holdout": summarize([x for x in holdout if x["side"] == side], f"{side} last 30% chronological holdout")
                    }
                slippage_scenarios = []
                for slip_per_side in (0.00, 0.05, 0.10, 0.20):
                    side_costs = {}
                    for side in ("BUY", "SELL"):
                        side_full = [x for x in full if x["side"] == side]
                        side_holdout = [x for x in holdout if x["side"] == side]
                        side_costs[side] = {
                            "all": summarize_net_cost(side_full, f"{side} all available history", slip_per_side),
                            "holdout": summarize_net_cost(side_holdout, f"{side} last 30% chronological holdout", slip_per_side)
                        }
                    slippage_scenarios.append({
                        "extra_slippage_per_side_usd_per_oz": slip_per_side,
                        "all": summarize_net_cost(full, "all available history", slip_per_side),
                        "holdout": summarize_net_cost(holdout, "last 30% chronological holdout", slip_per_side),
                        "bySide": side_costs
                    })
                regime_diagnostics = {}
                for side in ("BUY", "SELL"):
                    side_rows = [x for x in full if x["side"] == side]
                    regime_diagnostics[side] = {
                        "h1_adx": diagnostic_breakdown(side_rows, "h1_adx_bucket"),
                        "h1_ema_gap_atr": diagnostic_breakdown(side_rows, "h1_gap_bucket"),
                        "m15_rsi": diagnostic_breakdown(side_rows, "m15_rsi_bucket"),
                        "utc_time_block": diagnostic_breakdown(side_rows, "utc_time_block")
                    }
                report["results"].append({
                    "target": f"{target_r}R", "diagnostics": regime_diagnostics,
                    "all": summarize(full, "all available history"),
                    "holdout": summarize(holdout, "last 30% chronological holdout"),
                    "bySide": by_side, "executionCostScenarios": slippage_scenarios,
                    "syntheticSpreadScenarios": synthetic_spread_scenarios(baseline_signals, datasets["m5"], split_time)
                })
            report["status"] = "complete" if len(baseline_signals) >= 100 else "small_sample"
            if len(baseline_signals) < 100:
                report["sampleWarning"] = "Fewer than 100 baseline signals: preliminary results only."
            report["recentSignals"] = [
                {"time": iso(sig["time"]), "entryTime": iso(sig["entry_time"]), "side": sig["side"],
                 "entry": round(sig["entry"], 3), "sl": round(sig["sl"], 3), "risk": round(sig["risk"], 3)}
                for sig in baseline_signals[-100:]
            ]
    except Exception as exc:
        report["status"] = "error"
        report["error"] = str(exc)[:500]
    Path("backtest-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report.get(k) for k in ("status", "data", "signalCount", "results", "sampleWarning", "error")}, ensure_ascii=False))
    if report["status"] == "error":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
