import io, json, time, math, os, zipfile, calendar
from datetime import datetime, timezone, timedelta
from pathlib import PurePosixPath
import requests
import pandas as pd

BASE="https://api.binance.com/api/v3"
ARCHIVE="https://data.binance.vision/data/spot"
SYMBOL="BTCUSDT"
DAYS=180
# Use complete UTC days only: this avoids silently including an unfinished current daily archive.
NOW=datetime.now(timezone.utc)
END_DT=NOW.replace(hour=0,minute=0,second=0,microsecond=0)
START_DT=END_DT-timedelta(days=DAYS)
START=int(START_DT.timestamp()*1000)
END=int(END_DT.timestamp()*1000)
COLS=["time","open","high","low","close","volume","close_time","qv","trades","tbv","tqv","ignore"]

def _frame(rows):
    df=pd.DataFrame(rows,columns=COLS)
    if df.empty: return df
    for c in ["open","high","low","close","volume"]: df[c]=pd.to_numeric(df[c])
    df["time"]=pd.to_datetime(pd.to_numeric(df["time"]),unit="ms",utc=True)
    df["close_time"]=pd.to_numeric(df["close_time"])
    df=df.drop_duplicates("time").sort_values("time")
    return df[(df.close_time<END)&(df.time>=pd.Timestamp(START_DT))].reset_index(drop=True)

def _archive_zip(path):
    url=ARCHIVE+path
    r=requests.get(url,timeout=45)
    if r.status_code==404: return []
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names=[n for n in z.namelist() if n.lower().endswith(".csv")]
        if not names: return []
        return pd.read_csv(z.open(names[0]),header=None).values.tolist()

def _archive_candles(interval):
    rows=[]
    # Completed months use compact monthly archives.
    month=datetime(START_DT.year,START_DT.month,1,tzinfo=timezone.utc)
    while month<END_DT:
        next_month=(month.replace(day=28)+timedelta(days=4)).replace(day=1)
        if next_month<=END_DT.replace(day=1):
            tag=month.strftime("%Y-%m")
            rows.extend(_archive_zip(f"/monthly/klines/{SYMBOL}/{interval}/{SYMBOL}-{interval}-{tag}.zip"))
        else:
            day=max(month,START_DT.replace(hour=0,minute=0,second=0,microsecond=0))
            while day<END_DT:
                tag=day.strftime("%Y-%m-%d")
                daily=_archive_zip(f"/daily/klines/{SYMBOL}/{interval}/{SYMBOL}-{interval}-{tag}.zip")
                if not daily: raise RuntimeError(f"Binance archive for {interval} on {tag} is not available yet; no complete backtest can be reported.")
                rows.extend(daily)
                day+=timedelta(days=1)
        month=next_month
    return _frame(rows)

def candles(interval):
    # Prefer the official API. Some hosted regions receive HTTP 451; fall back to Binance's
    # official public historical-data archive rather than inventing or substituting prices.
    out=[]; cursor=START
    try:
        while cursor<END:
            r=requests.get(BASE+"/klines",params={"symbol":SYMBOL,"interval":interval,"startTime":cursor,"endTime":END,"limit":1000},timeout=30)
            if r.status_code in (418,429,451): raise RuntimeError(f"API access restricted ({r.status_code})")
            r.raise_for_status()
            batch=r.json()
            if not batch: break
            out.extend(batch)
            nxt=int(batch[-1][0])+1
            if nxt<=cursor: raise RuntimeError("API pagination stalled")
            cursor=nxt
            if len(batch)<1000: break
            time.sleep(.10)
        df=_frame(out)
        if len(df)>0: return df
    except Exception as e:
        print(f"REST API unavailable for {interval}: {e}; trying official data archive.")
    try:
        df=_archive_candles(interval)
        if not df.empty:
            return df
    except Exception as e:
        print(f"Official Binance archive unavailable for {interval}: {e}; trying Coinbase public BTC-USD candles.")
    print(f"Using Coinbase public BTC-USD candles for {interval}; this is a different spot venue.")
    return _coinbase_candles(interval)

