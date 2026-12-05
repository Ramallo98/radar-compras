"""Bounded forward audit of historical model snapshots; no trading decisions."""
import math

def update(a,quote,now):
    if not quote or not -2<=now-quote["ts"]<=30: return
    if a.get("forward_audit_fee_mode")!="zero":
        a["forward_audit_previous"]=a.pop("forward_audit",{})
        a["forward_audit_fee_mode"]="zero"
    state=a.setdefault("forward_audit",{"pending":{},"results":{},"seen":{}})
    bid,ask=quote["bid"],quote["ask"]
    a["liquidity"]={"spread_pct":100*(ask-bid)/quote["mid"],"bid_depth_eur":sum(p*q for p,q in quote["bids"] if p>=bid*.995),"ask_depth_eur":sum(p*q for p,q in quote["asks"] if p<=ask*1.005),"observed":now}
    move=a.get("move1"); vol=a.get("volatility_1m")
    a["market_alert"]="Movimiento brusco" if isinstance(move,(int,float)) and abs(move)>=max(.005,4*(vol or 0)) else "Sin salto detectado" if move is not None else "Datos insuficientes"
    for key,p in list(state["pending"].items()):
        if now<p["due"]: continue
        r=state["results"].setdefault(key,{"count":0,"correct":0,"brier_sum":0.,"missed":0,"positive":0})
        if now-p["due"]<=120:
            ret=bid*(1-.0005)/(p["ask"]*(1+.0005))-1
            y=int(ret>0); r["count"]+=1; r["positive"]+=y
            r["correct"]+=int((p["score"]>=.5)==bool(y)); r["brier_sum"]+=(p["score"]-y)**2
            r["last_return"]=ret
        else: r["missed"]+=1
        del state["pending"][key]
    for key,m in (a.get("research") or {}).get("models",{}).items():
        if key not in ("5","60","1440") or (a.get("research") or {}).get("cost")!=.002: continue
        end=m.get("end"); score=m.get("score")
        if not isinstance(end,(int,float)) or not isinstance(score,(int,float)) or not math.isfinite(score) or not 0<=score<=1: continue
        if key in state["pending"] or state["seen"].get(key)==end: continue
        # Only record fresh forecasts; never reconstruct an entry in the past.
        if not 0<=now-end<=120: continue
        state["pending"][key]={"score":score,"ask":ask,"due":now+int(key)*60}
        state["seen"][key]=end
