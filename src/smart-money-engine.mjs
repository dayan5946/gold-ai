/**
 * GOLD AI TRADER V1 — experimental Smart Money signal engine.
 * Accepts chronological, CLOSED OHLC candles from one consistent feed.
 * No network, storage, broker connection, or order execution.
 */
const DEFAULTS = Object.freeze({
  pivotLeft: 3, pivotRight: 3, atrPeriod: 14,
  minConfidence: 62, minRewardRisk: 1.5,
  stopAtrBuffer: 0.15, maxStopAtr: 3,
  maxSpreadAtr: 0.12, maxAgeMs: 20 * 60_000,
  maxSignalsPerDay: 5, entryZoneAtr: 0.10
});

function validBar(b) {
  return b && Number.isFinite(b.time) && Number.isFinite(b.open) &&
    Number.isFinite(b.high) && Number.isFinite(b.low) &&
    Number.isFinite(b.close) &&
    b.high >= Math.max(b.open, b.close, b.low) &&
    b.low <= Math.min(b.open, b.close, b.high);
}
function normalizeBars(bars) {
  if (!Array.isArray(bars)) throw new TypeError("bars must be an array");
  const copy = bars.map(b => ({ ...b }));
  for (let i = 0; i < copy.length; i++) {
    if (!validBar(copy[i])) throw new TypeError("invalid OHLC bar at index " + i);
    if (i && copy[i].time <= copy[i - 1].time)
      throw new TypeError("bar timestamps must be strictly increasing");
  }
  return copy;
}
export function atr(bars, period = 14) {
  if (bars.length <= period) return null;
  const tr = [];
  for (let i = 1; i < bars.length; i++) {
    const b = bars[i], p = bars[i - 1];
    tr.push(Math.max(b.high - b.low, Math.abs(b.high - p.close), Math.abs(b.low - p.close)));
  }
  let value = tr.slice(0, period).reduce((a, x) => a + x, 0) / period;
  for (let i = period; i < tr.length; i++) value = (value * (period - 1) + tr[i]) / period;
  return value;
}
export function confirmedPivots(bars, left = 3, right = 3) {
  const highs = [], lows = [];
  for (let i = left; i < bars.length - right; i++) {
    let high = true, low = true;
    for (let j = i - left; j <= i + right; j++) {
      if (j === i) continue;
      if (bars[j].high >= bars[i].high) high = false;
      if (bars[j].low <= bars[i].low) low = false;
    }
    if (high) highs.push({ index: i, confirmedAt: i + right, price: bars[i].high, time: bars[i].time });
    if (low) lows.push({ index: i, confirmedAt: i + right, price: bars[i].low, time: bars[i].time });
  }
  return { highs, lows };
}
export function findFvgs(bars, lookback = 80) {
  const out = [];
  for (let i = Math.max(2, bars.length - lookback); i < bars.length; i++) {
    const a = bars[i - 2], c = bars[i];
    if (c.low > a.high) out.push({ side: "BULL", low: a.high, high: c.low, index: i, time: c.time });
    if (c.high < a.low) out.push({ side: "BEAR", low: c.high, high: a.low, index: i, time: c.time });
  }
  return out;
}
function lastOpposingCandle(bars, before, side, max = 6) {
  for (let i = before - 1; i >= Math.max(0, before - max); i--) {
    const b = bars[i];
    if (side === "BUY" && b.close < b.open) return { side: "BULL", low: b.low, high: b.high, index: i, time: b.time };
    if (side === "SELL" && b.close > b.open) return { side: "BEAR", low: b.low, high: b.high, index: i, time: b.time };
  }
  return null;
}
function latestBefore(items, index) {
  for (let i = items.length - 1; i >= 0; i--) if (items[i].confirmedAt < index) return items[i];
  return null;
}
function structureContext(bars, pivots) {
  const index = bars.length - 1;
  const high = latestBefore(pivots.highs, index), low = latestBefore(pivots.lows, index);
  const close = bars[index].close;
  return { lastHigh: high, lastLow: low, bullishBreak: !!high && close > high.price, bearishBreak: !!low && close < low.price };
}
function detectSweep(bars, pivot, side) {
  if (!pivot) return false;
  const b = bars[bars.length - 1];
  return side === "BUY" ? b.low < pivot.price && b.close > pivot.price : b.high > pivot.price && b.close < pivot.price;
}
function detectRecentRetest(bars, pivot, side, volatility) {
  if (!pivot || !Number.isFinite(volatility)) return false;
  const recent = bars.slice(Math.max(0, bars.length - 5), bars.length - 1);
  const tolerance = volatility * 0.25;
  let breakIndex = -1;
  for (let i = 0; i < recent.length; i++) {
    const broke = side === "BUY" ? recent[i].close > pivot.price : recent[i].close < pivot.price;
    if (broke) breakIndex = i;
  }
  if (breakIndex < 0) return false;
  const retested = recent.slice(breakIndex + 1).some(b =>
    side === "BUY" ? b.low <= pivot.price + tolerance && b.close >= pivot.price
      : b.high >= pivot.price - tolerance && b.close <= pivot.price
  );
  const current = bars[bars.length - 1];
  return retested && (side === "BUY" ? current.close > pivot.price : current.close < pivot.price);
}
function nearestLiquidity(pivots, side, entry, risk) {
  const levels = side === "BUY"
    ? pivots.highs.map(x => x.price).filter(x => x > entry)
    : pivots.lows.map(x => x.price).filter(x => x < entry);
  if (!levels.length) return { price: side === "BUY" ? entry + risk * 2 : entry - risk * 2, type: "R_MULTIPLE" };
  return { price: side === "BUY" ? Math.min(...levels) : Math.max(...levels), type: "SWING_LIQUIDITY" };
}
function scoreSetup(x) {
  return Math.max(0, Math.min(100,
    (x.sweep ? 30 : 0) + (x.retest ? 25 : 0) + (x.fvg ? 15 : 0) +
    (x.orderBlock ? 10 : 0) + (x.displacement ? 10 : 0) +
    (x.h1Aligned ? 5 : 0) + (x.m5Aligned ? 5 : 0) -
    (x.h1Opposed ? 8 : 0) - (x.m5Opposed ? 4 : 0)
  ));
}
export function analyzeSmartMoney(input, options = {}) {
  const cfg = { ...DEFAULTS, ...options };
  const m15 = normalizeBars(input?.m15 || []);
  const h1 = normalizeBars(input?.h1 || []);
  const m5 = input?.m5 ? normalizeBars(input.m5) : [];
  const now = Number.isFinite(input?.now) ? input.now : Date.now();
  const wait = (reason, extra = {}) => ({ status: "WAIT", reason, ...extra });
  if (m15.length < 40) return wait("برای تحلیل M15 کندل بسته‌شده کافی نیست.");
  if (h1.length < 20) return wait("برای زمینه ساختار H1 داده کافی نیست.");
  if (Number.isFinite(input?.signalsToday) && input.signalsToday >= cfg.maxSignalsPerDay)
    return wait("سقف روزانه سیگنال صادرشده پر شده است؛ برای رسیدن به سهمیه سیگنال جدید نمی‌سازیم.");
  const last = m15[m15.length - 1], age = now - last.time;
  if (!Number.isFinite(age) || age < -60_000 || age > cfg.maxAgeMs)
    return wait("آخرین کندل M15 قدیمی یا زمان آن نامعتبر است.", { ageMs: age });
  const spread = Number(input?.spread), volatility = atr(m15, cfg.atrPeriod);
  if (!Number.isFinite(volatility) || volatility <= 0) return wait("ATR معتبر محاسبه نشد.");
  if (!Number.isFinite(spread) || spread < 0) return wait("اسپرد معتبر از فید قیمت دریافت نشد.");
  if (spread / volatility > cfg.maxSpreadAtr) return wait("اسپرد نسبت به ATR بیش از حد مجاز است.");
  const pivots = confirmedPivots(m15, cfg.pivotLeft, cfg.pivotRight);
  const h1Pivots = confirmedPivots(h1, cfg.pivotLeft, cfg.pivotRight);
  const m5Pivots = m5.length >= 12 ? confirmedPivots(m5, 2, 2) : { highs: [], lows: [] };
  const structure = structureContext(m15, pivots);
  const h1Structure = structureContext(h1, h1Pivots);
  const m5Structure = m5.length ? structureContext(m5, m5Pivots) : null;
  const fvgs = findFvgs(m15), index = m15.length - 1;
  const bullFvg = [...fvgs].reverse().find(x => x.side === "BULL" && index - x.index <= 12);
  const bearFvg = [...fvgs].reverse().find(x => x.side === "BEAR" && index - x.index <= 12);
  const candidates = [];
  for (const side of ["BUY", "SELL"]) {
    const pivot = side === "BUY" ? structure.lastLow : structure.lastHigh;
    const sweep = detectSweep(m15, pivot, side);
    const retest = detectRecentRetest(m15, pivot, side, volatility);
    const fvgCandidate = side === "BUY" ? bullFvg : bearFvg;
    const fvg = !!fvgCandidate && (side === "BUY"
      ? last.close >= fvgCandidate.low && last.close <= fvgCandidate.high + volatility * 0.5
      : last.close <= fvgCandidate.high && last.close >= fvgCandidate.low - volatility * 0.5);
    const obCandidate = lastOpposingCandle(m15, index, side);
    const orderBlock = !!obCandidate && index - obCandidate.index <= 8 &&
      last.close >= obCandidate.low - volatility * 0.2 && last.close <= obCandidate.high + volatility * 0.2;
    const activeOb = orderBlock ? obCandidate : null;
    const displacement = side === "BUY"
      ? last.close > last.open && last.close - last.open >= volatility * 0.6
      : last.close < last.open && last.open - last.close >= volatility * 0.6;
    const h1Aligned = side === "BUY" ? h1Structure.bullishBreak : h1Structure.bearishBreak;
    const h1Opposed = side === "BUY" ? h1Structure.bearishBreak : h1Structure.bullishBreak;
    const m5Aligned = m5Structure ? (side === "BUY" ? m5Structure.bullishBreak : m5Structure.bearishBreak) : false;
    const m5Opposed = m5Structure ? (side === "BUY" ? m5Structure.bearishBreak : m5Structure.bullishBreak) : false;
    const score = scoreSetup({ sweep, retest, fvg, orderBlock, displacement, h1Aligned, h1Opposed, m5Aligned, m5Opposed });
    if (!(sweep || retest) || !(fvg || orderBlock || displacement)) continue;
    const entry = last.close;
    const invalidation = side === "BUY"
      ? Math.min(pivot?.price ?? last.low, activeOb?.low ?? last.low) - volatility * cfg.stopAtrBuffer
      : Math.max(pivot?.price ?? last.high, activeOb?.high ?? last.high) + volatility * cfg.stopAtrBuffer;
    const risk = Math.abs(entry - invalidation);
    if (!Number.isFinite(risk) || risk <= 0 || risk > volatility * cfg.maxStopAtr) continue;
    const target = nearestLiquidity(pivots, side, entry, risk);
    const rewardRisk = Math.abs(target.price - entry) / risk;
    if (rewardRisk < cfg.minRewardRisk) continue;
    const direction = side === "BUY" ? 1 : -1;
    const halfZone = volatility * cfg.entryZoneAtr;
    candidates.push({
      side, score, entry, entryZone: { low: entry - halfZone, high: entry + halfZone },
      stopLoss: invalidation, tp1: target.price, tp1Basis: target.type,
      tp2: entry + direction * risk * 2, tp3: entry + direction * risk * 3,
      rewardRisk, trigger: sweep ? "LIQUIDITY_SWEEP_RECLAIM" : "BOS_RETEST",
      confluence: { sweep, retest, fvg, orderBlock, displacement, h1Aligned, h1Opposed, m5Aligned, m5Opposed },
      references: { swing: pivot, fvg: fvg ? fvgCandidate : null, orderBlock: activeOb },
      candleTime: last.time, expiresAt: last.time + 15 * 60_000
    });
  }
  candidates.sort((a, b) => b.score - a.score);
  const best = candidates[0];
  if (!best) return wait("ستاپ اسمارت‌مانی کامل نیست؛ فعلاً ورود نداریم.", { structure });
  if (best.score < cfg.minConfidence)
    return wait("ستاپ زودهنگام شناسایی شد اما امتیاز تأیید کافی نیست.", { candidate: best });
  return { status: best.side, reason: "ستاپ اسمارت‌مانی تأیید شد؛ قیمت اجرای واقعی و فید را بررسی کن.", ...best };
}
export const SMART_MONEY_DEFAULTS = DEFAULTS;
