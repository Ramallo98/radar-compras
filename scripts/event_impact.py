"""Forward event reaction audit. Association, not causal inference.
Uses existing EUR observations, no new data requests or orders."""
import hashlib, math
ASSETS=("BTC","ETH","SOL","XRP")
HORIZONS=(15,60,240)
def update(a,now):
    state=a.setdefault("event_impact",{"events":[],"seen":{},"stats":{}})
    prices={}
    if isinstance(a.get("price"),(int,float)) and a["price"]>0 and math.isfinite(a["price"]) and 0<=now-a.get("updated",0)<=120:
        prices["BTC"]=(a["price"],a["updated"])
    for asset,m in (a.get("altcoins") or {}).get("markets",{}).items():
        if asset in ASSETS and m.get("coverage",0)>=2 and isinstance(m.get("price"),(int,float)) and math.isfinite(m["price"]) and m["price"]>0 and 0<=now-m.get("end",0)<=420:
            prices[asset]=(m["price"],m["end"])
    events=state["events"]
    state["seen"]={k:v for k,v in state["seen"].items() if now-v<7*86400}
    for e in events:
        for asset,start in e["initial"].items():
            for h in HORIZONS:
                key=asset+"_"+str(h)
                if key in e["results"]:continue
                due=start["time"]+h*60
                if now<due:continue
                p=prices.get(asset)
                if p and due<=p[1]<=due+420:
                    r=p[0]/start["price"]-1
                    e["results"][key]={"return":r,"time":p[1]}
                    for tag in e["tags"]:
                        group=state["stats"].setdefault(tag+"_"+key,{"n":0,"up":0,"sum":0.})
                        group["n"]+=1;group["up"]+=int(r>0);group["sum"]+=r
                elif now>due+420:e["results"][key]={"missing":True}
    for n in (a.get("market_context") or {}).get("events",[]):
        if not 0<=now-n["timestamp"]<=3600:continue
        key=hashlib.sha256(n["url"].encode()).hexdigest()[:24]
        if key in state["seen"] or not prices:continue
        state["seen"][key]=now
        events.append({"id":key,"title":n["title"][:240],"url":n["url"],"published":n["timestamp"],"observed":now,"tags":n["tags"],"initial":{k:{"price":p,"time":t} for k,(p,t) in prices.items() if t>=n["timestamp"]},"results":{}})
    state["events"]=events[-40:]
