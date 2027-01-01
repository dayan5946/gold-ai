/**
 * GOLD AI — Smart Money engine v2.
 * Closed candles only. Heuristic confluence score, not win probability.
 */
const DEFAULTS=Object.freeze({pivotLeft:3,pivotRight:3,atrPeriod:14,minConfidence:45,minRewardRisk:1.5,stopAtrBuffer:.15,maxStopAtr:3,maxSpreadAtr:.16,maxAgeMs:20*60_000,maxSignalsPerDay:20,entryZoneAtr:.10,maxRiskUsd:5,lotSize:.01,contractSizeOz:100});
const last=a=>a[a.length-1];
function validBar(b){return b&&Number.isFinite(b.time)&&[b.open,b.high,b.low,b.close].every(Number.isFinite)&&b.high>=Math.max(b.open,b.close,b.low)&&b.low<=Math.min(b.open,b.close,b.high)}
function normalizeBars(bars){if(!Array.isArray(bars))throw new TypeError("bars must be an array");const a=bars.map(b=>({...b}));for(let i=0;i<a.length;i++){if(!validBar(a[i]))throw new TypeError("invalid OHLC bar at index "+i);if(i&&a[i].time<=a[i-1].time)throw new TypeError("bar timestamps must be strictly increasing")}return a}
export function atr(bars,period=14){if(bars.length<=period)return null;const tr=[];for(let i=1;i<bars.length;i++){const b=bars[i],p=bars[i-1];tr.push(Math.max(b.high-b.low,Math.abs(b.high-p.close),Math.abs(b.low-p.close)))}let v=tr.slice(0,period).reduce((s,x)=>s+x,0)/period;for(let i=period;i<tr.length;i++)v=(v*(period-1)+tr[i])/period;return v}
export function confirmedPivots(bars,left=3,right=3){const highs=[],lows=[];for(let i=left;i<bars.length-right;i++){let hi=true,lo=true;for(let j=i-left;j<=i+right;j++){if(j===i)continue;if(bars[j].high>=bars[i].high)hi=false;if(bars[j].low<=bars[i].low)lo=false}if(hi)highs.push({index:i,confirmedAt:i+right,price:bars[i].high,time:bars[i].time});if(lo)lows.push({index:i,confirmedAt:i+right,price:bars[i].low,time:bars[i].time})}return{highs,lows}}
export function findFvgs(bars,lookback=80){const out=[];for(let i=Math.max(2,bars.length-lookback);i<bars.length;i++){const a=bars[i-2],c=bars[i];if(c.low>a.high)out.push({side:"BULL",low:a.high,high:c.low,index:i,time:c.time});if(c.high<a.low)out.push({side:"BEAR",low:c.high,high:a.low,index:i,time:c.time})}return out}
export function findFvgRetest(bars,side,lookback=80){
 const i=bars.length-1,b=bars[i],gaps=findFvgs(bars,lookback).filter(x=>x.side===(side==="BUY"?"BULL":"BEAR")&&x.index<i&&i-x.index<=48);
 for(let n=gaps.length-1;n>=0;n--){
  const gap=gaps[n];let invalid=false,previousTouch=false;
  for(let j=gap.index+1;j<i;j++){
   const x=bars[j],touch=x.low<=gap.high&&x.high>=gap.low;
   if(side==="BUY"?x.close<gap.low:x.close>gap.high)invalid=true;
   if(touch)previousTouch=true;
  }
  const touched=b.low<=gap.high&&b.high>=gap.low,range=Math.max(b.high-b.low,.000001);
  const closeLoc=side==="BUY"?(b.close-b.low)/range:(b.high-b.close)/range;
  const directional=side==="BUY"?b.close>b.open:b.close<b.open;
  const reclaimed=side==="BUY"?b.close>(gap.low+gap.high)/2:b.close<(gap.low+gap.high)/2;
  if(!invalid&&!previousTouch&&touched&&directional&&reclaimed&&closeLoc>=.60)return{...gap,touched:true,reaction:true,mid:(gap.low+gap.high)/2};
 }
 return null;
}
export function findLiquidityRetest(pivots,bars,side,atrValue){
 const i=bars.length-1,b=bars[i],levels=side==="BUY"?pivots.lows:pivots.highs;
 if(!Number.isFinite(atrValue)||atrValue<=0||levels.length<2)return null;
 const recent=levels.filter(x=>x.confirmedAt<i).slice(-32),tol=atrValue*.10;
 for(let a=recent.length-1;a>=1;a--){
  for(let z=a-1;z>=0;z--){
   const newer=recent[a],older=recent[z],level=(newer.price+older.price)/2;
   if(Math.abs(newer.price-older.price)>atrValue*.16)continue;
   let departed=false,invalid=false,previousReturn=false;
   for(let j=newer.confirmedAt+1;j<i;j++){
    const x=bars[j];
    if(side==="BUY"){
     if(x.high>=level+atrValue*.25)departed=true;
     if(x.close<level-tol)invalid=true;
     if(departed&&x.low<=level+tol)previousReturn=true;
    }else{
     if(x.low<=level-atrValue*.25)departed=true;
     if(x.close>level+tol)invalid=true;
     if(departed&&x.high>=level-tol)previousReturn=true;
    }
   }
   const touched=side==="BUY"?b.low<=level+tol&&b.high>=level-tol:b.high>=level-tol&&b.low<=level+tol;
   const range=Math.max(b.high-b.low,.000001);
   const closeLoc=side==="BUY"?(b.close-b.low)/range:(b.high-b.close)/range;
   const directional=side==="BUY"?b.close>b.open&&b.close>level:b.close<b.open&&b.close<level;
   if(!invalid&&!previousReturn&&departed&&touched&&directional&&closeLoc>=.60)
    return{side,price:level,olderPivot:older.index,newerPivot:newer.index,departure:true,retest:true,rejection:true};
  }
 }
 return null;
}
export function findBosRetest(bars,swing,side,atrValue,lookback=6){
 if(!swing||!Number.isFinite(atrValue)||atrValue<=0||bars.length<3)return null;
 const i=bars.length-1,b=bars[i],from=Math.max(0,i-lookback);let breakIndex=-1;
 for(let j=from;j<i;j++){
  const x=bars[j],body=Math.abs(x.close-x.open),range=Math.max(x.high-x.low,.000001);
  const directional=side==="BUY"?x.close>x.open:x.close<x.open;
  const beyond=side==="BUY"?x.close>=swing.price+atrValue*.10:x.close<=swing.price-atrValue*.10;
  const closeLoc=side==="BUY"?(x.close-x.low)/range:(x.high-x.close)/range;
  if(directional&&beyond&&body>=atrValue*.25&&closeLoc>=.65)breakIndex=j;
 }
 if(breakIndex<0)return null;
 for(let j=breakIndex+1;j<i;j++){
  if(side==="BUY"?bars[j].close<swing.price-atrValue*.05:bars[j].close>swing.price+atrValue*.05)return null;
 }
 const age=i-breakIndex;if(age<1||age>lookback)return null;
 const touched=side==="BUY"?b.low<=swing.price+atrValue*.12&&b.high>=swing.price-atrValue*.04:b.high>=swing.price-atrValue*.12&&b.low<=swing.price+atrValue*.04;
 const range=Math.max(b.high-b.low,.000001),closeLoc=side==="BUY"?(b.close-b.low)/range:(b.high-b.close)/range;
 const rejected=side==="BUY"?b.close>b.open&&b.close>=swing.price+atrValue*.02&&closeLoc>=.60:b.close<b.open&&b.close<=swing.price-atrValue*.02&&closeLoc>=.60;
 return touched&&rejected?{price:swing.price,breakIndex,retestIndex:i,retest:true,rejection:true,breakStrength:true,fresh:true}:null;
}
export function findLevelRetest(bars,pivots,side,atrValue){
 if(!Number.isFinite(atrValue)||atrValue<=0||bars.length<2)return null;
 const levels=(side==="BUY"?pivots.lows:pivots.highs).filter(x=>x.confirmedAt<bars.length-1).slice(-8),b=last(bars),range=Math.max(b.high-b.low,.000001),closeLoc=side==="BUY"?(b.close-b.low)/range:(b.high-b.close)/range;
 for(let n=levels.length-1;n>=0;n--){
  const level=levels[n].price,touched=side==="BUY"?b.low<=level+atrValue*.12&&b.high>=level-atrValue*.05:b.high>=level-atrValue*.12&&b.low<=level+atrValue*.05;
  const rejected=side==="BUY"?b.close>b.open&&b.close>level&&closeLoc>=.58:b.close<b.open&&b.close<level&&closeLoc>=.58;
  if(touched&&rejected)return{side,price:level,pivotIndex:levels[n].index,touched:true,rejection:true};
 }
 return null;
}
export function detectH1Trend(bars,pivots,atrValue){
 const highs=pivots.highs.filter(x=>x.confirmedAt<bars.length-1).slice(-2),lows=pivots.lows.filter(x=>x.confirmedAt<bars.length-1).slice(-2);
 if(highs.length<2||lows.length<2||!Number.isFinite(atrValue)||atrValue<=0)return{bias:"NEUTRAL",label:"ساختار نامشخص",reason:"برای تشخیص روند، دو سقف و دو کف تأییدشده لازم است."};
 const tol=atrValue*.08,hh=highs[1].price>highs[0].price+tol,lh=highs[1].price<highs[0].price-tol,hl=lows[1].price>lows[0].price+tol,ll=lows[1].price<lows[0].price-tol;
 if(hh&&hl)return{bias:"BUY",label:"صعودی",reason:"سقف بالاتر و کف بالاتر",highs,lows};
 if(lh&&ll)return{bias:"SELL",label:"نزولی",reason:"سقف پایین‌تر و کف پایین‌تر",highs,lows};
 return{bias:"NEUTRAL",label:"رنج/گذار",reason:"ساختار سقف و کف هنوز هم‌جهت نیست",highs,lows};
}
function poolNear(pivots,atrValue){const xs=pivots.slice(-12);for(let i=xs.length-1;i>=0;i--)for(let j=i-1;j>=0;j--)if(Math.abs(xs[i].price-xs[j].price)<=atrValue*.12)return{price:(xs[i].price+xs[j].price)/2,index:xs[i].index};return null}

