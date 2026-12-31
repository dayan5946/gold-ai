/**
 * Free candle-pressure scanner.
 * Uses tick volume only when the feed supplies it. Otherwise it falls back to
 * equal-weight candle pressure and explicitly disables relative-volume claims.
 * Never represents this estimate as exchange aggressor volume or order-book data.
 */
export function scanOrderFlow(bars, lookback=24){
 if(!Array.isArray(bars)||bars.length<lookback)return{available:false,mode:"none",label:"داده کندلی کافی نیست",buyPct:null,sellPct:null,deltaPct:null,relativeVolume:null,bias:"NEUTRAL",score:0};
 const xs=bars.slice(-lookback),usable=xs.filter(b=>[b.open,b.high,b.low,b.close].every(Number.isFinite)&&b.high>=b.low);
 if(usable.length<Math.min(12,lookback/2))return{available:false,mode:"none",label:"داده کندلی نامعتبر است",buyPct:null,sellPct:null,deltaPct:null,relativeVolume:null,bias:"NEUTRAL",score:0};
 const hasVolume=usable.filter(b=>Number.isFinite(b.volume)&&b.volume>0).length>=Math.min(12,lookback/2);
 let buy=0,sell=0,volumes=[];
 for(const b of usable){
  const range=Math.max(b.high-b.low,1e-8),location=Math.max(0,Math.min(1,(b.close-b.low)/range)),body=Math.max(-1,Math.min(1,(b.close-b.open)/range));
  const buyShare=Math.max(0,Math.min(1,.65*location+.35*Math.max(0,Math.min(1,.5+body*.25))));
  const weight=hasVolume?b.volume:1;buy+=weight*buyShare;sell+=weight*(1-buyShare);if(hasVolume)volumes.push(weight);
 }
 const total=buy+sell||1,delta=(buy-sell)/total*100;
 let relative=null;if(hasVolume){const cut=Math.min(4,Math.max(1,volumes.length-1)),base=volumes.slice(0,-cut),recent=volumes.slice(-cut).reduce((s,x)=>s+x,0)/cut,avg=base.length?base.reduce((s,x)=>s+x,0)/base.length:0;relative=avg>0?recent/avg:null}
 const bias=delta>=8?"BUY":delta<=-8?"SELL":"NEUTRAL",score=Math.min(8,Math.round(Math.max(0,Math.abs(delta)-5)*.35+(relative!==null&&relative>=1.2?2:0)));
 return{available:true,mode:hasVolume?"tick-volume":"candle-only",label:hasVolume?"تخمین فشار با تیک‌ولوم":"تخمین فشار کندلی؛ تیک‌ولوم در دسترس نیست",buyPct:buy/total*100,sellPct:sell/total*100,deltaPct:delta,relativeVolume:relative,bias,score,observations:usable.length};
}