def _coinbase_candles(interval):
    # Coinbase Exchange public candle endpoint: max 300 candles per request.
    seconds={"5m":300,"15m":900,"1h":3600}[interval]
    url="https://api.exchange.coinbase.com/products/BTC-USD/candles"
    start=int(START_DT.timestamp())
    end=int(END_DT.timestamp())
    out=[]
    cursor=start
    session=requests.Session()
    session.headers.update({"User-Agent":"GOLD-AI-historical-backtest/1.0","Accept":"application/json"})
    while cursor<end:
        nxt=min(end,cursor+seconds*300)
        params={"granularity":seconds,"start":datetime.fromtimestamp(cursor,timezone.utc).isoformat(),"end":datetime.fromtimestamp(nxt,timezone.utc).isoformat()}
        response=session.get(url,params=params,timeout=30)
        response.raise_for_status()
        batch=response.json()
        if not isinstance(batch,list): raise RuntimeError("Coinbase returned an unexpected candle response.")
        # Coinbase rows: [time, low, high, open, close, volume], newest first.
        for row in batch:
            if len(row)<6: continue
            ts=int(row[0])*1000
            if START<=ts<END:
                out.append([ts,row[3],row[2],row[1],row[4],row[5],ts+seconds*1000-1,0,0,0,0,0])
        cursor=nxt
        time.sleep(.12)
    df=_frame(out)
    if df.empty: raise RuntimeError(f"No historical {interval} candles returned by Binance archives or Coinbase.")
    return df

def indicators(df):
    c=df.close
    df=df.copy()
    df["ema20"]=c.ewm(span=20,adjust=False).mean()
    df["ema50"]=c.ewm(span=50,adjust=False).mean()
    d=c.diff(); gain=d.clip(lower=0); loss=-d.clip(upper=0)
    ag=gain.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    al=loss.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    df["rsi"]=100-100/(1+ag/al.replace(0,float("nan")))
    pc=c.shift()
    tr=pd.concat([df.high-df.low,(df.high-pc).abs(),(df.low-pc).abs()],axis=1).max(axis=1)
    df["atr"]=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    e12=c.ewm(span=12,adjust=False).mean(); e26=c.ewm(span=26,adjust=False).mean()
    ml=e12-e26; df["macd"]=ml; df["macd_signal"]=ml.ewm(span=9,adjust=False).mean()
    up=df.high.diff(); down=-df.low.diff()
    plus=pd.Series([max(x,0) if x>y else 0 for x,y in zip(up.fillna(0),down.fillna(0))],index=df.index)
    minus=pd.Series([max(y,0) if y>x else 0 for x,y in zip(up.fillna(0),down.fillna(0))],index=df.index)
    atr_sm=tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    pdi=100*plus.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/atr_sm
    mdi=100*minus.ewm(alpha=1/14,adjust=False,min_periods=14).mean()/atr_sm
    dx=100*(pdi-mdi).abs()/(pdi+mdi).replace(0,float("nan"))
    df["adx"]=dx.ewm(alpha=1/14,adjust=False,min_periods=14).mean()
    return df

