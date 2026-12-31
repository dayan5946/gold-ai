import test from "node:test";
import assert from "node:assert/strict";
import { confirmedPivots, findFvgs, analyzeSmartMoney } from "../src/smart-money-engine.mjs";
const bar=(time,open,high,low,close)=>({time,open,high,low,close});
test("pivot waits for right-side confirmation",()=>{const b=[bar(1,5,6,4,5),bar(2,5,8,4,7),bar(3,7,10,6,9),bar(4,9,7,5,6),bar(5,6,6,4,5)];assert.equal(confirmedPivots(b.slice(0,4),1,1).highs.length,0);const p=confirmedPivots(b,1,1);assert.equal(p.highs.length,1);assert.equal(p.highs[0].confirmedAt,3);});
test("detects bullish and bearish FVGs",()=>{const b=[bar(1,10,12,9,11),bar(2,11,14,10,13),bar(3,13,15,12.5,14),bar(4,14,15,13,14),bar(5,14,14.5,11,12)];const g=findFvgs(b);assert.ok(g.some(x=>x.side==="BULL"));assert.ok(g.some(x=>x.side==="BEAR"));});
test("stale M15 candles return WAIT",()=>{const m15=Array.from({length:60},(_,i)=>bar(1_000_000+i*900_000,2000,2002,1998,2001));const h1=Array.from({length:30},(_,i)=>bar(1_000_000+i*3_600_000,2000,2003,1997,2001));const r=analyzeSmartMoney({m15,h1,spread:.2,now:1_000_000+60*900_000+60_000_000});assert.equal(r.status,"WAIT");assert.match(r.reason,/قدیمی/);});
test("rejects malformed candle ordering",()=>{const m15=[bar(2,10,11,9,10),bar(1,10,11,9,10)];const h1=Array.from({length:20},(_,i)=>bar(i+1,10,11,9,10));assert.throws(()=>analyzeSmartMoney({m15,h1,spread:.1,now:100}),/strictly increasing/);});
