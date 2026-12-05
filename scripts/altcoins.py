"""Independent public crypto observation and hypothetical strategies, no orders."""
import json, math, time, urllib.request, concurrent.futures
ASSETS=("ETH","SOL","XRP")
VENUES=("Binance","Kraken","Coinbase")
COST=.0038
def fetch(asset,venue):
    pair=asset+"EUR"
    if venue=="Binance": url="https://data-api.binance.vision/api/v3/klines?interval=1m&limit=65&symbol="+pair
    elif venue=="Kraken": url="https://api.kraken.com/0/public/OHLC?interval=1&pair="+pair
    else: url="https://api.exchange.coinbase.com/products/"+asset+"-EUR/candles?granularity=60"
    try:
        with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarMarket/1.0"}),timeout=5) as r: d=json.load(r)
        if venue=="Kraken": d=next(v for k,v in d["result"].items() if k!="last")
        out={}
        for x in d:
            t=int(x[0])//(1000 if venue=="Binance" else 1)+60
            p=float(x[4]); v=float(x[6] if venue=="Kraken" else x[5])
            count=int(x[8] if venue=="Binance" else x[7]) if venue!="Coinbase" else None
            buy=float(x[9]) if venue=="Binance" else None
            if t%60 or t>time.time() or not math.isfinite(p) or p<=0 or not math.isfinite(v) or v<0 or (count is not None and count<0) or (buy is not None and (not math.isfinite(buy) or not 0<=buy<=v)): continue
            out[t]=(p,v,count,buy)
        return out
    except Exception: return {}
def summarize(rows,now):
    ends=(now//60*60,now//60*60-60)
    end=max(ends,key=lambda t:(sum(t in v for v in rows.values()),t))
    valid={k:v for k,v in rows.items() if end in v}
    if not valid: return {"end":end,"coverage":0,"signal":"wait"}
    points=[v[end] for v in valid.values()]
    prices=sorted(p[0] for p in points); mid=(prices[(len(prices)-1)//2]+prices[len(prices)//2])/2
    moves=[v[end][0]/v[end-300][0]-1 for v in valid.values() if all(end-i*60 in v for i in range(6))]
    directed=[p for p in points if p[3] is not None]; counted=[p for p in points if p[2] is not None]
    vol=sum(p[1] for p in directed); buy=sum(p[3] for p in directed)
    ratio=buy/vol if vol>0 else None
    up=sum(m>.0003 for m in moves); down=sum(m<-.0003 for m in moves)
    signal="buy" if len(moves)>=2 and up>=2 and up>len(moves)/2 and ratio is not None and ratio>=.55 else "sell" if len(moves)>=2 and down>=2 and down>len(moves)/2 and ratio is not None and ratio<=.45 else "wait"
    return {"end":end,"coverage":len(valid),"venues":list(valid),"price":mid,"volume":sum(p[1] for p in points),"trades":sum(p[2] for p in counted) if counted else None,"count_coverage":len(counted),"buy":buy if directed else None,"sell":vol-buy if directed else None,"direction_coverage":len(directed),"signal":signal}
def experiment(old,m,enabled,allow_entry=True):
    p=dict(old or {"cash":10000.,"units":0.,"basis":0.,"realized":0.,"closed":0,"wins":0,"last":0})
    if m.get("coverage",0)<2 or m["end"]<=p["last"]: return p
    price=m["price"]; p["last"]=m["end"]
    if enabled and p["units"]>0:
        value=p["units"]*price*(1-COST/2)
        if value<=p["basis"]*.98 or value>=p["basis"]*1.04 or m["signal"]=="sell":
            gain=value-p["basis"];p["cash"]+=value;p["realized"]+=gain;p["closed"]+=1;p["wins"]+=int(gain>0);p.update(units=0.,basis=0.)
    elif enabled and allow_entry and m["signal"]=="buy":
        amount=min(500.,p["cash"])
        if amount>=1: p["cash"]-=amount;p["basis"]=amount;p["units"]=amount*(1-COST/2)/price
    p["equity"]=p["cash"]+p["units"]*price*(1-COST/2)
    return p
def update(a,now):
    old=a.get("altcoins") or {}
    if now-old.get("attempted",0)<300:return
    jobs=[(asset,venue) for asset in ASSETS for venue in VENUES]
    with concurrent.futures.ThreadPoolExecutor(max_workers=9) as pool:
        result=list(pool.map(lambda x:fetch(*x),jobs))
    raw=dict(zip(jobs,result)); now=int(time.time())
    markets={asset:summarize({v:raw[asset,v] for v in VENUES},now) for asset in ASSETS}
    wallets={asset:experiment(old.get("wallets",{}).get(asset),m,(a.get("config_applied") or {}).get("enabled",False)) for asset,m in markets.items()}
    from active_ai import update_models,score,permit
    state=update_models(old.get("ai"),now)
    ai_wallets={}
    for asset,m in markets.items():
        model=state.get("models",{}).get(asset)
        prob=score(model,raw[asset,"Binance"],m["end"],now) if m.get("coverage",0)>=2 else None
        allowed=permit(model,prob)
        m["ai"]={"score":prob,"allowed":allowed,"trained":model.get("trained") if model else None,"test":model.get("test") if model else None,"precision":model.get("precision") if model else None,"status":"entry_allowed" if allowed else "entry_blocked" if prob is not None else "waiting_model_or_data"}
        ai_wallets[asset]=experiment(old.get("ai_wallets",{}).get(asset),m,(a.get("config_applied") or {}).get("enabled",False),allowed)
    a["altcoins"]={"attempted":now,"markets":markets,"wallets":wallets,"ai_wallets":ai_wallets,"ai":state,"mode":"ai_demo_comparison","cost":COST}