def simulate(b, start_i, end_i, cfg, risk_pct=1.0, fee_pct=0.10, slip_pct=0.02):
    trades=[]; equity=100.0; peak=100.0; maxdd=0.0; i=max(start_i,60)
    risk=risk_pct/100; fee=fee_pct/100; slip=slip_pct/100
    while i<min(end_i-2,len(b)-2):
        x=b.iloc[i]; look=int(cfg["breakout"])
        p=b.iloc[max(0,i-look):i]
        aligned_buy=(x.m5_ema20>x.m5_ema50 and x.ema20>x.ema50 and x.h1_ema20>x.h1_ema50)
        aligned_sell=(x.m5_ema20<x.m5_ema50 and x.ema20<x.ema50 and x.h1_ema20<x.h1_ema50)
        buy=(aligned_buy and x.h1_adx>=cfg["adx"] and x.close>x.ema20 and cfg["rsi_buy"][0]<=x.rsi<=cfg["rsi_buy"][1] and x.macd>x.macd_signal and x.close>p.high.max())
        sell=(aligned_sell and x.h1_adx>=cfg["adx"] and x.close<x.ema20 and cfg["rsi_sell"][0]<=x.rsi<=cfg["rsi_sell"][1] and x.macd<x.macd_signal and x.close<p.low.min())
        if not (buy or sell): i+=1; continue
        side="BUY" if buy else "SELL"; sign=1 if buy else -1
        ent=b.iloc[i+1]; entry=float(ent.open); dist=float(x.atr)*cfg["stop_atr"]
        if not math.isfinite(dist) or dist<=0 or entry<=0: i+=1; continue
        stop=entry-sign*dist; target=entry+sign*dist*cfg["rr"]
        exitp=entry; reason="END"; exit_i=min(end_i-1,len(b)-1)
        for j in range(i+1, min(end_i,len(b))):
            z=b.iloc[j]
            hit_sl=(z.low<=stop if buy else z.high>=stop)
            hit_tp=(z.high>=target if buy else z.low<=target)
            if hit_sl and hit_tp: exitp=stop; reason="SL_same_bar_conservative"; exit_i=j; break
            if hit_sl: exitp=stop; reason="SL"; exit_i=j; break
            if hit_tp: exitp=target; reason="TP"; exit_i=j; break
        if reason=="END": exitp=float(b.iloc[exit_i].close)
        gross_r=sign*(exitp-entry)/dist
        cost_r=2*(fee+slip)*entry/dist
        net_r=gross_r-cost_r
        net_pct=net_r*risk*100
        equity*=1+net_pct/100; peak=max(peak,equity); maxdd=max(maxdd,(peak-equity)/peak*100)
        trades.append({"side":side,"entry_time":ent.time.isoformat(),"entry":entry,"exit":exitp,"exit_reason":reason,"net_R":net_r,"net_pct":net_pct,"equity":equity})
        i=max(i+1,exit_i+1)
    wins=[t for t in trades if t["net_R"]>0]
    gp=sum(t["net_pct"] for t in trades if t["net_pct"]>0)
    gl=-sum(t["net_pct"] for t in trades if t["net_pct"]<0)
    longs=[t for t in trades if t["side"]=="BUY"]; shorts=[t for t in trades if t["side"]=="SELL"]
    return {"trades":len(trades),"wins":len(wins),"win_rate_pct":100*len(wins)/len(trades) if trades else None,
      "return_pct":equity-100,"profit_factor":gp/gl if gl else (None if gp==0 else "Infinity"),
      "max_drawdown_pct":maxdd,"avg_net_R":sum(t["net_R"] for t in trades)/len(trades) if trades else None,
      "longs":{"trades":len(longs),"wins":sum(t["net_R"]>0 for t in longs)},
      "shorts":{"trades":len(shorts),"wins":sum(t["net_R"]>0 for t in shorts)},"trade_log":trades}

