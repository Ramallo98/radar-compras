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
def update(a,q,now,context=False):
    key="context_ai" if context else "online_ai"
    if a.get(key) and a.get(key+"_fee_mode")!="zero":
        a[key+"_previous_fee_summary"]={h:{k:v for k,v in m.items() if k not in ("pending","w")} for h,m in a[key].items()}
        a[key]={}
    a[key+"_fee_mode"]="zero"
    state=a.setdefault(key,{})
    if not q or not -2<=now-q["ts"]<=30:return {}
    buy=q["ask"]*1.0005;sell=q["bid"]*.9995
    x=features(a,q) if a.get("coverage",0)>=2 and 0<=now-(a.get("signal_end") or 0)<120 else None
    if context and x is not None: x=x+context_features(a,now)
    forecasts={}
    for h in HORIZONS:
        m=state.setdefault(str(h),{"w":[0.]*(22 if context else 8),"n":0,"wins":0,"brier":0.,"pending":[],"last":0,"missed":0,"positive":0})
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

def context_features(a,now):
    c=a.get("market_context") or {}
    out=[]
    def add(key,field,age,scale,offset=0):
        obj=c.get(key) or {};v=obj.get(field);ts=obj.get("timestamp",0)
        ok=isinstance(v,(int,float)) and math.isfinite(v) and 0<=now-ts<=age
        if key=="etf":ok=ok and 0<=now-obj.get("session",0)<=7*86400
        out.extend([max(-3.,min(3.,(v-offset)*scale)) if ok else 0.,float(ok)])
    add("fear","value",172800,.04,50)
    add("funding","rate",900,1000)
    add("interest","change",900,100)
    add("etf","usd",25200,1e-9)
    add("liquidations","usd",420,1e-6)
    # Large output values are not identified whale sales.
    transfers=c.get("transfers") or {}
    ok=0<=now-transfers.get("timestamp",0)<=420
    out.extend([min(3.,sum(x["btc"] for x in transfers.get("items",[]))/1000) if ok else 0.,float(ok)])
    macro=c.get("macro") or {}
    ok=0<=now-macro.get("timestamp",0)<=7200
    out.extend([float(any(0<=now-x["timestamp"]<=3600 for x in macro.get("items",[]))) if ok else 0.,float(ok)])
    return out

def capitulation(a,now):
    move=a.get("move1"); vol=a.get("volatility_1m");flow=a.get("binance_buy_ratio")
    if a.get("coverage",0)<2 or not 0<=now-(a.get("signal_end") or 0)<120 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in (move,vol,flow)):return {"status":"insufficient","timestamp":now}
    possible=move<=-max(.005,3*vol) and flow<=.35 and a.get("down",0)>=2
    return {"status":"possible" if possible else "not_detected","timestamp":now,"move":move,"buy_ratio":flow}
