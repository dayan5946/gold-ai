import test from "node:test";
import assert from "node:assert/strict";
import { confirmedPivots, findFvgs, findFvgRetest, findLiquidityRetest, analyzeSmartMoney, atr, isEligibleSetup } from "../src/smart-money-engine.mjs";
import { nextBarIndexAfterSignal } from "../src/backtest-execution.mjs";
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
  const result = analyzeSmartMoney({m15,h1,spread:.2,signalsToday:5,now:m15.at(-1).time+1000});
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


test("a valid FVG retest is an independent eligible entry setup", () => {
  const setup = { fvg: true, fvgRetest: true, sweep: false, rejection: false, bosRetest: false, liquidityRetest: false, orderBlock: false, displacement: false };
  assert.equal(isEligibleSetup(setup, "FVG"), true);
  assert.equal(isEligibleSetup(setup, "COMBINED"), true);
});
test("an FVG without a retest cannot trigger an entry", () => {
  const setup = { fvg: true, fvgRetest: false, sweep: false, rejection: false, bosRetest: false, liquidityRetest: false, orderBlock: false, displacement: false };
  assert.equal(isEligibleSetup(setup, "FVG"), false);
  assert.equal(isEligibleSetup(setup, "COMBINED"), false);
});


test("backtest enters on the first M5 bar after the M15 signal close, not the just-closed bar", () => {
  const bars = [{time:300000,open:100},{time:600000,open:101},{time:900000,open:102}];
  assert.equal(nextBarIndexAfterSignal(bars,300000),1);
});
test("backtest finds the next available M5 bar after a signal timestamp", () => {
  const bars = [{time:300000},{time:900000},{time:1200000}];
  assert.equal(nextBarIndexAfterSignal(bars,300000),1);
});
test("backtest returns -1 when no post-signal M5 candle exists", () => {
  const bars = [{time:300000},{time:600000}];
  assert.equal(nextBarIndexAfterSignal(bars,600000),-1);
});
