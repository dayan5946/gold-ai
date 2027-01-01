import test from "node:test";
import assert from "node:assert/strict";
import { confirmedPivots, findFvgs, findFvgRetest, findLiquidityRetest, findBosRetest, findLevelRetest, detectH1Trend, analyzeSmartMoney, atr, findEmaPullback } from "../src/smart-money-engine.mjs";
const bar = (time, open, high, low, close) => ({ time, open, high, low, close });

test("pivot waits for right-side confirmation", () => {
  const bars = [bar(1,5,6,4,5),bar(2,5,8,4,7),bar(3,7,10,6,9),bar(4,9,7,5,6),bar(5,6,6,4,5)];
  assert.equal(confirmedPivots(bars.slice(0,3),1,1).highs.length,0);
  const pivots = confirmedPivots(bars,1,1);
  assert.equal(pivots.highs.length,1);
  assert.equal(pivots.highs[0].confirmedAt,3);
});
test("detects bullish and bearish FVGs", () => {
  const bars = [bar(1,10,12,9,11),bar(2,11,14,10,13),bar(3,13,15,12.5,14),bar(4,14,15,13,14),bar(5,14,14.5,11,12)];
  const bearish = [bar(1,10,12,9,11),bar(2,8,9,7,8),bar(3,7,8.5,6.5,7)];
  const gaps = [...findFvgs(bars),...findFvgs(bearish)];
  assert.ok(gaps.some(x => x.side === "BULL"));
  assert.ok(gaps.some(x => x.side === "BEAR"));
});

test("validates first bullish FVG retest with bullish rejection", () => {
  const bars = [
    bar(1,9,10,8,9),
    bar(2,10,12,9,11),
    bar(3,11.5,13,11,12.5),
    bar(4,12,12.5,11.5,12),
    bar(5,10.7,11.5,10.5,11.4)
  ];
  const retest = findFvgRetest(bars,"BUY");
  assert.ok(retest);
  assert.equal(retest.side,"BULL");
});
test("rejects an FVG already invalidated before retest", () => {
  const bars = [
    bar(1,9,10,8,9),
    bar(2,10,12,9,11),
    bar(3,11.5,13,11,12.5),
    bar(4,10.2,10.5,9.5,9.8),
    bar(5,10.7,11.5,10.5,11.4)
  ];
  assert.equal(findFvgRetest(bars,"BUY"),null);
});
test("ATR is null until enough bars exist", () => {
  assert.equal(atr([bar(1,10,11,9,10),bar(2,10,12,9,11)],14),null);
});
test("stale M15 candles return WAIT", () => {
  const m15 = Array.from({length:60},(_,i)=>bar(1_000_000+i*900_000,2000,2002,1998,2001));
  const h1 = Array.from({length:30},(_,i)=>bar(1_000_000+i*3_600_000,2000,2003,1997,2001));
  const result = analyzeSmartMoney({m15,h1,spread:.2,now:1_000_000+60*900_000+60_000_000});
  assert.equal(result.status,"WAIT");
  assert.match(result.reason,/قدیمی/);
});
test("rejects malformed candle ordering", () => {
  const m15 = [bar(2,10,11,9,10),bar(1,10,11,9,10)];
  const h1 = Array.from({length:20},(_,i)=>bar(i+1,10,11,9,10));
  assert.throws(()=>analyzeSmartMoney({m15,h1,spread:.1,now:100}),/strictly increasing/);
});
test("daily signal cap returns WAIT", () => {
  const m15 = Array.from({length:60},(_,i)=>bar(1_000_000+i*900_000,2000,2002,1998,2001));
  const h1 = Array.from({length:30},(_,i)=>bar(1_000_000+i*3_600_000,2000,2003,1997,2001));
  const m5 = Array.from({length:20},(_,i)=>bar(1_000_000+i*300_000,2000,2002,1998,2001));
  const result = analyzeSmartMoney({m5,m15,h1,spread:.2,signalsToday:20,now:m15.at(-1).time+1000});
  assert.equal(result.status,"WAIT");
  assert.match(result.reason,/سقف روزانه/);
});

