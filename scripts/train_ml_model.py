#!/usr/bin/env python3
"""Train and chronologically evaluate a small XAUUSD ML signal filter.

The model is deliberately simple (standardized logistic regression) so its
parameters can be exported to JSON and evaluated in the browser without an API.
Labels use next-M5 bid/ask execution, 1R target / 1R stop, conservative same-bar
handling, and a fixed 12-M15-bar maximum holding horizon.
"""
import bisect
import json
import math
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from backtest_strategy import DATA_DIR, enrich, load_mid_bars, candle_pressure, ready

OUT_MODEL = Path("ml-model.json")
OUT_REPORT = Path("ml-report.json")
HORIZON_M5_BARS = 36
WARMUP_DAYS = 60
FOLD_DAYS = 30
THRESHOLD = 0.60
EXTRA_SLIPPAGE_PER_SIDE = 0.05
FEATURES = [
    "side", "m15_rsi", "m15_ema_gap_atr", "m15_close_ema20_atr",
    "m15_macd_hist_atr", "m15_adx", "h1_ema_gap_atr", "h1_adx",
    "h1_close_ema20_atr", "m5_ema_gap_atr", "m5_macd_hist_atr",
    "m5_close_ema20_atr", "pressure_m5", "pressure_m15", "pressure_h1",
    "atr_percent", "hour_sin", "hour_cos",
]


def safe_ratio(a, b):
    return float(a / b) if b and math.isfinite(b) else 0.0


