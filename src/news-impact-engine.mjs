export function assessGoldNewsImpact(feed,bars,now=Date.now(),options={}){
 const neutral={confirmed:false,bias:"NEUTRAL",state:"NO_RECENT_NEWS",title:"خبر اثرگذار تازه‌ای دریافت نشده",source:null,publishedAt:null,moveUsd:null};
 if(!feed||!Array.isArray(feed.items)||feed.status==="error"||!Number.isFinite(feed.generatedAt)||now-feed.generatedAt>20*60_000||now<feed.generatedAt)return{...neutral,state:"NEWS_FEED_STALE",title:"فید اخبار تازه نیست"};
 const recent=feed.items.filter(x=>x?.verifiedSource===true&&typeof x.title==="string"&&typeof x.url==="string"&&Number.isFinite(x.publishedAt)&&x.publishedAt<=now+60_000&&now-x.publishedAt<=120*60_000).sort((a,b)=>b.publishedAt-a.publishedAt);
 if(!recent.length)return neutral;
 const event=recent[0],after=bars.filter(x=>x.time>=event.publishedAt&&x.time<=now),before=bars.filter(x=>x.time<event.publishedAt&&x.time<=now);
 if(after.length<3||!before.length)return{...neutral,state:"WAITING_FOR_REACTION",title:event.title,source:event.source,publishedAt:event.publishedAt,url:event.url};
 const pre=before.at(-1),post=after.at(-1),window=bars.filter(x=>x.time<=event.publishedAt).slice(-15);
 if(window.length<8)return{...neutral,state:"WAITING_FOR_BASELINE",title:event.title,source:event.source,publishedAt:event.publishedAt,url:event.url};
 let tr=0,count=0;
 for(let i=1;i<window.length;i++){const x=window[i],p=window[i-1];tr+=Math.max(x.high-x.low,Math.abs(x.high-p.close),Math.abs(x.low-p.close));count++}
 const atr=count?tr/count:0,move=post.close-pre.close,threshold=Math.max(Number(options.minMoveUsd)||.2,atr*(Number(options.atrMultiplier)||.6));
 if(Math.abs(move)<threshold)return{...neutral,state:"REACTION_NOT_CONFIRMED",title:event.title,source:event.source,publishedAt:event.publishedAt,url:event.url,moveUsd:+move.toFixed(2),thresholdUsd:+threshold.toFixed(2)};
 const bias=move>0?"BUY":"SELL";
 return{confirmed:true,bias,state:bias==="BUY"?"GOLD_REACTION_BULLISH":"GOLD_REACTION_BEARISH",title:event.title,source:event.source,publishedAt:event.publishedAt,url:event.url,moveUsd:+move.toFixed(2),thresholdUsd:+threshold.toFixed(2),method:"Observed XAUUSD M5 move after verified official release; headline wording alone is not used to infer direction."};
}
