/**
 * Free Order Flow proxy.
 * Estimates pressure from candle close location weighted by reported tick volume.
 * It is NOT exchange aggressor volume, a real order book, or global XAUUSD volume.
 */
export function scanOrderFlow(bars, lookback=24){
 if(!Array.isArray(bars)||bars.length<lookback)return{available:false,label:"داده کافی نیست",buyPct:null,sellPct:null,deltaPct:null,relativeVolume:null,bias:"NEUTRAL",score:0};
 const xs=bars.slice(-lookback),usable=xs.filter(b=>Number.isFinite(b.volume)&&b.volume>0&&Number.isFinite(b.high)&&Number.isFinite(b.low)&&Number.isFinite(b.close)&&Number.isFinite(b.open));
 if(usable.length<Math.min(12,lookback/2))return{available:false,label:"تیک‌ولوم در فید موجود نیست",buyPct:null,sellPct:null,deltaPct:null,relativeVolume:null,bias:"NEUTRAL",score:0};
 let buy=0,sell=0;
 for(const b of usable){const range=Math.max(b.high-b.low,1e-8),location=Math.max(0,Math.min(1,(b.close-b.low)/range)),body=Math.max(-1,Math.min(1,(b.close-b.open)/range));const directional=Math.max(0,Math.min(1,.5+body*.25));const buyShare=Math.max(0,Math.min(1,.65*location+.35*directional));buy+=b.volume*buyShare;sell+=b.volume*(1-buyShare)}
 const total=buy+sell||1,delta=(buy-sell)/total*100,avg=usable.slice(0,-Math.min(4,usable.length-1)).reduce((s,b)=>s+b.volume,0)/Math.max(1,usable.length-Math.min(4,usable.length-1)),recent=usable.slice(-4).reduce((s,b)=>s+b.volume,0)/Math.min(4,usable.length),relative=avg>0?recent/avg:1;
 const bias=delta>=8?"BUY":delta<=-8?"SELL":"NEUTRAL";
 const score=Math.min(8,Math.round(Math.max(0,Math.abs(delta)-5)*.35+(relative>=1.2?2:0)));
 return{available:true,label:"تخمین فشار از تیک‌ولوم کندلی",buyPct:buy/total*100,sellPct:sell/total*100,deltaPct:delta,relativeVolume:relative,bias,score,observations:usable.length};
}
