(()=>{'use strict';
const $=id=>document.getElementById(id);
let card=document.getElementById('btcTrendlineEngine');
if(!card){
 const root=document.querySelector('main.wrap')||document.body;
 card=document.createElement('article');card.className='card wide';card.id='btcTrendlineEngine';
 card.innerHTML='<h2 class="section-title">موتور خط روند، روند و نقدینگی</h2><p class="muted" id="tlDataSource">در حال اتصال به منابع کندل…</p><div class="metrics"><div class="metric"><b id="tlBias">در انتظار داده</b><span>جهت خط روند M15</span></div><div class="metric"><b id="tlLine">—</b><span>قیمت فعلی خط روند</span></div><div class="metric"><b id="tlTouches">—</b><span>تعداد برخورد معتبر</span></div><div class="metric"><b id="tlLiquidity">—</b><span>وضعیت نقدینگی</span></div><div class="metric"><b id="tlTrend">—</b><span>تأیید روند M15 / H1</span></div><div class="metric"><b id="tlScore">—</b><span>امتیاز کیفیت از ۱۰۰</span></div><div class="metric"><b id="tlSignal">WAIT</b><span>خروجی موتور خط روند</span></div><div class="metric"><b id="tlEntry">—</b><span>ورود مرجع / حدضرر</span></div></div><p class="muted" id="tlReason">برای صدور سیگنال، پولبک به خط روند، کندل برگشتی، هم‌جهتی روند و جمع‌آوری نقدینگی بررسی می‌شود.</p><p class="muted">این موتور مستقل است؛ سیگنال آن تا زمان بک‌تست اختصاصی و اعتبارسنجی خارج از نمونه، صرفاً آزمایشی است و سفارش خودکار ثبت نمی‌کند.</p>';
 root.querySelector('footer.foot')?.before(card);if(!card.isConnected)root.append(card);
}
if(!document.getElementById('tlDataSource')){const p=document.createElement('p');p.className='muted';p.id='tlDataSource';p.textContent='در حال اتصال به منابع کندل…';card.querySelector('h2')?.after(p)}
const fmt=n=>Number.isFinite(n)?n.toLocaleString('en-US',{maximumFractionDigits:2}):'—';
async function get(tf,n){
 const errors=[];
 const step=tf==='15m'?900:3600;
 const sources=[
  {name:'Binance',url:'https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval='+tf+'&limit='+n,parse:a=>a.slice(0,-1).map(x=>({time:+x[0],o:+x[1],h:+x[2],l:+x[3],c:+x[4],v:+x[5],ct:+x[6]}))},
  {name:'Binance Vision',url:'https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval='+tf+'&limit='+n,parse:a=>a.slice(0,-1).map(x=>({time:+x[0],o:+x[1],h:+x[2],l:+x[3],c:+x[4],v:+x[5],ct:+x[6]}))},
  {name:'Coinbase',url:'https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity='+step,parse:a=>a.map(x=>({time:+x[0]*1000,o:+x[3],h:+x[2],l:+x[1],c:+x[4],v:+x[5],ct:(+x[0]+step)*1000})).filter(x=>x.ct<Date.now()).sort((a,b)=>a.time-b.time).slice(-n)}
 ];
 for(const source of sources){
  try{
   const r=await fetch(source.url,{cache:'no-store'});
   if(!r.ok)throw Error(source.name+' HTTP '+r.status);
   const a=await r.json();
   if(!Array.isArray(a))throw Error(source.name+' پاسخ نامعتبر');
   const b=source.parse(a).filter(x=>[x.time,x.o,x.h,x.l,x.c,x.ct].every(Number.isFinite)&&x.o>0&&x.h>=x.l&&x.c>0);
   if(b.length>=80){set('tlDataSource','منبع داده: '+source.name+' · '+tf);return b}
   throw Error(source.name+' کندل کافی نداد ('+b.length+')');
  }catch(e){errors.push(e.message)}
 }
 throw Error(errors.join(' | '));
}
function ema(a,p){let v=null,s=[],o=[];for(const x of a){if(v===null){s.push(x);if(s.length===p){v=s.reduce((x,y)=>x+y,0)/p;o.push(v)}else o.push(null)}else{v=x*2/(p+1)+v*(1-2/(p+1));o.push(v)}}return o}
function atr(b){let a=b.map((x,i)=>Math.max(x.h-x.l,Math.abs(x.h-(b[i-1]?.c??x.o)),Math.abs(x.l-(b[i-1]?.c??x.o))));return a.slice(-14).reduce((x,y)=>x+y,0)/14}
function pivots(b,type){const out=[];for(let i=3;i<b.length-3;i++){const v=b[i][type],left=b.slice(i-3,i),right=b.slice(i+1,i+4);if(type==='l'?left.every(x=>v<=x.l)&&right.every(x=>v<=x.l):left.every(x=>v>=x.h)&&right.every(x=>v>=x.h))out.push({i,v})}return out}
function lineFrom(p,type,now,atrv){if(p.length<2)return null;const a=p[p.length-2],z=p[p.length-1],dx=z.i-a.i;if(dx<3)return null;const slope=(z.v-a.v)/dx,project=z.v+slope*(now-z.i);if(!Number.isFinite(project)||Math.abs(slope)>atrv*.7)return null;const tolerance=Math.max(atrv*.22,project*.0002);let touches=0;for(const q of p){const val=z.v+slope*(q.i-z.i);if(Math.abs(q.v-val)<=tolerance*1.6)touches++}return {a,z,slope,project,tolerance,touches}}
function set(id,v){const e=$(id);if(e)e.textContent=v}
async function analyze(){
 try{
  const [m,h]=await Promise.all([get('15m',240),get('1h',220)]);
  const last=m.length-1,x=m[last],prev=m[last-1],atrv=atr(m);
  if(!Number.isFinite(atrv)||atrv<=0||!x||Date.now()-x.ct>35*60*1000)throw Error('کندل M15 تازه یا معتبر نیست');
  const ml=pivots(m,'l'),mh=pivots(m,'h');
  const up=ml.length>=2&&ml.at(-1).v>ml.at(-2).v?lineFrom(ml,'l',last,atrv):null;
  const down=mh.length>=2&&mh.at(-1).v<mh.at(-2).v?lineFrom(mh,'h',last,atrv):null;
  const em=m.map(z=>z.c),eh=h.map(z=>z.c),m20=ema(em,20),m50=ema(em,50),h20=ema(eh,20),h50=ema(eh,50);
  const bull=m20[last]>m50[last]&&h20.at(-1)>h50.at(-1),bear=m20[last]<m50[last]&&h20.at(-1)<h50.at(-1);
  const hl=pivots(h,'l'),hh=pivots(h,'h');
  const h1Bull=hl.length>=2&&hh.length>=2&&hl.at(-1).v>hl.at(-2).v&&hh.at(-1).v>hh.at(-2).v;
  const h1Bear=hl.length>=2&&hh.length>=2&&hl.at(-1).v<hl.at(-2).v&&hh.at(-1).v<hh.at(-2).v;
  const prior=m.slice(-11,-1),low=Math.min(...prior.map(z=>z.l)),high=Math.max(...prior.map(z=>z.h));
  const sweepDown=x.l<low&&x.c>low,sweepUp=x.h>high&&x.c<high;
  const range=x.h-x.l,body=Math.abs(x.c-x.o);
  const bullReject=x.c>x.o&&range>0&&(x.c-x.l)/range>=.70&&body/range>=.35;
  const bearReject=x.c<x.o&&range>0&&(x.h-x.c)/range>=.70&&body/range>=.35;
  const volBase=m.slice(-21,-1).reduce((a,z)=>a+(z.v||0),0)/20;
  const volOK=volBase>0&&x.v>=volBase*1.15;
  const candleOK=range<=atrv*1.8;
  let side='WAIT',ln=up||down,liquidity='بدون جاروب معتبر',score=0,why='شرایط کامل نیست؛ منتظر بمان.';
  if(up)set('tlBias','خط حمایت صعودی');else if(down)set('tlBias','خط مقاومت نزولی');else set('tlBias','خط معتبر تشکیل نشد');
  const near=!!ln&&((x.l<=ln.project+ln.tolerance&&x.c>=ln.project)||(x.h>=ln.project-ln.tolerance&&x.c<=ln.project));
  if(sweepDown)liquidity='جاروب نقدینگی زیر کف اخیر';else if(sweepUp)liquidity='جاروب نقدینگی بالای سقف اخیر';
  const buyParts={line:!!up&&near,touches:!!up&&up.touches>=3,ema:bull,h1:h1Bull,sweep:sweepDown,reject:bullReject,volume:volOK,candle:candleOK};
  const sellParts={line:!!down&&near,touches:!!down&&down.touches>=3,ema:bear,h1:h1Bear,sweep:sweepUp,reject:bearReject,volume:volOK,candle:candleOK};
  const points=p=>Object.entries(p).reduce((s,[k,v])=>s+(v?({line:20,touches:10,ema:15,h1:15,sweep:20,reject:10,volume:5,candle:5}[k]):0),0);
  const buyScore=points(buyParts),sellScore=points(sellParts);
  score=Math.max(buyScore,sellScore);
  if(buyScore>=90&&Object.values(buyParts).every(Boolean)){side='BUY';why='خط حمایت و حداقل ۳ برخورد + EMA هم‌جهت + ساختار صعودی H1 + جاروب کف + کندل برگشتی + حجم تأییدی.'}
  else if(sellScore>=90&&Object.values(sellParts).every(Boolean)){side='SELL';why='خط مقاومت و حداقل ۳ برخورد + EMA هم‌جهت + ساختار نزولی H1 + جاروب سقف + کندل برگشتی + حجم تأییدی.'}
  else{
   const p=buyScore>=sellScore?buyParts:sellParts;
   const missing=[];
   if(!p.line)missing.push('پولبک به خط روند');
   if(!p.touches)missing.push('حداقل ۳ برخورد معتبر');
   if(!p.ema)missing.push('هم‌جهتی EMA در M15 و H1');
   if(!p.h1)missing.push('ساختار سوئینگ H1');
   if(!p.sweep)missing.push('جاروب نقدینگی');
   if(!p.reject)missing.push('کندل برگشتی قوی');
   if(!p.volume)missing.push('حجم بالاتر از میانگین');
   if(!p.candle)missing.push('کندل غیرعادی بزرگ');
   why='WAIT؛ تأییدهای ناقص: '+missing.join('، ')+'.';
  }
  const sideLine=side==='BUY'?up:side==='SELL'?down:null;
  const entry=side==='WAIT'?NaN:x.c;
  const sl=side==='BUY'?Math.min(x.l-atrv*.25,sideLine.project-atrv*.35):side==='SELL'?Math.max(x.h+atrv*.25,sideLine.project+atrv*.35):NaN;
  const risk=Number.isFinite(sl)?Math.abs(entry-sl):NaN;
  set('tlLine',ln?fmt(ln.project):'—');
  set('tlTouches',ln?String(ln.touches):'—');
  set('tlLiquidity',liquidity);
  set('tlTrend',bull?'EMA صعودی · M15/H1':bear?'EMA نزولی · M15/H1':'EMA ناهم‌جهت / خنثی');
  set('tlScore',score+'/100');
  set('tlSignal',side==='WAIT'?'WAIT':side+' · فیلتر سخت‌گیرانه');
  set('tlEntry',Number.isFinite(entry)&&Number.isFinite(risk)&&risk>0?fmt(entry)+' / SL '+fmt(sl)+' / TP 2R '+fmt(side==='BUY'?entry+2*risk:entry-2*risk):'—');
  set('tlDataSource','داده: '+($('tlDataSource')?.textContent||'منبع زنده')+' · کندل بسته M15');
  set('tlReason',why+' حجم: '+(volOK?'تأیید':'تأیید نشد')+'؛ ساختار H1: '+(h1Bull?'صعودی':h1Bear?'نزولی':'نامشخص')+'. آخرین کندل بسته: '+new Date(x.time).toLocaleString('fa-IR')+'. امتیاز شروط است، نه احتمال برد.');
 }catch(e){
  set('tlBias','داده ناموجود');set('tlLine','—');set('tlTouches','—');set('tlLiquidity','داده دریافت نشد');set('tlTrend','—');set('tlScore','—');set('tlSignal','WAIT');set('tlEntry','—');set('tlDataSource','خطای داده: '+e.message);set('tlReason','تحلیل انجام نشد؛ تا رفع خطا سیگنال صادر نکن.');
 }
}
analyze();setInterval(analyze,60000);
})();