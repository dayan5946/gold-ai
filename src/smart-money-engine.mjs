/**
 * GOLD AI — Unified Smart Money engine.
 * Closed candles only; no broker execution.
 */
const DEFAULTS = Object.freeze({pivotLeft:3,pivotRight:3,atrPeriod:14,minConfidence:60,minRewardRisk:1.5,stopAtrBuffer:.15,maxStopAtr:3,maxSpreadAtr:.16,maxAgeMs:20*60_000,maxSignalsPerDay:5,entryZoneAtr:.10});
function validBar(b){return b&&Number.isFinite(b.time)&&[b.open,b.high,b.low,b.close].every(Number.isFinite)&&b.high>=Math.max(b.open,b.close,b.low)&&b.low<=Math.min(b.open,b.close,b.high)}
function normalizeBars(bars){if(!Array.isArray(bars))throw new TypeError("bars must be an array");const a=bars.map(b=>({...b}));for(let i=0;i<a.length;i++){if(!validBar(a[i]))throw new TypeError("invalid OHLC bar at index "+i);if(i&&a[i].time<=a[i-1].time)throw new TypeError("bar timestamps must be strictly increasing")}return a}
export function atr(bars,period=14){if(bars.length<=period)return null;const tr=[];for(let i=1;i<bars.length;i++){const b=bars[i],p=bars[i-1];tr.push(Math.max(b.high-b.low,Math.abs(b.high-p.close),Math.abs(b.low-p.close)))}let v=tr.slice(0,period).reduce((s,x)=>s+x,0)/period;for(let i=period;i<tr.length;i++)v=(v*(period-1)+tr[i])/period;return v}
export function confirmedPivots(bars,left=3,right=3){const highs=[],lows=[];for(let i=left;i<bars.length-right;i++){let hi=true,lo=true;for(let j=i-left;j<=i+right;j++){if(j===i)continue;if(bars[j].high>=bars[i].high)hi=false;if(bars[j].low<=bars[i].low)lo=false}if(hi)highs.push({index:i,confirmedAt:i+right,price:bars[i].high,time:bars[i].time});if(lo)lows.push({index:i,confirmedAt:i+right,price:bars[i].low,time:bars[i].time})}return{highs,lows}}
export function findFvgs(bars,lookback=80){const out=[];for(let i=Math.max(2,bars.length-lookback);i<bars.length;i++){const a=bars[i-2],c=bars[i];if(c.low>a.high)out.push({side:"BULL",low:a.high,high:c.low,index:i,time:c.time});if(c.high<a.low)out.push({side:"BEAR",low:c.high,high:a.low,index:i,time:c.time})}return out}
const last=(a)=>a[a.length-1];
function nearest(items,price,side){const xs=items.map(x=>x.price).filter(x=>side==="BUY"?x>price:x<price);return xs.length?(side==="BUY"?Math.min(...xs):Math.max(...xs)):null}
function sideSetup(side,bars,h1,m5,pivots,h1p,m5p,volatility){
 const i=bars.length-1,b=bars[i],priorHigh=pivots.highs.filter(x=>x.confirmedAt<i),priorLow=pivots.lows.filter(x=>x.confirmedAt<i);
 const swing=side==="BUY"?last(priorLow):last(priorHigh);
 const recent=bars.slice(-4,-1);
 const sweep=!!swing&&recent.some(x=>side==="BUY"?x.low<swing.price&&x.close>swing.price:x.high>swing.price&&x.close<swing.price);
 const h1High=last(h1p.highs.filter(x=>x.confirmedAt<h1.length-1)),h1Low=last(h1p.lows.filter(x=>x.confirmedAt<h1.length-1)),h1last=last(h1);
 const h1Aligned=side==="BUY"?!!h1High&&h1last.close>h1High.price:!!h1Low&&h1last.close<h1Low.price;
 const h1Opposed=side==="BUY"?!!h1Low&&h1last.close<h1Low.price:!!h1High&&h1last.close>h1High.price;
 const m5last=last(m5),m5High=last(m5p.highs.filter(x=>x.confirmedAt<m5.length-1)),m5Low=last(m5p.lows.filter(x=>x.confirmedAt<m5.length-1));
 const m5Aligned=side==="BUY"?!!m5High&&m5last.close>m5High.price:!!m5Low&&m5last.close<m5Low.price;
 const fvgs=findFvgs(bars,60).filter(x=>x.side===(side==="BUY"?"BULL":"BEAR")&&i-x.index<=12);
 const gap=last(fvgs),fvg=!!gap&&(b.close>=gap.low-volatility*.15&&b.close<=gap.high+volatility*.6);
 let ob=null;for(let j=i-1;j>=Math.max(0,i-8);j--){const x=bars[j];if(side==="BUY"?x.close<x.open:x.close>x.open){ob={low:x.low,high:x.high,index:j};break}}
 const orderBlock=!!ob&&b.close>=ob.low-volatility*.25&&b.close<=ob.high+volatility*.25;
 const displacement=side==="BUY"?b.close>b.open&&b.close-b.open>=volatility*.55:b.close<b.open&&b.open-b.close>=volatility*.55;
 const bosRetest=!!swing&&recent.some(x=>side==="BUY"?x.close>swing.price:x.close<swing.price)&&recent.some(x=>side==="BUY"?x.low<=swing.price+volatility*.2&&x.close>=swing.price:x.high>=swing.price-volatility*.2&&x.close<=swing.price);
 const score=Math.max(0,Math.min(100,(sweep?28:0)+(bosRetest?22:0)+(fvg?14:0)+(orderBlock?10:0)+(displacement?12:0)+(h1Aligned?6:0)+(m5Aligned?8:0)-(h1Opposed?6:0)));
 return{side,score,sweep,bosRetest,fvg,orderBlock,displacement,h1Aligned,h1Opposed,m5Aligned,swing,ob,gap};
}
export function analyzeSmartMoney(input,options={}){
 const cfg={...DEFAULTS,...options},m15=normalizeBars(input?.m15||[]),h1=normalizeBars(input?.h1||[]),m5=normalizeBars(input?.m5||[]),now=Number.isFinite(input?.now)?input.now:Date.now();
 const wait=(reason,extra={})=>({status:"WAIT",reason,...extra});
 if(m15.length<40||h1.length<20)return wait("تعداد کندل بسته‌شده M15 یا H1 کافی نیست.");
 const bar=last(m15),age=now-bar.time;if(!Number.isFinite(age)||age< -60_000||age>cfg.maxAgeMs)return wait("آخرین کندل M15 قدیمی یا زمان آن نامعتبر است.");
 if(input?.signalsToday>=cfg.maxSignalsPerDay)return wait("سقف روزانه سیگنال پر شده است.");
 if(m5.length<12)return wait("تعداد کندل بسته‌شده M5 کافی نیست.");
 const volatility=atr(m15,cfg.atrPeriod),spread=Number(input?.spread);if(!volatility||!Number.isFinite(spread)||spread<0)return wait("ATR یا اسپرد فید معتبر نیست.");
 if(spread/volatility>cfg.maxSpreadAtr)return wait("اسپرد نسبت به نوسان بازار بیش از حد مجاز است.");
 const p=confirmedPivots(m15,cfg.pivotLeft,cfg.pivotRight),hp=confirmedPivots(h1,cfg.pivotLeft,cfg.pivotRight),mp=confirmedPivots(m5,2,2);
 const candidates=["BUY","SELL"].map(s=>sideSetup(s,m15,h1,m5,p,hp,mp,volatility));
 const eligible=candidates.filter(x=>(x.sweep||x.bosRetest)&&(x.fvg||x.orderBlock||x.displacement));
 eligible.sort((a,b)=>b.score-a.score);const best=eligible[0];
 const analysis={buyScore:candidates[0].score,sellScore:candidates[1].score,atr:volatility,structure:{high:last(p.highs)?.price??null,low:last(p.lows)?.price??null},confluence:candidates};
 if(!best)return wait("هنوز ترکیب معتبر شکار نقدینگی/پولبک و تأیید حرکتی شکل نگرفته است.",{analysis});
 if(best.score<cfg.minConfidence)return wait("ستاپ اولیه دیده شد اما امتیاز تأیید کافی نیست.",{analysis,candidate:best});
 const entry=bar.close,anchor=best.side==="BUY"?Math.min(best.swing?.price??bar.low,best.ob?.low??bar.low):Math.max(best.swing?.price??bar.high,best.ob?.high??bar.high);
 const stop=best.side==="BUY"?anchor-volatility*cfg.stopAtrBuffer:anchor+volatility*cfg.stopAtrBuffer,risk=Math.abs(entry-stop);
 if(!Number.isFinite(risk)||risk<=0||risk>volatility*cfg.maxStopAtr)return wait("حد ضرر ساختاری بیش از حد دور یا نامعتبر است.",{analysis,candidate:best});
 const levels=best.side==="BUY"?p.highs:p.lows,target=nearest(levels,entry,best.side)??entry+(best.side==="BUY"?1:-1)*risk*2,rr=Math.abs(target-entry)/risk;
 if(rr<cfg.minRewardRisk)return wait("نقدینگی هدف نزدیک است و نسبت ریسک به بازده مناسب نیست.",{analysis,candidate:best});
 const half=volatility*cfg.entryZoneAtr,dir=best.side==="BUY"?1:-1;
 return{status:best.side,score:best.score,entry,entryZone:{low:entry-half,high:entry+half},stopLoss:stop,tp1:target,tp2:entry+dir*risk*2,tp3:entry+dir*risk*3,rewardRisk:rr,expiresAt:bar.time+15*60_000,candleTime:bar.time,trigger:best.sweep?"LIQUIDITY SWEEP":"BOS + RETEST",confluence:best,analysis,reason:"ستاپ اسمارت‌مانی به حد امتیاز رسیده است؛ پیش از تصمیم، اسپرد و قیمت بروکر را بررسی کن."}
}
export const SMART_MONEY_DEFAULTS=DEFAULTS;
