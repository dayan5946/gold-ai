# GOLD AI TRADER V1 — early-balanced signal profile

## User-selected operating profile
- Instrument: XAUUSD only.
- Target cadence: around 3–5 useful signals per day, never a quota.
- Entry style: early entries with minimum structural confirmation.
- Execution: signal-only; user manually decides whether to trade.
- Timeframes: H1 context, M15 setup, M5 timing. M5 is supportive, not mandatory and never the sole reason to enter.
- Countertrend reversals remain eligible at validated liquidity sweeps and important swing levels; H1 opposition reduces score but does not veto the setup.

## Signal gates
1. Require timestamped, chronological, closed candles from one consistent feed.
2. Reject stale candles, invalid OHLC, missing spread, excessive spread, and insufficient history.
3. Require a liquidity sweep and reclaim OR a break/retest sequence.
4. Require at least one nearby confluence: FVG, validated order-block proximity, or displacement.
5. Score confluence from 0–100 as a heuristic strength score, not a win probability.
6. Initial threshold is 62/100 for the early-entry profile; this is a hypothesis to evaluate, not a proven profitable setting.
7. Reject stops that are structurally unreasonable or reward/risk below 1.5.
8. Stop issuing new signals after five signals in the trading day if the caller supplies the daily count. Three is a target, not a minimum.
9. Publish entry zone, structural invalidation/SL, TP1 basis, TP2/TP3, reward/risk, evidence, candle time, and expiry.
10. Log all emitted signals and WAIT reasons for later testing.

## Safety and validation
- Never use a currently forming candle or future data to confirm a historical setup.
- A signal is not a probability or guarantee. Evaluate with out-of-sample data and realistic spread/slippage.
- Feed identity, quote age, candle age, and broker/chart feed differences must be visible in the app.
- No automatic orders, broker credentials, or private keys.
- Engine remains experimental until historical tests and demo-forward testing support its use.