export function ema(values,period){if(!Array.isArray(values)||values.length<period)return null;const k=2/(period+1);let value=values.slice(0,period).reduce((s,x)=>s+x,0)/period;for(let i=period;i<values.length;i++)value=values[i]*k+value*(1-k);return value}
export function findEmaPullback(bars,side,atrValue){
 if(!Number.isFinite(atrValue)||atrValue<=0||bars.length<55)return null;
 const closes=bars.map(x=>x.close),fast=ema(closes.slice(0,-1),20),slow=ema(closes.slice(0,-1),50),b=last(bars);
 if(!Number.isFinite(fast)||!Number.isFinite(slow))return null;
 const aligned=side==="BUY"?fast>slow:fast<slow;
 const touched=side==="BUY"?b.low<=fast+atrValue*.18&&b.low>=fast-atrValue*.45:b.high>=fast-atrValue*.18&&b.high<=fast+atrValue*.45;
 const reclaimed=side==="BUY"?b.close>fast&&b.close>b.open:b.close<fast&&b.close<b.open;
 const body=Math.abs(b.close-b.open),range=Math.max(b.high-b.low,.000001),closeLoc=side==="BUY"?(b.close-b.low)/range:(b.high-b.close)/range;
 if(!aligned||!touched||!reclaimed||body<atrValue*.12||closeLoc<.58)return null;
 return{side,ema20:fast,ema50:slow,touched:true,reclaimed:true,closeLoc};
}

