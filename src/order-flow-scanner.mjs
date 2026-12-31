/**
 * GOLD AI free Order Flow research scanner.
 * Estimates candle pressure; never claims true exchange aggressor volume or order-book depth.
 * Absorption/divergence are heuristic alerts and require price-structure confirmation.
 */
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
function pressure(bars,weighted){
 let buy=0,sell=0;
 for(const b of bars){const range=Math.max(b.high-b.low,1e-8),loc=clamp((b.close-b.low)/range,0,1),body=clamp((b.close-b.open)/range,-1,1),share=clamp(.65*loc+.35*clamp(.5+body*.25,0,1),0,1),w=weighted&&Number.isFinite(b.volume)&&b.volume>0?b.volume:1;buy+=w*share;sell+=w*(1-share)}
 const total=buy+sell||1;return{buy,sell,delta:(buy-sell)/total*100};
}
export function scanOrderFlow(bars,lookback=24){
 if(!Array.isArray(bars)||bars.length<lookback)return{available:false,mode:"none",label:"داده کندلی کافی نیست",buyPct:null,sellPct:null,deltaPct:null,relativeVolume:null,bias:"NEUTRAL",score:0,absorption:"نامشخص",divergence:"نامشخص"};
 const xs=bars.slice(-lookback),usable=xs.filter(b=>[b.open,b.high,b.low,b.close].every(Number.isFinite)&&b.high>=b.low);
 if(usable.length<Math.min(12,lookback/2))return{available:false,mode:"none",label:"داده کندلی نامعتبر است",buyPct:null,sellPct:null,deltaPct:null,relativeVolume:null,bias:"NEUTRAL",score:0,absorption:"نامشخص",divergence:"نامشخص"};
 const hasVolume=usable.filter(b=>Number.isFinite(b.volume)&&b.volume>0).length>=Math.min(12,lookback/2),whole=pressure(usable,hasVolume),recent=usable.slice(-6),prior=usable.slice(-12,-6),rp=pressure(recent,hasVolume),pp=pressure(prior,hasVolume);
 let relative=null;if(hasVolume){const vols=usable.map(b=>b.volume).filter(v=>v>0),cut=Math.min(4,Math.max(1,vols.length-1)),base=vols.slice(0,-cut),last=vols.slice(-cut),avg=base.length?base.reduce((s,x)=>s+x,0)/base.length:0;relative=avg>0?last.reduce((s,x)=>s+x,0)/last.length/avg:null}
 const lowNow=Math.min(...recent.map(b=>b.low)),lowPrev=Math.min(...prior.map(b=>b.low)),highNow=Math.max(...recent.map(b=>b.high)),highPrev=Math.max(...prior.map(b=>b.high));
 const lowerWick=recent.reduce((s,b)=>s+Math.max(0,Math.min(b.open,b.close)-b.low)/Math.max(b.high-b.low,1e-8),0)/recent.length;
 const upperWick=recent.reduce((s,b)=>s+Math.max(0,b.high-Math.max(b.open,b.close))/Math.max(b.high-b.low,1e-8),0)/recent.length;
 const bullAbs=rp.delta<=-8&&lowerWick>=.28&&recent.at(-1).close>=recent.at(-1).low+(recent.at(-1).high-recent.at(-1).low)*.55;
 const bearAbs=rp.delta>=8&&upperWick>=.28&&recent.at(-1).close<=recent.at(-1).low+(recent.at(-1).high-recent.at(-1).low)*.45;
 const bullDiv=lowNow<lowPrev&&rp.delta>pp.delta+5,bearDiv=highNow>highPrev&&rp.delta<pp.delta-5;
 const bias=whole.delta>=8?"BUY":whole.delta<=-8?"SELL":"NEUTRAL";
 const bonus=(bullAbs||bearAbs?2:0)+(bullDiv||bearDiv?2:0)+(relative!==null&&relative>=1.2?2:0);
 const score=Math.min(8,Math.round(Math.max(0,Math.abs(whole.delta)-5)*.25+bonus));
 return{available:true,mode:hasVolume?"tick-volume":"candle-only",label:hasVolume?"تخمین فشار با تیک‌ولوم":"تخمین فشار کندلی؛ تیک‌ولوم در دسترس نیست",buyPct:whole.buy/(whole.buy+whole.sell)*100,sellPct:whole.sell/(whole.buy+whole.sell)*100,deltaPct:whole.delta,recentDeltaPct:rp.delta,relativeVolume:relative,bias,score,absorption:bullAbs?"احتمال جذب فروش":bearAbs?"احتمال جذب خرید":"نشانه روشن جذب دیده نشد",divergence:bullDiv?"واگرایی مثبت احتمالی":bearDiv?"واگرایی منفی احتمالی":"واگرایی مشخص نیست",signals:{bullishAbsorption:bullAbs,bearishAbsorption:bearAbs,bullishDivergence:bullDiv,bearishDivergence:bearDiv},observations:usable.length};
}
