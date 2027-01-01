import test from "node:test";
import assert from "node:assert/strict";
import { assessGoldNewsImpact } from "../src/news-impact-engine.mjs";

const start=1_800_000_000_000;
const bars=Array.from({length:18},(_,i)=>({
 time:start+i*300_000,open:2000+i*.25,high:2001+i*.25,low:1999+i*.25,close:2000+i*.25
}));
const eventTime=bars[8].time+1;
const feed={status:"ok",generatedAt:bars.at(-1).time+1000,items:[{
 id:"verified-1",title:"Federal Reserve monetary policy announcement",
 source:"Federal Reserve · Monetary Policy",url:"https://www.federalreserve.gov/",publishedAt:eventTime,verifiedSource:true
}]};

test("confirms bullish gold reaction only after enough post-news candles",()=>{
 const result=assessGoldNewsImpact(feed,bars,bars.at(-1).time+1000);
 assert.equal(result.confirmed,true);
 assert.equal(result.bias,"BUY");
});
test("does not infer direction from a headline before price reaction",()=>{
 const result=assessGoldNewsImpact(feed,bars.slice(0,11),bars[10].time+1000);
 assert.equal(result.confirmed,false);
 assert.equal(result.state,"WAITING_FOR_REACTION");
});
test("ignores unverified headlines",()=>{
 const unverified={...feed,items:feed.items.map(x=>({...x,verifiedSource:false}))};
 const result=assessGoldNewsImpact(unverified,bars,bars.at(-1).time+1000);
 assert.equal(result.confirmed,false);
 assert.equal(result.state,"NO_RECENT_NEWS");
});
test("ignores stale news feeds",()=>{
 const stale={...feed,generatedAt:bars.at(-1).time-30*60_000};
 const result=assessGoldNewsImpact(stale,bars,bars.at(-1).time+1000);
 assert.equal(result.state,"NEWS_FEED_STALE");
});
