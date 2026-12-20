"""Causal 180-day backtest for the BTC trendline/liquidity engine.
Uses the same public candle loader as btc_backtest.py. Signals are evaluated only
after a closed M15 candle; entries occur at the next M15 open. This is a spot
benchmark simulation and short trades are hypothetical, not executable spot orders.
"""
import json, math
import pandas as pd
from btc_backtest import candles, indicators

DAYS=180
def confirmed_pivots(df, kind, left=3, right=3):
    vals=df.low.to_numpy() if kind=="low" else df.high.to_numpy()
    out=[]
    for p in range(left, len(df)-right):
        window=vals[p-left:p+right+1]
        v=vals[p]
        if kind=="low" and v==window.min() and (window==v).sum()==1:
            out.append((p+right,p,float(v)))
        if kind=="high" and v==window.max() and (window==v).sum()==1:
            out.append((p+right,p,float(v)))
    return out

def line_at(pivs, i, atr):
    avail=[p for p in pivs if p[0]<=i]
    if len(avail)<2:return None
    a,z=avail[-2],avail[-1]
    dx=z[1]-a[1]
    if dx<3:return None
    slope=(z[2]-a[2])/dx
    project=z[2]+slope*(i-z[1])
    if not math.isfinite(project) or abs(slope)>atr*.7:return None
    tol=max(atr*.22,project*.0002)
    touches=sum(abs(p[2]-(z[2]+slope*(p[1]-z[1])))<=tol*1.6 for p in avail)
    return {"price":project,"tol":tol,"touches":touches}

def stats(trades):
    if not trades:return {"trades":0,"win_rate_pct":None,"profit_factor":None,"net_R":0,"avg_R":None,"max_drawdown_pct":0}
    wins=[t for t in trades if t["net_R"]>0]; gp=sum(t["net_R"] for t in trades if t["net_R"]>0); gl=-sum(t["net_R"] for t in trades if t["net_R"]<0)
    eq=peak=100.0; dd=0
    for t in trades:
        eq*=1+0.01*t["net_R"]; peak=max(peak,eq); dd=max(dd,(peak-eq)/peak*100)
    return {"trades":len(trades),"wins":len(wins),"losses":len(trades)-len(wins),"win_rate_pct":round(100*len(wins)/len(trades),2),"profit_factor":round(gp/gl,3) if gl else None,"net_R":round(sum(t["net_R"] for t in trades),3),"avg_R":round(sum(t["net_R"] for t in trades)/len(trades),4),"max_drawdown_pct":round(dd,2)}