test("signals first bullish retest of an untouched equal-low liquidity pool", () => {
  const bars = [
    bar(1,101,102,100,101),
    bar(2,101,101.5,100,100.5),
    bar(3,100.5,101.5,100.2,101),
    bar(4,101,101.2,100,100.7),
    bar(5,100.7,101.4,100.4,101.2),
    bar(6,101.2,102,101,101.8),
    bar(7,101.8,102.2,101.1,101.5),
    bar(8,100.2,101,99.8,100.8)
  ];
  const pivots = { lows: [
    {index:1,confirmedAt:2,price:100},
    {index:3,confirmedAt:4,price:100.05}
  ], highs: [] };
  const result = findLiquidityRetest(pivots,bars,"BUY",2);
  assert.ok(result);
  assert.equal(result.side,"BUY");
  assert.equal(result.retest,true);
});
test("does not signal liquidity retest after the pool was already closed through", () => {
  const bars = [
    bar(1,101,102,100,101),
    bar(2,101,101.5,100,100.5),
    bar(3,100.5,101.5,100.2,101),
    bar(4,101,101.2,100,100.7),
    bar(5,100.7,101.4,100.4,101.2),
    bar(6,101.2,102,101,101.8),
    bar(7,100.2,100.5,99.5,99.8),
    bar(8,100.2,101,99.8,100.8)
  ];
  const pivots = { lows: [
    {index:1,confirmedAt:2,price:100},
    {index:3,confirmedAt:4,price:100.05}
  ], highs: [] };
  assert.equal(findLiquidityRetest(pivots,bars,"BUY",2),null);
});

test("BOS retest requires a prior break and a rejecting retest candle", () => {
  const bars = [
    bar(1,99,100,98,99),
    bar(2,100.5,102,100.2,101.5),
    bar(3,100.2,101.4,99.9,101.2)
  ];
  const result = findBosRetest(bars,{price:100},"BUY",1);
  assert.ok(result);
  assert.equal(result.retest,true);
  assert.equal(result.breakIndex,1);
});
test("BOS retest rejects a close back below the broken level", () => {
  const bars = [
    bar(1,99,100,98,99),
    bar(2,100.5,102,100.2,101.5),
    bar(3,100.2,100.4,99.5,99.8)
  ];
  assert.equal(findBosRetest(bars,{price:100},"BUY",1),null);
});
test("detects a confirmed support reaction as a level retest", () => {
  const bars = [
    bar(1,101,102,100,101),
    bar(2,100.5,101,99.8,100),
    bar(3,100,101,99.9,100.8)
  ];
  const pivots = {lows:[{index:1,confirmedAt:1,price:100}],highs:[]};
  const result = findLevelRetest(bars,pivots,"BUY",1);
  assert.ok(result);
  assert.equal(result.price,100);
});

test("detects bullish H1 structure from higher highs and higher lows", () => {
  const bars = Array.from({length:20},(_,i)=>bar(i+1,100,102,98,100));
  const pivots = {
    highs:[{price:105,confirmedAt:5},{price:110,confirmedAt:12}],
    lows:[{price:95,confirmedAt:6},{price:100,confirmedAt:13}]
  };
  assert.equal(detectH1Trend(bars,pivots,1).bias,"BUY");
});
test("detects bearish H1 structure from lower highs and lower lows", () => {
  const bars = Array.from({length:20},(_,i)=>bar(i+1,100,102,98,100));
  const pivots = {
    highs:[{price:110,confirmedAt:5},{price:105,confirmedAt:12}],
    lows:[{price:100,confirmedAt:6},{price:95,confirmedAt:13}]
  };
  assert.equal(detectH1Trend(bars,pivots,1).bias,"SELL");
});


test("EMA pullback requires trend alignment and a closed-candle reclaim", () => {
  const bars = Array.from({length:60},(_,i)=>bar(i+1,100+i*.2,100+i*.2+.3,100+i*.2-.3,100+i*.2));
  const closes = bars.slice(0,-1).map(x=>x.close);
  let fast = closes.slice(0,20).reduce((s,x)=>s+x,0)/20;
  const k=2/21; for(let i=20;i<closes.length;i++) fast=closes[i]*k+fast*(1-k);
  bars[bars.length-1]=bar(60,fast-.1,fast+.2,fast-.2,fast+.1);
  const result=findEmaPullback(bars,"BUY",.6);
  assert.ok(result);
  assert.equal(result.reclaimed,true);
  assert.equal(findEmaPullback(bars,"SELL",.6),null);
});

test("BOS retest rejects a weak wick-only break", () => {
  const bars = [
    bar(1,99,100,98,99),
    bar(2,99.2,101.5,99,99.4),
    bar(3,100.1,100.5,99.8,100.3)
  ];
  assert.equal(findBosRetest(bars,{price:100},"BUY",1),null);
});

test("BOS retest rejects a break invalidated before the retest", () => {
  const bars = [
    bar(1,99,100,98,99),
    bar(2,100.1,101.5,100,101.2),
    bar(3,100.2,100.4,99.7,99.8),
    bar(4,100.1,100.5,99.9,100.3)
  ];
  assert.equal(findBosRetest(bars,{price:100},"BUY",1),null);
});
