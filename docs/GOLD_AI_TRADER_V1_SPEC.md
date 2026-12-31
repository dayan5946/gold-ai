# GOLD AI TRADER V1 — Strategy specification

## Product decisions
- Instrument: XAUUSD only.
- Delivery: mobile-first Persian RTL web app.
- Mode: analysis and alerts only; no order execution.
- Initial operating model: M15 setup/entry confirmation with H1 context; M5 may be used for timing, never as the sole reason to enter.
- Countertrend reversals at validated liquidity sweeps and major swing levels are allowed. H1 trend is context, not a hard veto.

## Signal lifecycle
1. Fetch timestamped OHLC candles and quote data from a clearly identified source.
2. Reject missing, malformed, stale, or discontinuous data. Show WAIT and explain why.
3. Calculate closed-candle market structure, swing highs/lows, break of structure (BOS), change of character (CHOCH), equal highs/lows, liquidity sweeps, fair value gaps (FVG), order blocks (OB), ATR, and spread.
4. Build separate long and short setups. Never use future candles or the currently forming candle to validate a historical signal.
5. Require a trigger (e.g. sweep + reclaim, or break + retest) and a defined invalidation level before emitting BUY/SELL.
6. Publish entry zone, stop, TP1/TP2/TP3, risk/reward, setup rationale, confidence score, source, timeframe, and candle timestamp.
7. Keep the signal immutable after publication. Mark it expired if the trigger is no longer actionable; resolve stop/target conflicts conservatively.
8. Log every signal, including WAIT/no-trade reasons, for honest backtesting and performance reporting.

## Risk and transparency
- No promised win rate or guaranteed profit.
- Do not label a heuristic score as probability.
- Display spread, quote age, candle age, and feed/source identity.
- Backtest with bid/ask where available, realistic spread, slippage assumptions, and out-of-sample evaluation before any live claims.
- No live execution, broker credentials, or private keys.
- Never silently substitute a different price feed. Explicitly disclose when chart and signal feeds differ.

## V1 implementation sequence
1. Audit existing data endpoints and current dashboard.
2. Add a testable pure signal-engine module with deterministic fixtures.
3. Add unit tests for pivots, BOS/CHOCH, sweep, FVG, OB, stale data, and signal expiry.
4. Integrate engine into dashboard behind a clearly marked experimental status.
5. Validate on historical and demo data before treating alerts as actionable.

## Initial signal rules (to be tested, not assumed profitable)
- Long candidates: price sweeps a confirmed swing low and closes back above it, or bullish BOS followed by a retest; require a nearby valid bullish FVG/OB or clear structural reclaim as confluence.
- Short candidates: symmetric sweep of a confirmed swing high and close back below, or bearish BOS followed by retest.
- A pivot is only confirmed after the configured right-side bars have closed; record its confirmation time to avoid look-ahead bias.
- Entry is a trigger/retest zone, not a fabricated exact fill. Stop belongs beyond the structural invalidation with an ATR buffer.
- TP levels use opposing liquidity / confirmed swing levels where available; otherwise use measured R multiples and label them accordingly.
- Skip when spread is excessive relative to ATR, the stop is structurally unreasonable, reward-to-risk is insufficient, or the quote/candles are stale.

## User interface
- Dashboard: live quote with timestamp/source and feed-health status.
- Primary card: BUY / SELL / WAIT, setup name, confidence score (not probability), entry zone, SL, TP1-3, R:R.
- Evidence: structure, liquidity sweep, FVG, OB, H1 context, M5 timing.
- History: timestamped signal ledger and transparent outcomes.
- Settings: timeframe and conservative filters; no hidden defaults.
