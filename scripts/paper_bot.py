"""Public, independent paper-trading experiment. No exchange keys or real orders."""
import json, math, time, urllib.request
from pathlib import Path

FEE, SLIP = 0., .0005
INITIAL, SIZE, STOP, TARGET = 10000., 100., .02, .04
FILE = Path("bot-demo.json")
# Experimental dynamic DEMO thresholds.
TREND, FLOW, MOVE = .0003, .52, .0001

def recovery(rows, end, valid):
    """Closed contiguous candles only; experimental dip recovery."""
    closes={int(x[6])+1:float(x[4]) for x in rows if int(x[6])+1<=end*1000}
    series=[closes.get((end-i*60)*1000) for i in range(60,-1,-1)]
    if any(x is None or not math.isfinite(x) or x<=0 for x in series): return False, None
    low=min(series[-15:]); peak15=max(series[-16:-2]); peak60=max(series[:-2])
    dip15=low/peak15-1; dip60=low/peak60-1
    rebound=series[-1]/low-1
    votes=sum(x["change5"]>0 for x in valid)
    confirmed=votes>=2 and votes>len(valid)/2
    return (dip15<=-.01 or dip60<=-.02) and rebound>=.003 and series[-1]>series[-2]>series[-3] and confirmed, {"dip15":dip15,"dip60":dip60,"rebound":rebound,"votes":votes}

def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"RadarMarket/1.0"}), timeout=12) as res:
        return json.load(res)

def book_quote(btc, budget):
    d=get("https://revx.revolut.com/api/2.0/public/order-book/BTC-EUR?limit=50&region=EEA")
    meta=d["metadata"]; ts=float(meta["timestamp"])/1000
    if meta["region"]!="EEA" or not -2<=time.time()-ts<=30: raise ValueError("libro antiguo o región incorrecta")
    def levels(side, reverse):
        rows=[(float(x["price"]),float(x["quantity"])) for x in d["data"][side]]
        if not rows or any(not math.isfinite(p) or not math.isfinite(q) or p<=0 or q<=0 for p,q in rows): raise ValueError("libro inválido")
        return sorted(rows,reverse=reverse)
    bids,asks=levels("bids",True),levels("asks",False)
    bid,ask=bids[0][0],asks[0][0]
    if bid>ask: raise ValueError("libro cruzado")
    def average(rows, amount, by_cash):
        if amount<=0: return rows[0][0]
        remaining=amount; total=qty=0.
        for p,q in rows:
            take=min(q,remaining/p if by_cash else remaining)
            total+=take*p; qty+=take; remaining-=take*p if by_cash else take
            if remaining<=1e-8: return total/qty
        raise ValueError("profundidad insuficiente")
    sell=average(bids,btc,False) if btc>0 else bid
    buy=average(asks,budget/(1+FEE),True) if btc<=0 else ask
    return {"bid":bid,"ask":ask,"mid":(bid+ask)/2,"buy":buy,"sell":sell,"ts":ts,"bids":bids,"asks":asks}

# Shadow research only: never authorizes or blocks orders.
def ai_features(closes, i):
    return [max(-5.,min(5.,(closes[i]/closes[i-k]-1)*100)) for k in (1,3,12)] + [max(-5.,min(0.,(closes[i]/max(closes[i-12:i+1])-1)*100))]

def ai_predict(w, x):
    z=max(-30.,min(30.,w[0]+sum(a*b for a,b in zip(w[1:],x))))
    return 1/(1+math.exp(-z))

