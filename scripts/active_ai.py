"""Small logistic learner trained on closed contiguous Binance EUR candles.
Experimental DEMO filter only; no external AI or private credentials."""
import math, time, json, urllib.request
from research_ai import features,predict
COST=.002
def train(rows,now):
    rows=sorted({int(r[0]):r for r in rows if int(r[6])+1<=now*1000}.values(),key=lambda r:int(r[0]))
    c=[float(r[4]) for r in rows]; o=[float(r[1]) for r in rows]
    if len(c)<500 or any(not math.isfinite(x) or x<=0 for x in c+o): raise ValueError("insufficient history")
    if any(int(b[0])-int(a[0])!=300000 for a,b in zip(rows,rows[1:])): raise ValueError("history gap")
    # 5-minute bars, 15-minute prediction, non-overlapping labels and split.
    cut=int(len(c)*.75); h=3
    def samples(start,end):
        return [(features(c,i),int(c[i+h]/o[i+1]*(1-COST)>1)) for i in range(start,end-h,h)]
    tr,te=samples(12,cut),samples(cut,len(c))
    if len(te)<30 or len(set(y for _,y in tr))<2: raise ValueError("insufficient classes")
    w=[0.]*6
    for _ in range(60):
        g=[0.]*6
        for x,y in tr:
            e=predict(w,x)-y
            for j,v in enumerate([1.]+x):g[j]+=e*v
        for j in range(6):w[j]-=.15*(g[j]/len(tr)+(.02*w[j] if j else 0))
    scores=[(predict(w,x),y) for x,y in te]
    baseline=sum(y for _,y in te)/len(te)
    selected=[y for p,y in scores if p>=.55]
    return {"cost":COST,"weights":w,"trained":now,"samples":len(tr),"test":len(te),"test_positive":baseline,"brier":sum((p-y)**2 for p,y in scores)/len(te),"baseline_brier":sum((sum(y for _,y in tr)/len(tr)-y)**2 for _,y in te)/len(te),"selected":len(selected),"precision":sum(selected)/len(selected) if selected else None}
def score(model,minute_rows,end,now):
    if not model or model.get("cost")!=COST or not 0<=now-model.get("trained",0)<172800:return None
    t=end//300*300
    # Match training features using 13 contiguous closed 5-minute bar closes.
    if not all(t-i*60 in minute_rows for i in range(61)):return None
    c=[minute_rows[t-i*300][0] for i in range(12,-1,-1)]
    return predict(model["weights"],features(c,12))
def update_models(old,now):
    state=dict(old or {}); models=dict(state.get("models",{}))
    if state.get("cost")==COST and now-state.get("attempted",0)<21600:return state
    state["cost"]=COST
    assets=("ETH","SOL","XRP")
    asset=assets[state.get("next",0)%len(assets)]
    state.update(attempted=now,next=state.get("next",0)+1)
    try:
        url="https://data-api.binance.vision/api/v3/klines?interval=5m&limit=1000&symbol="+asset+"EUR"
        with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarAI/1.0"}),timeout=4) as r:rows=json.load(r)
        models[asset]=train(rows,now);state.pop("error",None)
    except Exception as e:state["error"]=type(e).__name__
    state["models"]=models
    return state
def permit(model,prob):
    # A model can filter a rule-based entry, never create one or override exits.
    if prob is None or not model:return False
    return model.get("brier",1)<model.get("baseline_brier",0) and model.get("selected",0)>=10 and (model.get("precision") or 0)>model.get("test_positive",1) and prob>=.55

def update_bitcoin(old,now):
    state=dict(old or {})
    if now-state.get("attempted",0)<21600:return state
    state["attempted"]=now
    try:
        url="https://data-api.binance.vision/api/v3/klines?interval=5m&limit=1000&symbol=BTCEUR"
        with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarAI/1.0"}),timeout=4) as r:rows=json.load(r)
        state["model"]=train(rows,now);state.pop("error",None)
    except Exception as e:state["error"]=type(e).__name__
    return state

def bitcoin_gate(state,rows,end,now):
    model=(state or {}).get("model")
    prob=score(model,rows,end,now) if end and 0<=now-end<120 else None
    allowed=permit(model,prob)
    return {"score":prob,"allowed":allowed,"trained":model.get("trained") if model else None,"test":model.get("test") if model else None,"precision":model.get("precision") if model else None,"status":"entry_allowed" if allowed else "entry_blocked" if prob is not None else "waiting_model_or_data"}
