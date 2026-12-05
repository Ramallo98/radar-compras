"""Historical research, separate from execution. Standard library only."""
import math, time, statistics, json, urllib.request

COST=.002
MODELS=("trend","recovery","logistic")
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarResearch/1.0"}),timeout=7) as r:
        return json.load(r)

def features(c,i):
    ret=lambda k: 100*(c[i]/c[i-k]-1)
    v=statistics.pstdev(100*math.log(c[j]/c[j-1]) for j in range(i-11,i+1))
    return [max(-8,min(8,ret(k))) for k in (1,3,12)]+[max(-8,100*(c[i]/max(c[i-12:i+1])-1)),min(8,v)]

def predict(w,x):
    return 1/(1+math.exp(-max(-30,min(30,w[0]+sum(a*b for a,b in zip(w[1:],x))))))

def evaluate(rows,step,horizon,now):
    rows=sorted({int(r[0]):r for r in rows if int(r[6])+1<=now*1000}.values(),key=lambda r:int(r[0]))
    c=[float(r[4]) for r in rows]; o=[float(r[1]) for r in rows]
    if len(c)<500 or any(not math.isfinite(x) or x<=0 for x in c+o): raise ValueError("histórico insuficiente")
    if any(int(b[0])-int(a[0])!=step*60000 for a,b in zip(rows,rows[1:])): raise ValueError("histórico discontinuo")
    h=horizon//step; n=len(c); p=int(n*.6); q=int(n*.8)
    def sample(i):
        x=features(c,i); r=c[i+h]/o[i+1]*(1-COST)-1
        return x,r
    train=[sample(i) for i in range(12,p-h,h)]
    validation=[sample(i) for i in range(p,q-h,h)]
    test=[sample(i) for i in range(q,n-h,h)]
    w=[0.]*6
    for _ in range(50):
        g=[0.]*6
        for x,r in train:
            e=predict(w,x)-int(r>0)
            for j,v in enumerate([1]+x): g[j]+=e*v
        for j in range(6): w[j]-=.1*(g[j]/len(train)+(.02*w[j] if j else 0))
    def signal(name,x):
        if name=="trend": return x[0]>0 and x[2]>.3
        if name=="recovery": return x[0]>.1 and x[3]<-.5
        return predict(w,x)>=.60
    def metrics(data,name):
        eq=peak=1.; dd=0.; wins=0; count=0; pos=neg=0.
        for x,r in data:
            if not signal(name,x): continue
            count+=1; wins+=int(r>0); pos+=max(r,0); neg+=max(-r,0)
            eq*=1+r; peak=max(peak,eq); dd=max(dd,1-eq/peak)
        return {"trades":count,"wins":wins,"return":eq-1,"drawdown":dd,"profit_factor":pos/neg if neg>0 else None}
    def passed(m):
        return m["trades"]>=30 and m["return"]>0 and m["drawdown"]<=.1 and m["profit_factor"] is not None and m["profit_factor"]>=1.5
    val={m:metrics(validation,m) for m in MODELS}
    eligible=[m for m in MODELS if passed(val[m])]
    chosen=max(eligible,key=lambda m:val[m]["return"]) if eligible else None
    final=metrics(test,chosen) if chosen else None
    approved=bool(final and passed(final))
    x=features(c,n-1)
    return {"horizon":horizon,"step":step,"candles":n,"start":int(rows[0][0])//1000,"end":(int(rows[-1][6])+1)//1000,"train":len(train),"validation":val,"test_samples":len(test),"test":final,"selected":chosen if approved else None,"candidate":chosen,"score":predict(w,x),"trend":"alcista" if x[2]>.3 else "bajista" if x[2]<-.3 else "lateral","volatility":x[4],"weights":w,"approved":approved,"baseline_hold":c[-1]/o[q+1]*(1-COST)-1}

def update(a,now):
    old=a.get("research") or {}
    # Rotate one bounded download per day, independently of live trading.
    if old.get("cost")==COST and now-old.get("attempted",0)<86400: return
    results=dict(old.get("models",{})) if old.get("cost")==COST else {}; key=("5","60","1440")[int(old.get("next",0))%3]
    step,interval={"5":(5,"5m"),"60":(60,"1h"),"1440":(1440,"1d")}[key]
    try:
        # Up to 2000 bars per horizon, two bounded requests.
        base="https://data-api.binance.vision/api/v3/klines?symbol=BTCEUR&interval="+interval+"&limit=1000"
        rows=get(base)
        if rows:
            rows=get(base+"&endTime="+str(int(rows[0][0])-1))+rows
        results[key]=evaluate(rows,step,int(key),now)
        a["research"]={"models":results,"attempted":now,"next":int(old.get("next",0))+1,"mode":"shadow","source":"Binance BTC/EUR","cost":COST}
    except Exception as e:
        a["research"]={**old,"attempted":now,"next":int(old.get("next",0))+1,"error":str(e)[:120],"mode":"shadow","cost":COST,"models":results}