def ai_train(rows, now):
    # Five-minute BTC/EUR proxy, closed candles, no overlapping train/test targets.
    candles=sorted((int(x[6])+1,float(x[4]),float(x[1])) for x in rows if int(x[6])+1<=now*1000)
    if len(candles)<500 or any(not math.isfinite(p) or p<=0 or not math.isfinite(o) or o<=0 for _,p,o in candles): raise ValueError("histórico insuficiente")
    if any(b[0]-a[0]!=300000 for a,b in zip(candles,candles[1:])): raise ValueError("histórico discontinuo")
    c=[x[1] for x in candles]; horizon=12; split=int(len(c)*.7)
    # Enter at next candle open; exit at close after one hour. Conservative extra spread proxy 0.10% round trip.
    factor=(1-SLIP)*(1-FEE)/((1+SLIP)*(1+FEE))*.999
    def sample(i):
        ret=c[i+horizon]/candles[i+1][2]*factor-1
        return ai_features(c,i),float(ret>0),ret
    train=[sample(i) for i in range(12,split-horizon)]
    w=[0.]*5
    for _ in range(35):
        grad=[0.]*5
        for x,y,_ in train:
            e=ai_predict(w,x)-y
            for j,v in enumerate([1.]+x): grad[j]+=e*v
        for j in range(5): w[j]-=.15*(grad[j]/len(train)+(.01*w[j] if j else 0))
    test=[sample(i) for i in range(split,len(c)-horizon,horizon)]
    selected=[ret for x,y,ret in test if ai_predict(w,x)>=.60]
    equity=peak=1.; dd=0.
    for ret in selected:
        equity*=1+ret; peak=max(peak,equity); dd=max(dd,1-equity/peak)
    return {"trained":now,"weights":w,"train_samples":len(train),"test_samples":len(test),"test_trades":len(selected),"test_wins":sum(r>0 for r in selected),"test_return":equity-1,"test_drawdown":dd,"test_accuracy":sum((ai_predict(w,x)>=.5)==bool(y) for x,y,_ in test)/len(test),"baseline_return":math.prod(1+r for _,_,r in test)-1,"last_candle":candles[-1][0]//1000,"score":ai_predict(w,ai_features(c,len(c)-1)),"source":"Binance BTC/EUR 5m","mode":"shadow","horizon_minutes":60}

def ai_update(a, now):
    old=a.get("ai") or {}
    if now-old.get("attempted",0)<86400: return
    try:
        rows=get("https://data-api.binance.vision/api/v3/klines?symbol=BTCEUR&interval=5m&limit=1000")
        a["ai"]={**ai_train(rows,now),"attempted":now}
    except Exception as e:
        a["ai"]={**old,"attempted":now,"error":str(e)[:120],"mode":"shadow"}

def fresh():
    return {"initial":INITIAL,"cash":INITIAL,"btc":0.,"basis":0.,"realized":0.,"fees":0.,"history":[],"last_entry":0,"last_signal_end":0}

def risk_budget(a, config, now):
    # The configured amount is a ceiling, not a promise to deploy capital.
    equity=a["cash"]+a.get("basis",0)
    volatility=max(0.,a.get("volatility_1m") or 0.)
    risk_stop=max(config["stop"]/100,volatility*4,.005)
    factor=.5 if (a.get("risk") or {}).get("loss_warning") else 1.
    return factor*max(0.,min(config["size"],a["cash"],equity*.05,equity*.001/risk_stop))

def risk_update(a, now, quote):
    day=now//86400
    r=a.get("risk") or {}
    if r.get("day")!=day:
        r={"day":day,"start_realized":a["realized"],"peak_return":r.get("peak_return")}
    r["daily_realized"]=a["realized"]-r["start_realized"]
    # Entry-only circuit breakers; exits retain their original protection.
    recent=[x for x in a.get("learning_samples",[]) if isinstance(x.get("profit"),(int,float))]
    streak=0
    for trade in reversed(recent):
        if trade["profit"]>=0: break
        streak+=1
    cooldown=recent[-1]["closed"]+21600 if streak>=3 else 0
    r["loss_streak"]=streak
    r["cooldown_until"]=cooldown
    r["blocked"]=r["daily_realized"]<=-a["initial"]*.005
    r["capital_blocked"]=a["realized"]<=-a["initial"]*.02
    r["entry_blocked"]=False
    r["loss_warning"]=r["blocked"] or r["capital_blocked"] or now<cooldown
    if a["btc"]>0 and quote:
        ret=a["btc"]*quote["sell"]*(1-SLIP)*(1-FEE)/a["basis"]-1
        r["peak_return"]=max(ret,r["peak_return"] if r.get("peak_return") is not None else ret)
    elif a["btc"]==0: r["peak_return"]=None
    a["risk"]=r

def decision(a, price, signal, now, end, config=None):
    config = config or {"enabled":True,"size":SIZE,"stop":STOP*100,"target":TARGET*100}
    if not config["enabled"]: return None
    stop,target=config["stop"]/100,config["target"]/100
    if not math.isfinite(price) or price<=0: return None
    if a["btc"]>0:
        ret=a["btc"]*price*(1-SLIP)*(1-FEE)/a["basis"]-1
        peak=(a.get("risk") or {}).get("peak_return")
        trailing=peak is not None and peak>=.008 and ret<=peak-max(.004,stop/2)
        reason="límite de pérdida" if ret<=-stop else "objetivo de beneficio" if ret>=target else "protección dinámica del beneficio" if trailing else "señal bajista confirmada" if signal=="sell" and now-a.get("last_entry",0)>=600 and a.get("bear_streak",0)>=2 else None
        return ("sell",reason) if reason else None
    if risk_budget(a,config,now)<1: return None
    if signal in ("buy","buy_recovery") and end>a.get("last_signal_end",0) and now-a.get("last_entry",0)>=300 and a["cash"]>=1: return ("buy","recuperación tras caída" if signal=="buy_recovery" else "consenso de precio y flujo Binance")
    return None

def execute(a, price, order, now, end, config=None, maker=False):
    fee_rate=0. if maker else FEE
    slip=0. if maker else SLIP
    side, reason=order
    if side=="buy":
        cost=min(config["size"] if config else SIZE,a["cash"]); p=price*(1+slip); gross=cost/(1+fee_rate); q=gross/p; fee=cost-gross
        a.update(cash=a["cash"]-cost,btc=q,basis=cost,last_entry=now,last_signal_end=end)
        profit=None; movement=-cost
    else:
        q=a["btc"]; p=price*(1-slip); gross=q*p; fee=gross*fee_rate; movement=gross-fee; profit=movement-a["basis"]
        a.update(cash=a["cash"]+movement,btc=0.,basis=0.,realized=a["realized"]+profit,last_signal_end=max(end,a.get("last_signal_end",0)))
    a["fees"]+=fee
    if side=="buy":
        a["learning_entry"]={"fee_mode":a.get("fee_mode"),"reason":reason,"research":{k:{"selected":v.get("selected"),"trend":v.get("trend"),"score":v.get("score"),"end":v.get("end")} for k,v in (a.get("research") or {}).get("models",{}).items()},"btc_ai":a.get("btc_ai"),"coverage":a.get("coverage"),"flow":a.get("binance_buy_ratio"),"move1":a.get("move1")}
    else:
        entry=a.pop("learning_entry",None)
        stats=a.setdefault("learning_results",{})
        key=entry["reason"] if entry else "anterior"
        group=stats.setdefault(key,{"closed":0,"wins":0,"net":0.,"gross_wins":0.,"gross_losses":0.})
        group["closed"]+=1; group["wins"]+=int(profit>0); group["net"]+=profit
        group["gross_wins"]+=max(0.,profit); group["gross_losses"]+=max(0.,-profit)
        samples=a.setdefault("learning_samples",[])
        samples.append({"entry":entry,"profit":profit,"exit_reason":reason,"closed":now})
        a["learning_samples"]=samples[-100:]
    a["history"].append({"t":now,"side":side,"reason":reason,"btc":q,"price":p,"fee":fee,"cash":movement,"profit":profit,"execution":"maker-proxy" if maker else "taker","fee_rate":fee_rate})

def run():
    a=json.loads(FILE.read_text()) if FILE.exists() else fresh()
    config=json.loads(Path("bot-config.json").read_text()) if Path("bot-config.json").exists() else {"enabled":True,"size":SIZE,"stop":STOP*100,"target":TARGET*100}
    now=int(time.time()); price=None; signal="wait"; end=0; errors=[]; previous_end=a.get("signal_end"); previous_streak=a.get("bear_streak",0)
    a["global_flow"]=None
    btc_ai_rows={}
    # Signals from external venues; execution exclusively from Revolut X EEA book.
    try:
        snap=json.loads(Path("market-snapshot.json").read_text())
        a["global_flow"]=snap.get("flow")
        btc_ai_rows={int(t):(p,) for t,p in snap.get("btc_ai_rows",{}).items()}
        rows=get("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=65")
        now=int(time.time())
        expected=now//60*60
        candidates=[]
        for t in (expected,expected-60):
            matching=[x for x in snap["markets"] if x.get("end")==t and isinstance(x.get("change5"),(int,float)) and math.isfinite(x["change5"])]
            candle=next((x for x in rows if int(x[6])==t*1000-1),None)
            if candle is not None and 0<=now-t<120: candidates.append((len(matching),t,candle,matching))
        if not candidates: raise ValueError("Sin minuto sincronizado")
        _,end,row,valid=max(candidates,key=lambda x:(x[0],x[1]))
        v,b,o,c=map(float,(row[7],row[10],row[1],row[4]))
        if not (v>0 and 0<=b<=v and o>0 and c>0 and all(map(math.isfinite,(v,b,o,c)))): raise ValueError("volumen inválido")
        closed=sorted((int(x[6]),float(x[4])) for x in rows if int(x[6])<end*1000)[-30:]
        moves=[math.log(y[1]/x[1]) for x,y in zip(closed,closed[1:]) if x[1]>0 and y[1]>0]
        a["volatility_1m"]=math.sqrt(sum(x*x for x in moves)/len(moves)) if moves else None
        dip_ok, dip_stats=recovery(rows,end,valid)
        a["recovery"]=dip_stats
        up=sum(x["change5"]>TREND for x in valid); down=sum(x["change5"]<-TREND for x in valid)
        if len(valid)>=2 and up>=2 and up>len(valid)/2 and b/v>=FLOW and c/o-1>MOVE: signal="buy"
        elif dip_ok and b/v>=.50 and c/o-1>0: signal="buy_recovery"
        elif len(valid)>=2 and down>=2 and down>len(valid)/2 and b/v<=1-FLOW and c/o-1<-MOVE: signal="sell"
        a["coverage"]=len(valid); a["binance_buy_ratio"]=b/v; a["up"]=up; a["down"]=down; a["move1"]=c/o-1; a["signal_end"]=end
    except Exception as e:
        a["recovery"]=None; errors.append("Señal: "+str(e)[:100]); a["coverage"]=0; a["binance_buy_ratio"]=None; a["up"]=0; a["down"]=0; a["move1"]=None; a["signal_end"]=None
    a["bear_streak"]=(previous_streak if end==previous_end else previous_streak+1 if previous_end and end==previous_end+60 else 1) if signal=="sell" else 0
    now=int(time.time())
    risk_update(a,now,None)
    effective={**config,"size":risk_budget(a,config,now)}
    quote=None
    try:
        quote=book_quote(a["btc"],min(effective["size"],a["cash"]))
        if time.time()-quote["ts"]>30: raise ValueError("libro caducado")
        price=quote["mid"]
    except Exception as e:
        quote=None; price=None; errors.append("Revolut X: "+str(e)[:100])
    a["execution_venue"]="Revolut X EEA"
    a["execution_fee"]=FEE
    a["fee_mode"]="zero-commission-demo"
    a["execution_slippage"]=SLIP
    a["bid"]=quote["bid"] if quote else None
    a["ask"]=quote["ask"] if quote else None
    a["liquidation_price"]=quote["sell"]*(1-SLIP) if quote else None
    now=int(time.time())
    risk_update(a,now,quote)
    executable=quote["sell"] if quote and a["btc"]>0 else quote["buy"] if quote else None
    order=decision(a,executable,signal,now,end,config) if executable is not None else None
    from active_ai import bitcoin_gate
    try:
        gate=bitcoin_gate(a.get("btc_model_state"),btc_ai_rows,end,now)
    except Exception:
        gate={"allowed":False,"score":None,"status":"waiting_model_or_data"}
    a["btc_ai"]=gate
    from online_ai import update as online_update
    try:
        forecasts=online_update(a,quote,now)
    except Exception:
        forecasts={}
    a["online_forecasts"]=forecasts
    from online_ai import capitulation
    try:
        a["context_forecasts"]=online_update(a,quote,now,context=True)
        a["capitulation"]=capitulation(a,now)
    except Exception:
        a["context_forecasts"]={}
    short=forecasts.get("3",{})
    ready=short.get("evaluated",0)>=30 and (short.get("accuracy") or 0)>(short.get("baseline") or 1)
    gate["online_ready"]=ready
    if order and order[0]=="buy":
        gate["candidate"]=True
        if not gate["allowed"]:
            order=None
        elif not quote or (quote["ask"]-quote["bid"])/quote["mid"]>.001:
            order=None
            gate["spread_blocked"]=True
        else:
            order=("buy",order[1]+" + filtro IA")
    # No time-based liquidation or unconditional exploration in the main wallet.
    # A validated short-horizon model can support an exit, with bearish confirmation.
    if config["enabled"] and quote and -2<=now-quote["ts"]<=30:
        if a["btc"]>0 and not order and ready and short["prob"]<.35 and signal=="sell" and a.get("bear_streak",0)>=2:
            order=("sell","salida IA con presión bajista confirmada")
    # Independent predictive DEMO entry, not a timed or unconditional trade.
    # Experimental positions are small until prospective evidence improves.
    choices=[]
    for source,models in (("online",forecasts),("context",a.get("context_forecasts",{}))):
        for horizon in ("5","15"):
            f=models.get(horizon,{})
            p=f.get("prob"); n=f.get("evaluated",0)
            if isinstance(p,(int,float)) and math.isfinite(p) and n>=30 and p>=.60:
                validated=(f.get("accuracy") or 0)>(f.get("baseline") or 1)
                choices.append((validated,p,source,horizon,n))
    candidate=max(choices,default=None)
    gate["independent_candidate"]={"validated":candidate[0],"score":candidate[1],"source":candidate[2],"horizon":candidate[3],"evaluated":candidate[4]} if candidate else None
    if not order and a["btc"]==0 and config["enabled"] and quote and -2<=now-quote["ts"]<=30 and a["coverage"]>=2 and 0<=now-end<120 and end>a.get("last_signal_end",0) and now-a.get("last_entry",0)>=300 and (quote["ask"]-quote["bid"])/quote["mid"]<=.001 and candidate:
        validated,p,source,horizon,n=candidate
        cap=effective["size"]*min(1.,max(.1,(p-.5)*4)) if validated else min(25.,effective["size"]*.25)
        if cap>=1:
            effective={**effective,"size":cap}
            order=("buy",("autorización IA" if validated else "ensayo predictivo IA")+" "+source+" "+horizon+" min")
            gate["authorized_by"]=source+" "+horizon+" min"
            gate["experimental"]=not validated
    a["practice_mode"]="autonomous-demo"
    gate["decision"]=order[0] if order else "hold" if a["btc"]>0 else "wait"
    gate["decision_reason"]=order[1] if order else "Mantener posición hasta señal de salida o protección" if a["btc"]>0 else "Esperar oportunidad validada"
    # Maker experiment uses a separate shadow order. No assumed fills in the main ledger.
    pending=a.get("maker_shadow")
    shadow=a.setdefault("maker_stats",{"placed":0,"crossed":0,"expired":0})
    if pending:
        if not config["enabled"] or now-pending["time"]>180 or signal not in ("buy","buy_recovery"):
            shadow["expired"]+=1; a.pop("maker_shadow",None)
        elif quote and quote["ts"]>pending["time"] and quote["ask"]<pending["limit"]:
            shadow["crossed"]+=1; a.pop("maker_shadow",None)
    if order and order[0]=="buy" and quote and not a.get("maker_shadow"):
        a["maker_shadow"]={"limit":quote["bid"],"time":now,"size":effective["size"]}
        shadow["placed"]+=1
    if order:
        execute(a,executable,order,now,end,effective)
        a["history"][-1]["venue"]="Revolut X EEA"
        if a["btc"]>0:
            # No liquidation depth for new quantity until next snapshot.
            a["liquidation_price"]=None
    reasons=[]
    if gate.get("spread_blocked"): reasons.append("Spread superior al 0,10 %: compra descartada")
    if gate.get("candidate") and not gate["allowed"] and not order: reasons.append("Filtro histórico no autoriza; modelo independiente evalúa oportunidades")
    if not config["enabled"]: reasons.append("Bot pausado")
    risk_update(a,now,quote if not order else None)
    if a["risk"]["blocked"]: reasons.append("Aviso: pérdida diaria superior al 0,5 %")
    if a["risk"].get("capital_blocked"): reasons.append("Aviso: pérdida acumulada superior al 2 %")
    if now<a["risk"].get("cooldown_until",0): reasons.append("Aviso: tres pérdidas consecutivas o más; exposición reducida")
    a["risk"]["next_size"]=effective["size"]
    if price is None: reasons.append("Sin libro BTC/EUR válido de Revolut X")
    if a["coverage"]<2: reasons.append("Menos de dos mercados sincronizados")
    if a["btc"]==0 and not order:
        if a.get("recovery") and (a["recovery"]["dip15"]<=-.01 or a["recovery"]["dip60"]<=-.02) and signal=="wait": reasons.append("Caída detectada: esperando recuperación confirmada")
        if a["up"]<2 or a["up"]<=a["coverage"]/2: reasons.append(f"Coincidencia alcista: {a['up']}/{a['coverage']} (mínimo 2 y mayoría)")
        if a["binance_buy_ratio"] is None or a["binance_buy_ratio"]<FLOW: reasons.append("Flujo comprador Binance inferior al 52% o no disponible")
        if a["move1"] is None or a["move1"]<=MOVE: reasons.append("Subida de 1 minuto insuficiente (umbral 0,01%)")
        if now-a.get("last_entry",0)<300: reasons.append("Pausa de seguridad de 5 minutos")
        if a["cash"]<1: reasons.append("Saldo insuficiente")
        if end<=a.get("last_signal_end",0): reasons.append("Señal ya utilizada o no disponible")
    elif a["btc"]>0 and not order: reasons.append("Posición abierta: esperando señal de salida o límite")
    a["diagnostics"]=reasons
    a["entry_strategy"]="recovery" if signal=="buy_recovery" else "trend" if signal=="buy" else None
    if signal=="buy_recovery": signal="buy"
    a["strategy"]="dynamic-demo-v1"
    a.update(updated=now,price=price,signal=signal,config_applied=config,status=("Bot pausado: no ejecuta compras ni ventas" if not config["enabled"] else "Operación virtual registrada" if order else "Sin operación"),errors=errors,equity=a["cash"]+a["btc"]*price if price is not None else a["cash"] if a["btc"]==0 else None)
    from strategy_lab import update as lab_update
    try:
        lab_update(a,quote,signal if a["entry_strategy"]!="recovery" else "buy_recovery",now,end,config)
        a.pop("lab_error",None)
    except Exception as e:
        a["lab_error"]=str(e)[:120]
    try:
        from return_lab import update as return_update
        return_update(a,quote,now,config)
        a.pop("return_lab_error",None)
    except Exception as e:
        a["return_lab_error"]=type(e).__name__
    from research_ai import update as research_update
    # Research must not delay persistence of an executed trade beyond worker timeout.
    if not order and time.time()-now<5: research_update(a,int(time.time()))
    from forward_audit import update as audit_update
    try:
        audit_update(a,quote,int(time.time()))
    except Exception as e:
        a["audit_error"]=str(e)[:120]
    FILE.write_text(json.dumps(a,allow_nan=False,ensure_ascii=False),encoding="utf-8")

if __name__=="__main__":
    run()