def feature_row(side, b5, b15, b1, pressure5, pressure15, pressure1, timestamp):
    atr15 = max(float(b15["atr"]), 1e-9)
    atr1 = max(float(b1["atr"]), 1e-9)
    atr5 = max(float(b5["atr"]), 1e-9)
    hour = (timestamp // 3_600_000) % 24
    return [
        1.0 if side == "BUY" else -1.0,
        (float(b15["rsi"]) - 50.0) / 25.0,
        safe_ratio(float(b15["e20"]) - float(b15["e50"]), atr15),
        safe_ratio(float(b15["close"]) - float(b15["e20"]), atr15),
        safe_ratio(float(b15["macd"]) - float(b15["macd_signal"]), atr15),
        float(b15["adx"]) / 50.0,
        safe_ratio(float(b1["e20"]) - float(b1["e50"]), atr1),
        float(b1["adx"]) / 50.0,
        safe_ratio(float(b1["close"]) - float(b1["e20"]), atr1),
        safe_ratio(float(b5["e20"]) - float(b5["e50"]), atr5),
        safe_ratio(float(b5["macd"]) - float(b5["macd_signal"]), atr5),
        safe_ratio(float(b5["close"]) - float(b5["e20"]), atr5),
        (pressure5 - 50.0) / 50.0 * (1 if side == "BUY" else -1),
        (pressure15 - 50.0) / 50.0 * (1 if side == "BUY" else -1),
        (pressure1 - 50.0) / 50.0 * (1 if side == "BUY" else -1),
        safe_ratio(atr15, float(b15["close"])),
        math.sin(2 * math.pi * hour / 24.0),
        math.cos(2 * math.pi * hour / 24.0),
    ]


def label_trade(side, entry_bar, future_bars, risk):
    entry = (entry_bar["ask_open"] + EXTRA_SLIPPAGE_PER_SIDE) if side == "BUY" else (entry_bar["bid_open"] - EXTRA_SLIPPAGE_PER_SIDE)
    if side == "BUY":
        stop, target = entry - risk, entry + risk
    else:
        stop, target = entry + risk, entry - risk
    for bar in future_bars[:HORIZON_M5_BARS]:
        if side == "BUY":
            stop_hit = (bar["bid_low"] - EXTRA_SLIPPAGE_PER_SIDE) <= stop
            target_hit = (bar["bid_high"] - EXTRA_SLIPPAGE_PER_SIDE) >= target
        else:
            stop_hit = (bar["ask_high"] + EXTRA_SLIPPAGE_PER_SIDE) >= stop
            target_hit = (bar["ask_low"] + EXTRA_SLIPPAGE_PER_SIDE) <= target
        if stop_hit and target_hit:
            return 0
        if stop_hit:
            return 0
        if target_hit:
            return 1
    return 0


def build_dataset():
    loaded = {tf: load_mid_bars(tf)[0] for tf in ("m5", "m15", "h1")}
    bars = {tf: enrich(rows) for tf, rows in loaded.items()}
    m5, m15, h1 = bars["m5"], bars["m15"], bars["h1"]
    m5_closes = [x["close_time"] for x in m5]
    h1_closes = [x["close_time"] for x in h1]
    m5_opens = [x["time"] for x in m5]
    X, y, times, sides = [], [], [], []
    skipped = 0
    for i15, b15 in enumerate(m15):
        t = b15["close_time"]
        i5_closed = bisect.bisect_right(m5_closes, t) - 1
        i1 = bisect.bisect_right(h1_closes, t) - 1
        entry_i = bisect.bisect_left(m5_opens, t)
        if (i5_closed < 0 or i1 < 0 or entry_i >= len(m5)
                or m5[entry_i]["time"] - t > 5 * 60_000
                or not ready(b15) or not ready(m5[i5_closed]) or not ready(h1[i1])
                or entry_i + HORIZON_M5_BARS >= len(m5)):
            skipped += 1
            continue
        b5, b1 = m5[i5_closed], h1[i1]
        p5 = candle_pressure(m5, i5_closed)[0]
        p15 = candle_pressure(m15, i15)[0]
        p1 = candle_pressure(h1, i1)[0]
        risk = float(b15["atr"]) * 1.5
        if not math.isfinite(risk) or risk <= 0:
            skipped += 1
            continue
        future = m5[entry_i:entry_i + HORIZON_M5_BARS]
        for side in ("BUY", "SELL"):
            X.append(feature_row(side, b5, b15, b1, p5, p15, p1, t))
            y.append(label_trade(side, m5[entry_i], future, risk))
            times.append(m5[entry_i]["time"])
            sides.append(side)
    return np.asarray(X, dtype=float), np.asarray(y, dtype=int), np.asarray(times, dtype=np.int64), sides, skipped, bars


def fit_model(X, y):
    scaler = StandardScaler()
    scaled = scaler.fit_transform(X)
    model = LogisticRegression(C=0.15, max_iter=1000, random_state=42)
    model.fit(scaled, y)
    return scaler, model


def score_predictions(y_true, probabilities):
    chosen = probabilities >= THRESHOLD
    count = int(chosen.sum())
    precision = float(y_true[chosen].mean()) if count else None
    brier = float(np.mean((probabilities - y_true) ** 2)) if len(y_true) else None
    return {
        "samples": int(len(y_true)), "qualified": count,
        "coverage_percent": round(100 * count / len(y_true), 2) if len(y_true) else None,
        "precision_at_threshold_percent": round(100 * precision, 2) if precision is not None else None,
        "brier_score": round(brier, 5) if brier is not None else None,
        "threshold": THRESHOLD,
    }


def main():
    X, y, times, sides, skipped, bars = build_dataset()
    if len(X) < 1000 or len(set(y.tolist())) < 2:
        raise RuntimeError(f"Insufficient ML examples or label diversity: n={len(X)}, classes={set(y.tolist())}")
    start, end = int(times.min()), int(times.max())
    fold_start = start + WARMUP_DAYS * 86_400_000
    folds, all_oos_y, all_oos_p = [], [], []
    number = 1
    while fold_start < end:
        fold_end = min(fold_start + FOLD_DAYS * 86_400_000, end + 1)
        train_mask = times < (fold_start - HORIZON_M5_BARS * 5 * 60_000)
        test_mask = (times >= fold_start) & (times < fold_end)
        if train_mask.sum() >= 500 and test_mask.sum() >= 100 and len(set(y[train_mask].tolist())) == 2:
            scaler, model = fit_model(X[train_mask], y[train_mask])
            probabilities = model.predict_proba(scaler.transform(X[test_mask]))[:, 1]
            metrics = score_predictions(y[test_mask], probabilities)
            folds.append({
                "fold": number, "train_samples": int(train_mask.sum()),
                "test_start_ms": fold_start, "test_end_ms": fold_end,
                **metrics,
            })
            all_oos_y.extend(y[test_mask].tolist())
            all_oos_p.extend(probabilities.tolist())
        number += 1
        fold_start = fold_end
    aggregate = score_predictions(np.asarray(all_oos_y, dtype=int), np.asarray(all_oos_p, dtype=float))
    eligible = (
        len(folds) >= 3 and aggregate["samples"] >= 500
        and aggregate["qualified"] >= 100
        and aggregate["precision_at_threshold_percent"] is not None
        and aggregate["precision_at_threshold_percent"] >= 55.0
    )
    scaler, model = fit_model(X, y)
    artifact = {
        "version": 1, "model_type": "standardized_logistic_regression",
        "symbol": "XAUUSD", "timeframes": ["M5", "M15", "H1"],
        "features": FEATURES,
        "means": scaler.mean_.tolist(), "scales": scaler.scale_.tolist(),
        "coefficients": model.coef_[0].tolist(), "intercept": float(model.intercept_[0]),
        "threshold": THRESHOLD, "live_filter_enabled": bool(eligible),
        "status": "candidate" if eligible else "research_only",
        "trained_at_utc": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        "training_samples": int(len(X)),
    }
    report = {
        "status": "candidate" if eligible else "research_only",
        "method": "Chronological expanding-window walk-forward; each fold trains only on earlier observations.",
        "label": "1 when a 1R target is reached before a 1R stop within 36 future M5 bars; otherwise 0. Same-bar SL/TP is a loss.",
        "execution": "Next M5 open; BUY enters ask + $0.05 and checks bid - $0.05; SELL enters bid - $0.05 and checks ask + $0.05. Historical Dukascopy bid/ask plus $0.05 extra slippage per side; commission and swap excluded.",
        "features": FEATURES, "examples": int(len(X)), "positive_labels": int(y.sum()),
        "positive_rate_percent": round(100 * float(y.mean()), 2), "skipped_timestamps": skipped,
        "fold_count": len(folds), "folds": folds, "aggregate_oos": aggregate,
        "live_filter_enabled": bool(eligible),
        "gate": "At least 3 folds, 500 OOS examples, 100 qualified predictions at >=60%, and >=55% precision. Passing this research gate is not proof of future profitability or IC Markets execution equivalence.",
    }
    OUT_MODEL.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    OUT_REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": report["status"], "examples": len(X), "folds": len(folds), "aggregate_oos": aggregate}))


if __name__ == "__main__":
    main()
