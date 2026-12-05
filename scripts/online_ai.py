"""Online directional prediction, evaluated only on later fresh book quotes."""
import math
HORIZONS=(3,5,15)
def sigmoid(z):return 1/(1+math.exp(-max(-30,min(30,z))))
def dot(w,x):return sum(a*b for a,b in zip(w,x))
def features(a,q):
    f=a.get("global_flow") or {}
    ratio=a.get("binance_buy_ratio"); move=a.get("move1"); vol=a.get("volatility_1m")
    if any(not isinstance(v,(float,int)) or not math.isfinite(v) for v in (ratio,move,vol)):return None
    depth=lambda rows,limit,side:sum(p*n for p,n in rows if (p>=limit if side=="bid" else p<=limit))
    b=depth(q["bids"],q["bid"]*.995,"bid");s=depth(q["asks"],q["ask"]*1.005,"ask")
    if b+s<=0:return None
    clip=lambda n:max(-3.,min(3.,n))
    flow=(f.get("buy_btc"),f.get("sell_btc"))
    combined=(flow[0]-flow[1])/sum(flow) if f.get("end")==a.get("signal_end") and all(isinstance(v,(int,float)) and math.isfinite(v) and v>=0 for v in flow) and sum(flow)>0 else 0.
    return [1.,clip((ratio-.5)*4),clip(move*200),clip(vol*100),clip((b-s)/(b+s)),clip(combined),clip((a.get("up",0)-a.get("down",0))/max(1,a.get("coverage",0))),clip((q["ask"]-q["bid"])/q["mid"]*100)]
def update(a,q,now):
    state=a.setdefault("online_ai",{})
    if not q or not -2<=now-q["ts"]<=30:return {}
    buy=q["ask"]*1.0005*1.0009;sell=q["bid"]*.9995*.9991
    x=features(a,q) if a.get("coverage",0)>=2 and 0<=now-(a.get("signal_end") or 0)<120 else None
    forecasts={}
    for h in HORIZONS:
        m=state.setdefault(str(h),{"w":[0.]*8,"n":0,"wins":0,"brier":0.,"pending":[],"last":0,"missed":0,"positive":0})
        pending=[]
        for p in m["pending"]:
            if now<p["due"]:pending.append(p);continue
            if now-p["due"]>90:m["missed"]+=1;continue
            y=int(sell>p["entry"]);m["n"]+=1;m["positive"]+=y
            m["wins"]+=int((p["prob"]>=.5)==bool(y));m["brier"]+=(p["prob"]-y)**2
            # Score recorded before outcome; update only after maturity.
            error=sigmoid(dot(m["w"],p["x"]))-y
            for i,v in enumerate(p["x"]):m["w"][i]-=.04*(error*v+(.005*m["w"][i] if i else 0))
        m["pending"]=pending
        if x is None:continue
        prob=sigmoid(dot(m["w"],x))
        if now//60>m["last"]:
            m["pending"].append({"due":now+h*60,"entry":buy,"x":x,"prob":prob})
            m["last"]=now//60
        forecasts[str(h)]={"prob":prob,"evaluated":m["n"],"accuracy":m["wins"]/m["n"] if m["n"] else None,"baseline":max(m["positive"],m["n"]-m["positive"])/m["n"] if m["n"] else None,"brier":m["brier"]/m["n"] if m["n"] else None,"missed":m["missed"]}
    return forecasts
