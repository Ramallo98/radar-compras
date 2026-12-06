"""Independent forward return experiment, no authority over the main wallet."""
import math
from online_ai import features, context_features, dot
HORIZONS=(60,240,1440)
INITIAL=10000.
def update(a,q,now,config):
    if not q or not -2<=now-q["ts"]<=30:return
    state=a.setdefault("return_lab",{"models":{},"wallet":{"cash":INITIAL,"btc":0.,"basis":0.,"closed":0,"wins":0,"realized":0.,"peak":INITIAL,"drawdown":0.},"started":now})
    buy=q["ask"]*1.0005;sell=q["bid"]*.9995
    x=features(a,q) if a.get("coverage",0)>=2 and 0<=now-(a.get("signal_end") or 0)<120 else None
    if x is not None:x=x+context_features(a,now)
    forecasts={}
    for h in HORIZONS:
        m=state["models"].setdefault(str(h),{"w":[0.]*22,"n":0,"abs_error":0.,"zero_error":0.,"sq_error":0.,"pending":[],"last":0,"missed":0})
        pending=[]
        for p in m["pending"]:
            if now<p["due"]:pending.append(p);continue
            if now-p["due"]>180:m["missed"]+=1;continue
            y=sell/p["entry"]-1
            err=p["prediction"]-y
            m["n"]+=1;m["abs_error"]+=abs(err);m["zero_error"]+=abs(y);m["sq_error"]+=err*err
            error=max(-.05,min(.05,dot(m["w"],p["x"])-y))
            for i,v in enumerate(p["x"]):m["w"][i]-=.015*(error*v+.01*m["w"][i])
        m["pending"]=pending
        if x is None:continue
        pred=max(-.2,min(.2,dot(m["w"],x)))
        # Non-overlapping observations within each horizon.
        if now-m["last"]>=h*60:
            m["pending"].append({"due":now+h*60,"entry":buy,"x":x,"prediction":pred})
            m["last"]=now
        n=m["n"];mae=m["abs_error"]/n if n else None
        baseline=m["zero_error"]/n if n else None
        forecasts[str(h)]={"expected":pred,"error":mae,"baseline":baseline,"evaluated":n,"missed":m["missed"],"ready":n>=30 and mae<baseline if n else False}
    state["forecasts"]=forecasts
    w=state["wallet"]
    # Equal-sized, contemporaneous buy-and-hold benchmark for the experimental wallet.
    if "benchmark" not in state:
        amount=min(config["size"],INITIAL*.05)
        if config["enabled"] and amount>=1:state["benchmark"]={"cash":INITIAL-amount,"btc":amount/buy,"amount":amount}
    b=state.get("benchmark")
    if b: b["equity"]=b["cash"]+b["btc"]*sell
    choices=[(f["expected"]-f["error"],h,f) for h,f in forecasts.items() if f["ready"] and f["error"] is not None]
    best=max(choices,default=None)
    w["decision"]="hold" if w["btc"] else "wait"
    w["reason"]="Esperando evidencia prospectiva suficiente" if not best else "Rentabilidad estimada frente al error histórico"
    if config["enabled"]:
        if w["btc"]:
            ret=w["btc"]*sell/w["basis"]-1
            f=forecasts.get(w.get("horizon"),{})
            if ret<=-config["stop"]/100 or ret>=config["target"]/100 or (f.get("ready") and f["expected"]+f["error"]<0):
                proceeds=w["btc"]*sell;profit=proceeds-w["basis"]
                w.update(cash=w["cash"]+proceeds,btc=0.,basis=0.,closed=w["closed"]+1,wins=w["wins"]+int(profit>0),realized=w["realized"]+profit,decision="sell",reason="Salida por riesgo, objetivo o previsión desfavorable")
        elif best and best[0]>0 and (q["ask"]-q["bid"])/q["mid"]<=.001:
            amount=min(w["cash"],config["size"],INITIAL*.05,INITIAL*.001/max(config["stop"]/100,.005))
            if amount>=1:
                w.update(cash=w["cash"]-amount,btc=amount/buy,basis=amount,horizon=best[1],decision="buy",reason="Retorno previsto superior al error histórico")
    else:w["reason"]="DEMO pausada"
    w["equity"]=w["cash"]+w["btc"]*sell
    w["peak"]=max(w["peak"],w["equity"]);w["drawdown"]=max(w["drawdown"],1-w["equity"]/w["peak"])
    state["updated"]=now
