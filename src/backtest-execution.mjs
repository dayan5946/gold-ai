/**
 * Backtest execution timing helpers.
 * Candle `time` values are candle-close timestamps. A signal emitted at a
 * close may only enter at the open of the next candle, never the candle that
 * has just closed.
 */
export function nextBarIndexAfterSignal(bars, signalCloseTime) {
  if (!Array.isArray(bars) || !Number.isFinite(signalCloseTime)) return -1;
  let lo = 0, hi = bars.length;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (bars[mid]?.time > signalCloseTime) hi = mid;
    else lo = mid + 1;
  }
  return lo < bars.length ? lo : -1;
}
