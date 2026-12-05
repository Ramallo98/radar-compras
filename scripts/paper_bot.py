"""Public, independent paper-trading experiment. No exchange keys or real orders."""
import json, math, time, urllib.request
from pathlib import Path

FEE, SLIP = .0009, .0005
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
    return {"bid":bid,"ask":ask,"mid":(bid+ask)/2,"buy":buy,"sell":sell,"ts":ts}

def fresh():
    return {"initial":INITIAL,"cash":INITIAL,"btc":0.,"basis":0.,"realized":0.,"fees":0.,"history":[],"last_entry":0,"last_signal_end":0}

def decision(a, price, signal, now, end, config=None):
    config = config or {"enabled":True,"size":SIZE,"stop":STOP*100,"target":TARGET*100}
    if not config["enabled"]: return None
    stop,target=config["stop"]/100,config["target"]/100
    if not math.isfinite(price) or price<=0: return None
    if a["btc"]>0:
        ret=a["btc"]*price*(1-SLIP)*(1-FEE)/a["basis"]-1
        reason="límite de pérdida" if ret<=-stop else "objetivo de beneficio" if ret>=target else "señal bajista" if signal=="sell" else None
        return ("sell",reason) if reason else None
    if signal in ("buy","buy_recovery") and end>a.get("last_signal_end",0) and now-a.get("last_entry",0)>=300 and a["cash"]>=1: return ("buy","recuperación tras caída" if signal=="buy_recovery" else "consenso de precio y flujo Binance")
    return None

def execute(a, price, order, now, end, config=None):
    side, reason=order
    if side=="buy":
        cost=min(config["size"] if config else SIZE,a["cash"]); p=price*(1+SLIP); gross=cost/(1+FEE); q=gross/p; fee=cost-gross
        a.update(cash=a["cash"]-cost,btc=q,basis=cost,last_entry=now,last_signal_end=end)
        profit=None; movement=-cost
    else:
        q=a["btc"]; p=price*(1-SLIP); gross=q*p; fee=gross*FEE; movement=gross-fee; profit=movement-a["basis"]
        a.update(cash=a["cash"]+movement,btc=0.,basis=0.,realized=a["realized"]+profit,last_signal_end=max(end,a.get("last_signal_end",0)))
    a["fees"]+=fee
    a["history"].append({"t":now,"side":side,"reason":reason,"btc":q,"price":p,"fee":fee,"cash":movement,"profit":profit})

def run():
    a=json.loads(FILE.read_text()) if FILE.exists() else fresh()
    config=json.loads(Path("bot-config.json").read_text()) if Path("bot-config.json").exists() else {"enabled":True,"size":SIZE,"stop":STOP*100,"target":TARGET*100}
    now=int(time.time()); price=None; signal="wait"; end=0; errors=[]
    # Signals from external venues; execution exclusively from Revolut X EEA book.
    try:
        snap=json.loads(Path("market-snapshot.json").read_text())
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
        dip_ok, dip_stats=recovery(rows,end,valid)
        a["recovery"]=dip_stats
        up=sum(x["change5"]>TREND for x in valid); down=sum(x["change5"]<-TREND for x in valid)
        if len(valid)>=2 and up>=2 and up>len(valid)/2 and b/v>=FLOW and c/o-1>MOVE: signal="buy"
        elif dip_ok and b/v>=.50 and c/o-1>0: signal="buy_recovery"
        elif len(valid)>=2 and down>=2 and down>len(valid)/2 and b/v<=1-FLOW and c/o-1<-MOVE: signal="sell"
        a["coverage"]=len(valid); a["binance_buy_ratio"]=b/v; a["up"]=up; a["down"]=down; a["move1"]=c/o-1; a["signal_end"]=end
    except Exception as e:
        a["recovery"]=None; errors.append("Señal: "+str(e)[:100]); a["coverage"]=0; a["binance_buy_ratio"]=None; a["up"]=0; a["down"]=0; a["move1"]=None; a["signal_end"]=None
    quote=None
    try:
        quote=book_quote(a["btc"],min(config["size"],a["cash"]))
        if time.time()-quote["ts"]>30: raise ValueError("libro caducado")
        price=quote["mid"]
    except Exception as e:
        quote=None; price=None; errors.append("Revolut X: "+str(e)[:100])
    a["execution_venue"]="Revolut X EEA"
    a["execution_fee"]=FEE
    a["execution_slippage"]=SLIP
    a["bid"]=quote["bid"] if quote else None
    a["ask"]=quote["ask"] if quote else None
    a["liquidation_price"]=quote["sell"]*(1-SLIP) if quote else None
    now=int(time.time())
    executable=quote["sell"] if quote and a["btc"]>0 else quote["buy"] if quote else None
    order=decision(a,executable,signal,now,end,config) if executable is not None else None
    if order:
        execute(a,executable,order,now,end,config)
        a["history"][-1]["venue"]="Revolut X EEA"
        a["history"][-1]["fee_rate"]=FEE
        if a["btc"]>0:
            # No liquidation depth for new quantity until next snapshot.
            a["liquidation_price"]=None
    reasons=[]
    if not config["enabled"]: reasons.append("Bot pausado")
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
    FILE.write_text(json.dumps(a,allow_nan=False,ensure_ascii=False),encoding="utf-8")

if __name__=="__main__":
    run()