def main():
    raw={tf:candles(tf) for tf in ["5m","15m","1h"]}
    d={tf:indicators(v) for tf,v in raw.items()}
    a,b,h=d["5m"],d["15m"],d["1h"]
    b=b.copy(); a=a.copy(); h=h.copy()
    b["decision_ms"]=b.close_time
    a["known_ms"]=a.close_time; h["known_ms"]=h.close_time
    b=pd.merge_asof(b.sort_values("decision_ms"),a[["known_ms","ema20","ema50"]].sort_values("known_ms"),left_on="decision_ms",right_on="known_ms",direction="backward",suffixes=("","_m5"))
    b=pd.merge_asof(b.sort_values("decision_ms"),h[["known_ms","ema20","ema50","adx"]].sort_values("known_ms"),left_on="decision_ms",right_on="known_ms",direction="backward",suffixes=("","_h1"))
    b=b.rename(columns={"ema20_m5":"m5_ema20","ema50_m5":"m5_ema50","ema20_h1":"h1_ema20","ema50_h1":"h1_ema50","adx_h1":"h1_adx"})
    b=b.dropna(subset=["ema20","ema50","rsi","atr","macd","macd_signal","m5_ema20","m5_ema50","h1_ema20","h1_ema50","h1_adx"]).reset_index(drop=True)
    split=int(len(b)*0.60)
    if split<1000 or len(b)-split<500: raise RuntimeError("Not enough candles for a reliable chronological train/test split.")
    # Small, pre-declared grid. Only the first 60% is used to select parameters.
    grid=[]
    for adx in [18,22,26]:
      for breakout in [5,8,12]:
       for stop_atr in [1.5,2.0]:
        for rr in [1.5,2.0,2.5]:
         grid.append({"adx":adx,"breakout":breakout,"stop_atr":stop_atr,"rr":rr,"rsi_buy":(52,70),"rsi_sell":(30,48)})
    candidates=[]
    for cfg in grid:
        r=simulate(b,60,split,cfg)
        pf=r["profit_factor"]
        # Rank on training expectancy adjusted for variability and drawdown, not win rate.
        if r["trades"]<20 or r["avg_net_R"] is None or (isinstance(pf,(int,float)) and pf<=1):
            score=-1e9
        else:
            vals=[t["net_R"] for t in r["trade_log"]]
            sd=float(pd.Series(vals).std(ddof=1)) if len(vals)>1 else 0
            stability=(r["avg_net_R"]/(sd+0.25))*math.sqrt(min(r["trades"],100))
            score=stability-0.025*r["max_drawdown_pct"]
        candidates.append({"config":cfg,"train":{k:v for k,v in r.items() if k!="trade_log"},"score":score})
    candidates.sort(key=lambda z:z["score"],reverse=True)
    viable=[c for c in candidates if c["score"]>-1e8]
    baseline={"adx":18,"breakout":5,"stop_atr":1.5,"rr":2.0,"rsi_buy":(52,70),"rsi_sell":(30,48)}
    selected=viable[0]["config"] if viable else baseline
    # Freeze selected parameters and evaluate the untouched final 40% exactly once.
    oos=simulate(b,split,len(b),selected)
    baseline_oos=simulate(b,split,len(b),baseline)
    train_selected=simulate(b,60,split,selected)
    def clean_cfg(c):
        return {k:(list(v) if isinstance(v,tuple) else v) for k,v in c.items()}
    result={
      "symbol":"BTC spot benchmark (Binance BTCUSDT when available; Coinbase BTC-USD fallback)",
      "period_days":DAYS,"data_start_utc":raw["15m"].time.iloc[0].isoformat(),"data_end_utc":raw["15m"].time.iloc[-1].isoformat(),
      "candles":{"M5":len(raw["5m"]),"M15":len(raw["15m"]),"H1":len(raw["1h"])},
      "method":"Chronological 60% training / 40% untouched out-of-sample test. Grid parameters selected on training only.",
      "grid_candidates":len(grid),"viable_training_candidates":len(viable),"selected_parameters":clean_cfg(selected),
      "train_metrics":train_selected and {k:v for k,v in train_selected.items() if k!="trade_log"},
      "out_of_sample_metrics":{k:v for k,v in oos.items() if k!="trade_log"},
      "out_of_sample_baseline_metrics":{k:v for k,v in baseline_oos.items() if k!="trade_log"},
      "settings":{"risk_per_trade_pct":1.0,"fee_per_side_pct":0.10,"slippage_per_side_pct":0.02},
      "train_trade_log":train_selected["trade_log"],"out_of_sample_trade_log":oos["trade_log"],
      "caveats":[
       "Parameters were selected using only the first 60% of the chronological sample; the final 40% was not used for tuning.",
       "This is one holdout split, not a walk-forward rolling test; further validation across market regimes is required.",
       "M15 OHLC cannot resolve intrabar ordering; stop loss is assumed first if stop and target are both touched.",
       "If Binance REST and archives are unavailable, Coinbase BTC-USD spot candles are used; this is not IC Markets CFD pricing.",
       "Fees and slippage are assumptions; spread, funding, latency, market impact and CFD execution are excluded.",
       "Historical results do not guarantee future performance. Do not enable live trading based on this report alone."
      ]
    }
    with open("btc-walkforward-result.json","w") as f: json.dump(result,f,indent=2)
    print(json.dumps({k:v for k,v in result.items() if "trade_log" not in k},indent=2))

if __name__=="__main__": main()