function sideSetup(side,bars,h1,m5,pivots,h1p,m5p,v){
 const i=bars.length-1,b=bars[i],priorHigh=pivots.highs.filter(x=>x.confirmedAt<i),priorLow=pivots.lows.filter(x=>x.confirmedAt<i);
 const highs=priorHigh.slice(-12),lows=priorLow.slice(-12),pool=poolNear(side==="BUY"?lows:highs,v),swing=side==="BUY"?last(lows):last(highs);
 const recent=bars.slice(-4,-1),probe=bars.slice(-3),liq=pool?.price??swing?.price;
 // A valid sweep must happen on the latest CLOSED M15 candle and reclaim the level on that same close.
 // Older sweeps are not carried forward as fresh entry triggers.
 const sweepBar=Number.isFinite(liq)&&probe.some(x=>side==="BUY"?x.low<liq-v*.025&&x.close>liq:x.high>liq+v*.025&&x.close<liq)?last(probe.filter(x=>side==="BUY"?x.low<liq-v*.025&&x.close>liq:x.high>liq+v*.025&&x.close<liq)):null;
 const sweep=!!sweepBar&&sweepBar===b;
 const rejection=!!sweepBar&&(side==="BUY"?(sweepBar.close-sweepBar.low)/(sweepBar.high-sweepBar.low||1)>=.6:(sweepBar.high-sweepBar.close)/(sweepBar.high-sweepBar.low||1)>=.6);
 const h1High=last(h1p.highs.filter(x=>x.confirmedAt<h1.length-1)),h1Low=last(h1p.lows.filter(x=>x.confirmedAt<h1.length-1)),h1last=last(h1);
 const h1Aligned=side==="BUY"?!!h1High&&h1last.close>h1High.price:!!h1Low&&h1last.close<h1Low.price;
 const h1Opposed=side==="BUY"?!!h1Low&&h1last.close<h1Low.price:!!h1High&&h1last.close>h1High.price;
 const m5last=last(m5),m5High=last(m5p.highs.filter(x=>x.confirmedAt<m5.length-1)),m5Low=last(m5p.lows.filter(x=>x.confirmedAt<m5.length-1));
 const m5Aligned=side==="BUY"?!!m5High&&m5last.close>m5High.price:!!m5Low&&m5last.close<m5Low.price;
 const gap=findFvgRetest(bars,side,160);
 const emaPullback=findEmaPullback(bars,side,v);
 const liquidityRetest=findLiquidityRetest(pivots,bars,side,v);
 const fvg=!!gap,fvgRetest=!!gap;
 // Order block must precede a meaningful directional candle; arbitrary opposite candles are ignored.
 let ob=null;for(let j=i-1;j>=Math.max(1,i-7);j--){const x=bars[j],next=bars[j+1],opposite=side==="BUY"?x.close<x.open:x.close>x.open,follow=side==="BUY"?next.close>next.open&&next.close-next.open>=v*.35:next.close<next.open&&next.open-next.close>=v*.35;if(opposite&&follow){ob={low:x.low,high:x.high,index:j};break}}
 const obTouch=!!ob&&b.low<=ob.high+v*.12&&b.high>=ob.low-v*.12;
 const obRange=Math.max(b.high-b.low,.000001),obCloseLoc=side==="BUY"?(b.close-b.low)/obRange:(b.high-b.close)/obRange;
 const obDirectional=!!ob&&(side==="BUY"?b.close>b.open&&b.close>=ob.low:b.close<b.open&&b.close<=ob.high);
 const orderBlock=obTouch&&obDirectional&&obCloseLoc>=.55;
 const body=Math.abs(b.close-b.open),range=Math.max(b.high-b.low,.000001),closeLoc=side==="BUY"?(b.close-b.low)/range:(b.high-b.close)/range;
 const displacement=(side==="BUY"?b.close>b.open:b.close<b.open)&&body>=v*.5&&closeLoc>=.68;
 const bosRetest=!!findBosRetest(bars,swing,side,v);
 const levelRetest=!!findLevelRetest(bars,pivots,side,v);
 const score=Math.max(0,Math.min(100,(sweep?30:0)+(rejection?15:0)+(bosRetest?22:0)+(levelRetest?18:0)+(pool?5:0)+(fvgRetest?30:0)+(liquidityRetest?28:0)+(orderBlock?18:0)+(displacement?12:0)+(emaPullback?18:0)+(h1Aligned?5:0)+(m5Aligned?8:0)-(h1Opposed?5:0)));
 const reasons=[];if(!sweep&&!bosRetest&&!levelRetest)reasons.push("نیاز به Sweep، شکست‌وپولبک یا واکنش معتبر به سطح");if(sweep&&!rejection)reasons.push("هانت دیده شد اما برگشت کندل ضعیف است");if(!fvgRetest&&!orderBlock&&!displacement)reasons.push("تأیید حرکتی کافی نیست");if(fvgRetest)reasons.push("برگشت و واکنش معتبر به FVG تازه");if(emaPullback)reasons.push("پولبک رونددار به EMA20 با تأیید EMA50");if(liquidityRetest)reasons.push("بازگشت و رد قیمت از نقدینگی باقی‌مانده");if(levelRetest)reasons.push("واکنش و رد قیمت از سطح حمایت/مقاومت");if(!displacement)reasons.push("بدون کندل قدرتمند");if(h1Opposed)reasons.push("مخالف ساختار H1");if(!m5Aligned)reasons.push("تأیید M5 ناقص");if(!rejection&&sweep)reasons.push("بازگشت از نقدینگی ضعیف");
 return{side,score,sweep,rejection,bosRetest,levelRetest,emaPullback,equalLiquidity:!!pool,liquidityRetest,fvg,fvgRetest,orderBlock,displacement,h1Aligned,h1Opposed,m5Aligned,swing,ob,gap,blockers:reasons};
}
function nearest(items,price,side){const xs=items.map(x=>x.price).filter(x=>side==="BUY"?x>price:x<price);return xs.length?(side==="BUY"?Math.min(...xs):Math.max(...xs)):null}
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
 const h1Atr=atr(h1,cfg.atrPeriod),trend=detectH1Trend(h1,hp,h1Atr);
 const flow=input?.orderFlow,news=input?.newsImpact,candidates=["BUY","SELL"].map(s=>{const x=sideSetup(s,m15,h1,m5,p,hp,mp,volatility);x.trendAligned=trend.bias==="NEUTRAL"||trend.bias===s;x.trendConflict=trend.bias!=="NEUTRAL"&&trend.bias!==s;if(trend.bias===s)x.score=Math.min(100,x.score+4);if(news?.confirmed&&["BUY","SELL"].includes(news.bias)){x.newsAligned=news.bias===s;x.newsConflict=news.bias!==s;x.score=Math.max(0,Math.min(100,x.score+(x.newsAligned?5:-5)))}if(flow?.available){const sig=flow.signals||{},hint=s==="BUY"?(sig.bullishAbsorption||sig.bullishDivergence):(sig.bearishAbsorption||sig.bearishDivergence),aligned=flow.bias===s,conflict=flow.bias!=="NEUTRAL"&&!aligned&&!hint,bonus=(aligned?Math.min(4,flow.score):0)+(hint?Math.min(3,(sig.bullishAbsorption||sig.bearishAbsorption?2:0)+(sig.bullishDivergence||sig.bearishDivergence?2:0)):0),penalty=conflict?Math.min(5,flow.score):0;x.orderFlowAligned=aligned;x.orderFlowHint=!!hint;x.orderFlowConflict=conflict;x.orderFlowScore=bonus-penalty;x.score=Math.max(0,Math.min(100,x.score+bonus-penalty))}return x});
 const newsConfirmed=news?.confirmed===true&&["BUY","SELL"].includes(news.bias),directionConflict=newsConfirmed&&trend.bias!=="NEUTRAL"&&trend.bias!==news.bias;
 if(directionConflict)return wait("خبر تازه با واکنش تأییدشده خلاف روند ساختاری H1 است؛ تا روشن‌شدن جهت بازار ورود نمی‌دهیم.",{analysis:{trend,newsImpact:news,buyScore:candidates[0].score,sellScore:candidates[1].score,atr:volatility,orderFlow:flow??null,structure:{high:last(p.highs)?.price??null,low:last(p.lows)?.price??null},confluence:candidates}});
 const activeBias=trend.bias!=="NEUTRAL"?trend.bias:(newsConfirmed?news.bias:"NEUTRAL");
 const mode=String(options.setupMode||"COMBINED").toUpperCase();
 const eligible=candidates.filter(x=>{const reversalOverride=x.sweep&&x.rejection&&(x.displacement||x.levelRetest||x.liquidityRetest)&&x.m5Aligned;if(activeBias!=="NEUTRAL"&&x.side!==activeBias&&!reversalOverride)return false;const confirmation=x.fvgRetest||x.orderBlock||x.displacement||x.liquidityRetest||x.levelRetest;if(mode==="SWEEP")return x.sweep&&x.rejection&&confirmation;if(mode==="EMA_PULLBACK")return !!x.emaPullback&&(x.m5Aligned||x.displacement||x.orderBlock);if(mode==="FVG")return x.fvgRetest&&(x.displacement||x.orderBlock||x.sweep||x.bosRetest||x.liquidityRetest||x.m5Aligned);if(mode==="LIQUIDITY_RETEST")return x.liquidityRetest&&(x.displacement||x.orderBlock||x.sweep||x.m5Aligned);if(mode==="ORDER_BLOCK_RETEST")return x.orderBlock&&(x.displacement||x.sweep||x.bosRetest||x.fvgRetest||x.m5Aligned);if(mode==="BOS_RETEST")return x.bosRetest&&(x.displacement||x.fvgRetest||x.orderBlock||x.m5Aligned);if(mode==="LEVEL_RETEST")return x.levelRetest&&(x.displacement||x.fvgRetest||x.orderBlock||x.m5Aligned);return((x.sweep&&x.rejection)||x.bosRetest||x.liquidityRetest||x.orderBlock||x.levelRetest||x.emaPullback||x.fvgRetest)&&(confirmation||(x.emaPullback&&(x.m5Aligned||x.displacement||x.orderBlock))||(x.fvgRetest&&x.m5Aligned))});
 eligible.sort((a,b)=>b.score-a.score);const best=eligible[0],directionalCandidates=activeBias==="NEUTRAL"?candidates:candidates.filter(x=>x.side===activeBias),analysis={buyScore:candidates[0].score,sellScore:candidates[1].score,atr:volatility,trend,newsImpact:news??null,activeBias,orderFlow:flow??null,structure:{high:last(p.highs)?.price??null,low:last(p.lows)?.price??null},confluence:candidates};
 if(!best){const top=[...directionalCandidates].sort((a,b)=>b.score-a.score)[0]||[...candidates].sort((a,b)=>b.score-a.score)[0];return wait(top.blockers.length?"هنوز ستاپ کامل نیست: "+top.blockers.slice(0,3).join("، "):"هنوز ترکیب معتبر ورود شکل نگرفته است.",{analysis,candidate:top})}
 if(best.score<cfg.minConfidence)return wait("ستاپ اولیه دیده شد اما امتیاز تأیید کافی نیست: "+best.blockers.slice(0,3).join("، "),{analysis,candidate:best});
 const entry=bar.close,anchor=best.side==="BUY"?Math.min(best.swing?.price??bar.low,best.ob?.low??bar.low):Math.max(best.swing?.price??bar.high,best.ob?.high??bar.high);
 const stop=best.side==="BUY"?anchor-volatility*cfg.stopAtrBuffer:anchor+volatility*cfg.stopAtrBuffer,risk=Math.abs(entry-stop);
 if(!Number.isFinite(risk)||risk<=0||risk>volatility*cfg.maxStopAtr)return wait("حد ضرر ساختاری بیش از حد دور یا نامعتبر است.",{analysis,candidate:best});
 const riskUsd=risk*cfg.lotSize*cfg.contractSizeOz;
 if(Number.isFinite(cfg.maxRiskUsd)&&riskUsd>cfg.maxRiskUsd)return wait("ریسک این حد ضرر برای ۰.۰۱ لات حدود "+riskUsd.toFixed(2)+" دلار است و از سقف "+cfg.maxRiskUsd+" دلار بیشتر می‌شود؛ حد ضرر را تنگ نمی‌کنیم.",{analysis,candidate:best,riskUsd,maxRiskUsd:cfg.maxRiskUsd});
 const levels=best.side==="BUY"?p.highs:p.lows,target=nearest(levels,entry,best.side)??entry+(best.side==="BUY"?1:-1)*risk*2,rr=Math.abs(target-entry)/risk;
 if(rr<cfg.minRewardRisk)return wait("نقدینگی هدف نزدیک است و نسبت ریسک به بازده مناسب نیست.",{analysis,candidate:best});
 const half=volatility*cfg.entryZoneAtr,dir=best.side==="BUY"?1:-1;
 return{status:best.side,score:best.score,riskUsd,lotSize:cfg.lotSize,entry,entryZone:{low:entry-half,high:entry+half},stopLoss:stop,tp1:target,tp2:entry+dir*risk*2,tp3:entry+dir*risk*3,rewardRisk:rr,expiresAt:bar.time+15*60_000,candleTime:bar.time,trigger:best.liquidityRetest?"LIQUIDITY POOL RETEST + REJECTION":best.emaPullback?"EMA20 TREND PULLBACK":best.sweep?"LIQUIDITY SWEEP + RECLAIM":best.fvgRetest?"FVG RETEST + REJECTION":"BOS + RETEST",trend:trend.bias,newsBias:newsConfirmed?news.bias:"NEUTRAL",confluence:best,analysis,reason:"ستاپ اسمارت‌مانی به حد امتیاز رسیده است؛ قیمت و اسپرد بروکر را بررسی کن."}
}
export const SMART_MONEY_DEFAULTS=DEFAULTS;
