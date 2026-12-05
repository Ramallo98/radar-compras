"""Independent paper portfolios. Never places real orders or changes main cash."""
import math

FEE=0.
SLIP=.0005
INITIAL=10000.
NAMES=("trend","recovery","staged","maker","hold")
def new():
    return dict(cash=INITIAL,btc=0.,basis=0.,fees=0.,realized=0.,closed=0,wins=0,peak=INITIAL,drawdown=0.,recent=[],last=0,tranches=0)
def average(levels,amount,cash=False):
    if not math.isfinite(amount) or amount<=0: return None
    remaining=amount; total=qty=0.
    for p,q in levels:
        take=min(q,remaining/p if cash else remaining)
        total+=p*take; qty+=take; remaining-=p*take if cash else take
        if remaining<=1e-8: return total/qty
    return None
def buy(p,price,amount,now,maker=False):
    fee=0 if maker else FEE
    gross=amount/(1+fee); q=gross/(price*(1 if maker else 1+SLIP))
    p["cash"]-=amount; p["btc"]+=q; p["basis"]+=amount; p["fees"]+=amount-gross
    p["last"]=now; p["tranches"]+=1
def sell(p,price,now):
    gross=p["btc"]*price*(1-SLIP); fee=gross*FEE; net=gross-fee
    gain=net-p["basis"]; ret=gain/p["basis"]
    p["cash"]+=net; p["realized"]+=gain; p["fees"]+=fee
    p["closed"]+=1; p["wins"]+=int(gain>0)
    p["recent"]=(p["recent"]+[ret])[-30:]
    p.update(btc=0.,basis=0.,last=now,tranches=0)
def audit(p,quote):
    bid=average(quote["bids"],p["btc"]) if p["btc"]>0 else None
    if p["btc"]>0 and bid is None:
        p["equity"]=None; return
    equity=p["cash"]+(p["btc"]*bid*(1-SLIP)*(1-FEE) if bid else 0)
    p["equity"]=equity; p["peak"]=max(p["peak"],equity)
    p["drawdown"]=max(p["drawdown"],1-equity/p["peak"])
    recent=p["recent"]
    p["degraded"]=p["drawdown"]>.10 or (len(recent)>=20 and sum(recent[-20:])<0)
    p["profit_factor"]=sum(max(x,0) for x in recent)/sum(max(-x,0) for x in recent) if any(x<0 for x in recent) else None
def learn(samples):
    # Chronological holdout, never modifies live trading. Actual closed outcomes.
    rows=[]
    for s in samples:
        e=s.get("entry") or {}
        if e.get("fee_mode")!="zero-commission-demo":continue
        flow=e.get("flow"); move=e.get("move1"); cov=e.get("coverage")
        if all(isinstance(v,(int,float)) and math.isfinite(v) for v in (flow,move,cov,s.get("profit"))):
            rows.append(([1.,(flow-.5)*4,max(-2,min(2,move*100)),cov/5],int(s["profit"]>0)))
    if len(rows)<40: return {"samples":len(rows),"status":"insufficient"}
    cut=int(len(rows)*.75); w=[0.]*4
    def prob(x): return 1/(1+math.exp(-max(-30,min(30,sum(a*b for a,b in zip(w,x))))))
    for _ in range(60):
        g=[0.]*4
        for x,y in rows[:cut]:
            for j,v in enumerate(x): g[j]+=(prob(x)-y)*v
        for j in range(4): w[j]-=.15*(g[j]/cut+.03*w[j])
    test=rows[cut:]; accuracy=sum((prob(x)>=.5)==bool(y) for x,y in test)/len(test)
    baseline=max(sum(y for _,y in test),sum(1-y for _,y in test))/len(test)
    return {"samples":len(rows),"status":"shadow","weights":w,"test_accuracy":accuracy,"baseline":baseline,"test_samples":len(test)}
def update(a,quote,signal,now,end,config):
    lab=a.setdefault("lab",{"started":now,"wallets":{k:new() for k in NAMES}})
    if not quote or not -2<=now-quote["ts"]<=30: return
    if lab.get("last",0)>=now//60: return
    lab["last"]=now//60
    valid=bool(end and 0<=now-end<120 and a.get("coverage",0)>=2)
    for name,p in lab["wallets"].items():
        audit(p,quote)
        if not config["enabled"]:
            p.pop("pending",None); continue
        bid=average(quote["bids"],p["btc"]) if p["btc"]>0 else None
        ret=p["btc"]*bid*(1-SLIP)*(1-FEE)/p["basis"]-1 if bid and p["basis"]>0 else None
        if name!="hold" and ret is not None and (ret<=-config["stop"]/100 or ret>=config["target"]/100 or (valid and signal=="sell" and a.get("bear_streak",0)>=2 and now-p["last"]>=600)):
            sell(p,bid,now); p.pop("pending",None); audit(p,quote); continue
        eligible=valid and signal in ("buy","buy_recovery")
        if name=="trend": eligible=valid and signal=="buy"
        if name=="recovery": eligible=valid and signal=="buy_recovery"
        budget=min(config["size"],INITIAL*.20,INITIAL*.005/max(config["stop"]/100,.005))
        amount=min(p["cash"],budget)
        if name=="hold": 
            if p["tranches"]==0: 
                price=average(quote["asks"],amount/(1+FEE),True)
                if price and amount>=1: buy(p,price,amount,now)
        elif name=="maker":
            pending=p.get("pending")
            if pending:
                if not eligible or now-pending["time"]>180 or p.get("degraded") or pending["amount"]>amount:
                    p.pop("pending",None); p["cancelled"]=p.get("cancelled",0)+1
                elif quote["ts"]>pending["time"] and quote["ask"]<pending["limit"] and sum(q for price,q in quote["asks"] if price<pending["limit"])>=pending["amount"]/pending["limit"]:
                    # Strict cross and visible depth; still a proxy, not queue/trade proof.
                    buy(p,pending["limit"],pending["amount"],now,True); p.pop("pending",None); p["proxy_fills"]=p.get("proxy_fills",0)+1
            elif eligible and p["btc"]==0 and not p.get("degraded") and amount>=1 and now-p["last"]>=300 and quote["bid"]<quote["ask"]:
                p["pending"]={"limit":quote["bid"],"amount":amount,"time":now}
                p["placed"]=p.get("placed",0)+1
        elif eligible and not p.get("degraded") and now-p["last"]>=300:
            if name=="staged":
                # Add only after renewed recovery, never above the original risk budget.
                amount=min(p["cash"],budget/3,max(0.,budget-p["basis"]))
                allowed=p["tranches"]==0 or (p["tranches"]<3 and signal=="buy_recovery" and ret is not None and -.01<ret<-.003)
            else: allowed=p["btc"]==0
            if allowed and amount>=1:
                price=average(quote["asks"],amount/(1+FEE),True)
                if price: buy(p,price,amount,now)
        audit(p,quote)
    samples=a.get("learning_samples",[])
    lab["error_model"]=learn(samples) if lab.get("learn_fee_mode")!="zero" or lab.get("learn_last")!=(samples[-1]["closed"] if samples else 0) else lab.get("error_model",{})
    lab["learn_fee_mode"]="zero"
    lab["learn_last"]=samples[-1]["closed"] if samples else 0