def main():
    raw={tf:candles(tf) for tf in ("5m","15m","1h")}
    m5=indicators(raw["5m"]); m=indicators(raw["15m"]); h=indicators(raw["1h"])
    m=m.copy(); m5=m5.copy(); h=h.copy()
    m["known"]=m.close_time
    m5["known"]=m5.close_time; h["known"]=h.close_time
    m=pd.merge_asof(m.sort_values("known"),m5[["known","ema20","ema50"]].sort_values("known"),on="known",direction="backward",suffixes=("","_m5"))
    m=pd.merge_asof(m.sort_values("known"),h[["known","ema20","ema50","close","high","low"]].rename(columns={"ema20":"h1_ema20","ema50":"h1_ema50","close":"h1_close","high":"h1_high","low":"h1_low"}).sort_values("known"),on="known",direction="backward")
    # Confirmed pivots are available only after three right-hand candles have closed.
    lows=confirmed_pivots(m,"low"); highs=confirmed_pivots(m,"high")
    hlows=confirmed_pivots(h,"low"); hhighs=confirmed_pivots(h,"high")
    trades=[]; i=80
    fee_side=.001; slip_side=.0002; rr=2.0
    while i<len(m)-2:
        x=m.iloc[i]; prev=m.iloc[max(0,i-10):i]
        atr=float(x.atr)
        if not math.isfinite(atr) or atr<=0 or pd.isna(x.h1_ema20) or pd.isna(x.ema20_m5):i+=1;continue
        up=line_at(lows,i,atr); down=line_at(highs,i,atr)
        # Map latest completed H1 row to its index for causal swing structure.
        hidx=int(h.known.searchsorted(x.close_time,side="right")-1)
        if hidx<10:i+=1;continue
        hlow=[p for p in hlows if p[0]<=hidx]; hhigh=[p for p in hhighs if p[0]<=hidx]
        h1bull=len(hlow)>=2 and len(hhigh)>=2 and hlow[-1][2]>hlow[-2][2] and hhigh[-1][2]>hhigh[-2][2]
        h1bear=len(hlow)>=2 and len(hhigh)>=2 and hlow[-1][2]<hlow[-2][2] and hhigh[-1][2]<hhigh[-2][2]
        bull=x.ema20>x.ema50 and x.ema20_m5>x.ema50_m5 and x.h1_ema20>x.h1_ema50
        bear=x.ema20<x.ema50 and x.ema20_m5<x.ema50_m5 and x.h1_ema20<x.h1_ema50
        lo=float(prev.low.min()); hi=float(prev.high.max())
        sweep_down=x.low<lo and x.close>lo; sweep_up=x.high>hi and x.close<hi
        rng=float(x.high-x.low); body=abs(float(x.close-x.open))
        bull_rej=x.close>x.open and rng>0 and (x.close-x.low)/rng>=.70 and body/rng>=.35
        bear_rej=x.close<x.open and rng>0 and (x.high-x.close)/rng>=.70 and body/rng>=.35
        volbase=float(m.volume.iloc[i-20:i].mean()); volok=volbase>0 and x.volume>=volbase*1.15
        candleok=rng<=atr*1.8
        near_up=up is not None and x.low<=up["price"]+up["tol"] and x.close>=up["price"]
        near_dn=down is not None and x.high>=down["price"]-down["tol"] and x.close<=down["price"]
        buy=bool(up and near_up and up["touches"]>=3 and bull and h1bull and sweep_down and bull_rej and volok and candleok)
        sell=bool(down and near_dn and down["touches"]>=3 and bear and h1bear and sweep_up and bear_rej and volok and candleok)
        if not (buy or sell):i+=1;continue
        side="BUY" if buy else "SELL"; sign=1 if buy else -1
        entry=float(m.iloc[i+1].open)
        line=up if buy else down
        stop=min(float(x.low)-atr*.25,line["price"]-atr*.35) if buy else max(float(x.high)+atr*.25,line["price"]+atr*.35)
        dist=abs(entry-stop)
        if not math.isfinite(dist) or dist<=0 or dist>atr*4:i+=1;continue
        target=entry+sign*dist*rr
        exitp=float(m.iloc[-1].close); reason="END"; exit_i=len(m)-1
        for j in range(i+1,len(m)):
            z=m.iloc[j]
            hit_sl=(z.low<=stop if buy else z.high>=stop)
            hit_tp=(z.high>=target if buy else z.low<=target)
            if hit_sl and hit_tp:exitp=stop;reason="SL_same_bar_conservative";exit_i=j;break
            if hit_sl:exitp=stop;reason="SL";exit_i=j;break
            if hit_tp:exitp=target;reason="TP";exit_i=j;break
        gross=sign*(exitp-entry)/dist
        costs=2*(fee_side+slip_side)*entry/dist
        net=gross-costs
        trades.append({"side":side,"entry_time":m.iloc[i+1].time.isoformat(),"entry":entry,"stop":stop,"target":target,"exit":exitp,"exit_reason":reason,"net_R":round(net,4)})
        i=max(i+1,exit_i+1)
    split=int(len(trades)*.7)
    report={"strategy":"BTC trendline + liquidity + M5/M15/H1 confluence (causal pivots)","symbol":"BTCUSDT spot benchmark; hypothetical shorts","period_days":DAYS,"data":{"M5":len(raw["5m"]),"M15":len(raw["15m"]),"H1":len(raw["1h"]),"start":raw["15m"].time.iloc[0].isoformat(),"end":raw["15m"].time.iloc[-1].isoformat()},"assumptions":{"entry":"next M15 open after signal candle close","stop":"beyond signal candle and trendline by 0.25/0.35 ATR","target":"2R","fee_per_side_pct":fee_side*100,"slippage_per_side_pct":slip_side*100,"risk_per_trade_pct":1,"same_bar_SL_TP":"SL first (conservative)","volume":"exchange-specific BTC spot volume"},"all":stats(trades),"chronological_train_first_70pct":stats(trades[:split]),"chronological_holdout_last_30pct":stats(trades[split:]),"trade_log":trades,"warnings":["This tests a Python causal approximation of the browser engine, not the browser JavaScript runtime byte-for-byte.","Historical candles are Binance when available; Coinbase fallback is a different venue.","Hypothetical short trades are not directly executable on spot without margin/derivatives.","No funding, broker CFD spread, latency or live execution simulation; costs are assumptions.","Small samples and regime changes can make metrics unstable. Not a profitability guarantee."]}
    with open("btc-trendline-backtest.json","w") as f:json.dump(report,f,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k!="trade_log"},indent=2))
if __name__=="__main__":main()
