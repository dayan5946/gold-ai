import { analyzeSmartMoney } from "./smart-money-engine.mjs";

const $ = id => document.getElementById(id);
const panel = $("smV1Panel");
const statusEl = $("smV1Status");
const refresh = $("smV1Refresh");
const fmt = value => Number(value).toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});
const api = "https://biquote.io/api/XAUUSD/ohlc";

function timestamp(value) {
  if (value === undefined || value === null) return NaN;
  if (typeof value === "number" || /^\d+(\.\d+)?$/.test(String(value).trim())) {
    const n = Number(value); return n < 1e12 ? n * 1000 : n;
  }
  return new Date(value).getTime();
}
function normalize(payload, minutes) {
  const raw = Array.isArray(payload) ? payload : payload?.bars;
  if (!Array.isArray(raw)) throw new Error("ساختار پاسخ کندل‌ها معتبر نیست.");
  const step = minutes * 60_000;
  const bars = raw.filter(b => b && b.isOpen !== true).map(b => {
    const openTime = timestamp(b.openTime ?? b.time ?? b.timestamp);
    return {
      time: openTime + step,
      open: Number(b.open), high: Number(b.high),
      low: Number(b.low), close: Number(b.close)
    };
  }).filter(b => Number.isFinite(b.time) &&
    [b.open,b.high,b.low,b.close].every(Number.isFinite) &&
    b.high >= Math.max(b.open,b.close,b.low) &&
    b.low <= Math.min(b.open,b.close,b.high) &&
    b.time <= Date.now() + 60_000
  ).sort((a,b) => a.time-b.time);
  return bars;
}
async function getJson(url) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 12_000);
  try {
    const response = await fetch(url,{cache:"no-store",headers:{Accept:"application/json"},signal:controller.signal});
    if (!response.ok) throw new Error("API پاسخ HTTP "+response.status+" داد.");
    return await response.json();
  } catch (error) {
    if (error.name === "AbortError") throw new Error("مهلت دریافت داده تمام شد.");
    if (error instanceof TypeError) throw new Error("اتصال به فید برقرار نشد (شبکه یا CORS).");
    throw error;
  } finally { clearTimeout(timer); }
}
async function candles(tf, limit, minutes) {
  const data = await getJson(api+"?interval="+tf+"&limit="+limit);
  return normalize(data,minutes);
}
function dailyCounter() {
  const day = new Date().toLocaleDateString("en-CA");
  try {
    const saved = JSON.parse(localStorage.getItem("goldAiSmV1Daily") || "{}");
    return saved.day === day ? saved : {day,count:0};
  } catch { return {day,count:0}; }
}
function recordSignal(result) {
  if (!["BUY","SELL"].includes(result.status)) return;
  const state = dailyCounter();
  const key = "goldAiSmV1LastSignal";
  const last = localStorage.getItem(key);
  const identity = result.status + ":" + result.candleTime;
  if (last === identity) return;
  state.count += 1;
  localStorage.setItem("goldAiSmV1Daily",JSON.stringify(state));
  localStorage.setItem(key,identity);
}
function setValue(id,value) { $(id).textContent = value; }
function resetLevels() {
  ["smV1Entry","smV1SL","smV1TP1","smV1TP2","smV1TP3","smV1RR"].forEach(id=>setValue(id,"—"));
}
function render(result, source, spread) {
  const state = dailyCounter();
  setValue("smV1Count",state.count+" / 5");
  setValue("smV1Spread",fmt(spread));
  setValue("smV1Source",source);
  if (result.status === "WAIT") {
    setValue("smV1Signal","WAIT · فعلاً ورود نداریم");
    $("smV1Signal").className = "sm-v1-signal wait";
    setValue("smV1Score",result.candidate ? result.candidate.score+"/100" : "—");
    setValue("smV1Reason",result.reason || "ستاپ کامل نیست.");
    resetLevels();
    return;
  }
  recordSignal(result);
  const refreshed = dailyCounter();
  setValue("smV1Count",refreshed.count+" / 5");
  setValue("smV1Signal",result.status+" · ستاپ شناسایی شد");
  $("smV1Signal").className = "sm-v1-signal "+(result.status==="BUY"?"buy":"sell");
  setValue("smV1Score",result.score+"/100");
  setValue("smV1Entry",fmt(result.entryZone.low)+" – "+fmt(result.entryZone.high));
  setValue("smV1SL",fmt(result.stopLoss));
  setValue("smV1TP1",fmt(result.tp1));
  setValue("smV1TP2",fmt(result.tp2));
  setValue("smV1TP3",fmt(result.tp3));
  setValue("smV1RR",result.rewardRisk.toFixed(2)+"R");
  const c = result.confluence;
  const evidence = [
    c.sweep?"شکار نقدینگی":"بدون Sweep",
    c.retest?"پولبک":"بدون پولبک",
    c.fvg?"FVG":"بدون FVG",
    c.orderBlock?"Order Block":"بدون OB",
    c.displacement?"حرکت قدرتمند":"بدون Displacement",
    c.h1Opposed?"خلاف زمینه H1":c.h1Aligned?"همسو با H1":"H1 خنثی",
    c.m5Aligned?"تأیید M5":"بدون تأیید M5"
  ];
  setValue("smV1Reason",evidence.join(" · ")+" | "+result.trigger+" | اعتبار تا "+new Date(result.expiresAt).toLocaleTimeString("fa-IR"));
}
async function run() {
  refresh.disabled = true;
  statusEl.textContent = "در حال دریافت کندل‌های بسته‌شده M5 / M15 / H1…";
  statusEl.className = "sm-v1-status";
  try {
    const [m5,m15,h1,quote] = await Promise.all([
      candles("5m",120,5), candles("15m",120,15), candles("1h",80,60),
      getJson("https://biquote.io/api/XAUUSD?allowStale=false")
    ]);
    const bid = Number(quote.bid), ask = Number(quote.ask);
    const quoteTime = timestamp(quote.timestamp ?? quote.time);
    if (!Number.isFinite(bid)||!Number.isFinite(ask)||ask<=bid) throw new Error("قیمت Bid/Ask معتبر نیست.");
    if (!Number.isFinite(quoteTime)||Date.now()-quoteTime>300_000||quoteTime>Date.now()+60_000)
      throw new Error("قیمت لحظه‌ای قدیمی یا زمان آن نامعتبر است.");
    if (m15.length<40||h1.length<20||m5.length<12) throw new Error("تاریخچه کندل کافی نیست.");
    const spread = ask-bid;
    const result = analyzeSmartMoney({
      m5,m15,h1,spread,now:Date.now(),signalsToday:dailyCounter().count
    });
    render(result,"biquote XAUUSD",spread);
    const latest = new Date(m15.at(-1).time).toLocaleTimeString("fa-IR");
    statusEl.textContent = "فید دریافت شد · آخرین کندل بسته‌شده M15: "+latest+" · به‌روزرسانی "+new Date().toLocaleTimeString("fa-IR");
    statusEl.className = "sm-v1-status good";
  } catch (error) {
    setValue("smV1Signal","WAIT · داده معتبر در دسترس نیست");
    $("smV1Signal").className = "sm-v1-signal wait";
    setValue("smV1Reason",error.message || "خطای نامشخص");
    setValue("smV1Score","—");
    resetLevels();
    statusEl.textContent = "تحلیل متوقف شد؛ تا دریافت داده تازه سیگنال صادر نمی‌شود.";
    statusEl.className = "sm-v1-status bad";
  } finally { refresh.disabled = false; }
}
refresh.addEventListener("click",run);
run();
setInterval(run,60_000);
