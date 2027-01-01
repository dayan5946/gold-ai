#!/usr/bin/env node
import fs from "node:fs";
import { analyzeSmartMoney } from "../src/smart-money-engine.mjs";
import { scanOrderFlow } from "../src/order-flow-scanner.mjs";

const DIR="data", DAY=86400000, TF={m5:300000,m15:900000,h1:3600000};
const commission=Number(process.env.XAUUSD_COMMISSION_USD_PER_LOT_ROUND_TURN||0);
const contract=Number(process.env.XAUUSD_CONTRACT_SIZE_OZ||100);
const slip=Number(process.env.XAUUSD_SLIPPAGE_PER_SIDE||0.05);
const lotSize=Number(process.env.XAUUSD_BACKTEST_LOT_SIZE||0.01);
const maxRiskUsd=Number(process.env.XAUUSD_MAX_RISK_USD||5);
const minRewardRisk=1.5;
if(!Number.isFinite(commission)||commission<0||!Number.isFinite(contract)||contract<=0||!Number.isFinite(slip)||slip<0||!Number.isFinite(lotSize)||lotSize<=0||!Number.isFinite(maxRiskUsd)||maxRiskUsd<=0) throw Error("Invalid execution-cost or risk settings");
function load(tf,side){
 const p=DIR+"/xauusd-"+tf+"-"+side+".csv";
 const lines=fs.readFileSync(p,"utf8").replace(/^\uFEFF/,"").trim().split(/\r?\n/);
 const head=lines.shift().split(",").map(x=>x.trim().toLowerCase());
 const ix=Object.fromEntries(head.map((x,i)=>[x,i]));
 for(const k of ["timestamp","open","high","low","close"]) if(ix[k]===undefined) throw Error("Unexpected CSV columns in "+p+": "+head.join(","));
 const out=new Map();
 for(const line of lines){const c=line.split(",");const t=Number(c[ix.timestamp]);const vals=["open","high","low","close"].map(k=>Number(c[ix[k]]));const vol=ix.volume===undefined?0:Number(c[ix.volume]||0);
  if(Number.isFinite(t)&&vals.every(Number.isFinite)&&vals[1]>=Math.max(vals[0],vals[3],vals[2])&&vals[2]<=Math.min(vals[0],vals[3],vals[1]))out.set(t,{time:t,open:vals[0],high:vals[1],low:vals[2],close:vals[3],volume:Number.isFinite(vol)?vol:0});
 }
 return out;
}
function pair(tf){
 const bid=load(tf,"bid"),ask=load(tf,"ask"),out=[];
 for(const t of [...bid.keys()].filter(x=>ask.has(x)).sort((a,b)=>a-b)){
  const b=bid.get(t),a=ask.get(t),mid={time:t+TF[tf],open:(b.open+a.open)/2,high:(b.high+a.high)/2,low:(b.low+a.low)/2,close:(b.close+a.close)/2,volume:b.volume||a.volume||0};
  out.push({...mid,bid_open:b.open,bid_high:b.high,bid_low:b.low,bid_close:b.close,ask_open:a.open,ask_high:a.high,ask_low:a.low,ask_close:a.close,spread:a.close-b.close});
 }
 return out;
}
const m5=pair("m5"),m15=pair("m15"),h1=pair("h1");
if(m5.length<1000||m15.length<500||h1.length<100)throw Error("Insufficient paired bid/ask history: M5 "+m5.length+", M15 "+m15.length+", H1 "+h1.length);
const start=Date.now()-90*DAY;
const iStart=m15.findIndex(x=>x.time>=start);
if(iStart<0||m15.at(-1).time-m15[iStart].time<80*DAY)throw Error("Less than 80 days of M15 history available");
const holdoutTime=m15[Math.floor(iStart+(m15.length-iStart)*.70)].time;
const commissionOz=commission/contract;
function stats(trades,label){
 const closed=trades.filter(x=>x.outcome!=="UNRESOLVED"),wins=closed.filter(x=>x.netR>0),losses=closed.filter(x=>x.netR<=0);
 const gp=wins.reduce((s,x)=>s+x.netR,0),gl=Math.abs(losses.reduce((s,x)=>s+x.netR,0));
 let eq=0,peak=0,dd=0,streak=0,longest=0;
 for(const t of closed){eq+=t.netR;peak=Math.max(peak,eq);dd=Math.max(dd,peak-eq);if(t.netR<=0){streak++;longest=Math.max(longest,streak)}else streak=0}
 return {sample:label,trades:closed.length,wins:wins.length,losses:losses.length,unresolved:trades.length-closed.length,winRatePct:closed.length?+(100*wins.length/closed.length).toFixed(2):null,netR:+closed.reduce((s,x)=>s+x.netR,0).toFixed(2),avgNetR:closed.length?+(closed.reduce((s,x)=>s+x.netR,0)/closed.length).toFixed(3):null,profitFactor:gl?+(gp/gl).toFixed(3):null,maxDrawdownR:+dd.toFixed(2),longestLosingStreak:longest};
}
function runThreshold(threshold,setupMode="COMBINED"){
 const trades=[];let dayKey="",dayCount=0,lastExit=-Infinity;
 let j5=0,j1=0;
 for(let i=iStart;i<m15.length-1;i++){
  const b=m15[i],signalTime=b.time;
  if(signalTime<=lastExit)continue;
  const d=new Date(signalTime).toISOString().slice(0,10);if(d!==dayKey){dayKey=d;dayCount=0}
  if(dayCount>=20)continue;
  while(j5<m5.length&&m5[j5].time<=signalTime)j5++;
  while(j1<h1.length&&h1[j1].time<=signalTime)j1++;
  const m5cut=m5.slice(0,j5),h1cut=h1.slice(0,j1),m15cut=m15.slice(Math.max(0,i-399),i+1);
  if(m5cut.length<12||h1cut.length<20||m15cut.length<40)continue;
  const flow=scanOrderFlow(m5cut,24);
  const sig=analyzeSmartMoney({m5:m5cut.slice(-300),m15:m15cut,h1:h1cut.slice(-240),spread:b.spread,orderFlow:flow,now:signalTime+1000,signalsToday:dayCount},{minConfidence:threshold,setupMode});
  if(!["BUY","SELL"].includes(sig.status))continue;
  // Paired M5 timestamps are candle CLOSE times. Use the first bar closing strictly AFTER the M15 signal close; its open is the first executable price after the signal, avoiding same-bar look-ahead.
  const entryIndex=m5.findIndex(x=>x.time>signalTime);
  if(entryIndex<0||m5[entryIndex].time-signalTime!==TF.m5)continue;
  const eb=m5[entryIndex],side=sig.status,entry=side==="BUY"?eb.ask_open:eb.bid_open,sl=sig.stopLoss,tp=sig.tp1;
  const risk=Math.abs(entry-sl),minRisk=Math.max(0.50,2.5*b.spread),structuralRiskUsd=risk*lotSize*contract,estimatedCostsUsd=(2*slip*lotSize*contract)+(commission*lotSize),totalRiskUsd=structuralRiskUsd+estimatedCostsUsd,actualRewardRisk=risk>0?Math.abs(tp-entry)/risk:0;
  if(!(risk>=minRisk)||totalRiskUsd>maxRiskUsd||actualRewardRisk<minRewardRisk)continue;
  dayCount++;
  let exit=null,outcome="UNRESOLVED",exitIndex=-1;
  for(let k=entryIndex;k<m5.length;k++){
   const x=m5[k],lo=side==="BUY"?x.bid_low:x.ask_low,hi=side==="BUY"?x.bid_high:x.ask_high,op=side==="BUY"?x.bid_open:x.ask_open;
   const stopHit=side==="BUY"?lo<=sl:hi>=sl,targetHit=side==="BUY"?hi>=tp:lo<=tp;
   if(stopHit&&targetHit){exit=side==="BUY"?Math.min(op,sl):Math.max(op,sl);outcome="SL";exitIndex=k;break}
   if(stopHit){exit=side==="BUY"?Math.min(op,sl):Math.max(op,sl);outcome="SL";exitIndex=k;break}
   if(targetHit){exit=tp;outcome="TP";exitIndex=k;break}
  }
  const grossR=exit===null?null:(side==="BUY"?(exit-entry):(entry-exit))/risk;
  const costR=exit===null?null:((2*slip+commissionOz)/risk);
  const netR=exit===null?null:grossR-costR;
  const t={side,score:sig.score,trigger:sig.trigger,signalTime,entryTime:signalTime,entryBarCloseTime:eb.time,entry,sl,tp,risk,structuralRiskUsd:+structuralRiskUsd.toFixed(2),estimatedCostsUsd:+estimatedCostsUsd.toFixed(2),riskUsd:+totalRiskUsd.toFixed(2),actualRewardRisk:+actualRewardRisk.toFixed(2),exitTime:exitIndex>=0?m5[exitIndex].time:null,exit,outcome,grossR:exit===null?null:+grossR.toFixed(4),netR:exit===null?null:+netR.toFixed(4),spreadAtSignal:b.spread};
  trades.push(t);
  if(exitIndex>=0)lastExit=m5[exitIndex].time;
 }
 const closed=trades.filter(x=>x.outcome!=="UNRESOLVED");
 const split=trades.filter(x=>x.signalTime>=holdoutTime),daily=new Map();
 for(const t of trades){const day=new Date(t.signalTime).toISOString().slice(0,10);daily.set(day,(daily.get(day)||0)+1)}
 const coveredDays=Math.max(1,Math.ceil((m15.at(-1).time-m15[iStart].time)/DAY)),maxSignalsInDay=daily.size?Math.max(...daily.values()):0;
 return {setupMode,threshold,all:stats(trades,"all 90-day sample"),holdout:stats(split,"last 30% chronological holdout"),bySide:Object.fromEntries(["BUY","SELL"].map(s=>[s,{all:stats(trades.filter(x=>x.side===s),s+" all"),holdout:stats(split.filter(x=>x.side===s),s+" holdout")} ])),signals:trades.length,activeDays:daily.size,averageSignalsPerCalendarDay:+(trades.length/coveredDays).toFixed(2),averageSignalsPerActiveDay:daily.size?+(trades.length/daily.size).toFixed(2):0,maxSignalsInDay,averageScore:trades.length?+(trades.reduce((a,x)=>a+x.score,0)/trades.length).toFixed(1):null,trades:trades.slice(-250)};
}
const results=[45,50,55].map(threshold=>{const combined=runThreshold(threshold,"COMBINED");return {...combined,strategies:Object.fromEntries(["SWEEP","FVG","LIQUIDITY_RETEST","ORDER_BLOCK_RETEST","BOS_RETEST","LEVEL_RETEST","EMA_PULLBACK"].map(mode=>[mode,runThreshold(threshold,mode)]))}});
const report={generatedAt:new Date().toISOString(),symbol:"XAUUSD",engine:"src/smart-money-engine.mjs + src/order-flow-scanner.mjs",source:"Dukascopy paired bid/ask historical candles",lookbackDays:90,status:"complete",method:"90-day independent setup-mode closed-candle walk-forward replay with H1 structure trend-direction filter enabled. At each M15 close, engine receives only M5/M15/H1 candles closed by that timestamp. Entry at next M5 open; BUY executes ask and exits bid, SELL executes bid and exits ask. If SL and TP hit in same M5 bar, SL first. One position at a time; max twenty accepted entries per UTC day. M5 bars are timestamped by close; entry is the open of the first M5 bar closing strictly after the M15 signal close, preventing same-bar look-ahead.",holdoutStart:new Date(holdoutTime).toISOString(),executionCosts:{extraSlippagePerSideUsdPerOz:slip,commissionUsdPerLotRoundTurn:commission,contractSizeOz:contract,commissionUsdPerOzRoundTurn:commissionOz,lotSize,maxRiskUsd,minRewardRisk,swapIncluded:false},data:{m5:m5.length,m15:m15.length,h1:h1.length,firstM15:new Date(m15[iStart].time).toISOString(),lastM15:new Date(m15.at(-1).time).toISOString()},caveats:["A hard minimum structural stop distance of max($0.50, 2.5 × signal spread) rejects spread-dominated micro-stops. Actual next-M5-open structural risk plus modeled round-turn slippage and commission is rechecked against the configured USD cap and 1.5 minimum reward/risk before accepting a trade.","SWEEP, FVG, LIQUIDITY_RETEST, ORDER_BLOCK_RETEST and BOS_RETEST are replayed independently; COMBINED retains the live engine selection logic. Each mode has a maximum of twenty entries per UTC day.","H1 trend direction is inferred from confirmed higher-high/higher-low or lower-high/lower-low structure; neutral/transitional H1 allows both directions.",
"Live macro-news reaction filter is not included in this historical backtest because timestamped historical headline and release-surprise data are not available in this dataset.",
"Order Flow is a candle/tick-volume heuristic, not exchange aggressor volume or order-book depth.","Dukascopy prices may differ from the user's broker feed.","Only TP1 is used for win-rate measurement; TP2/TP3 are not counted.","Swap is excluded. Signals with no resolved exit by end of data are excluded from win-rate denominator."],results};
fs.writeFileSync("smart-money-backtest-report.json",JSON.stringify(report,null,2)+"\n");
for(const r of results)console.log(JSON.stringify({threshold:r.threshold,combined:{all:r.all,holdout:r.holdout},strategies:Object.fromEntries(Object.entries(r.strategies).map(([k,v])=>[k,{all:v.all,holdout:v.holdout,signals:v.signals}]))}));
