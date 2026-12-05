"""Public, independent paper-trading experiment. No exchange keys or real orders."""
import json, math, time, urllib.request
from pathlib import Path

FEE, SLIP = .001, .0005
INITIAL, SIZE, STOP, TARGET = 10000., 100., .02, .04
FILE = Path("bot-demo.json")
# Experimental dynamic DEMO thresholds.
TREND, FLOW, MOVE = .0003, .52, .0001

def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"RadarMarket/1.0"}), timeout=12) as res:
        return json.load(res)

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
    if signal=="buy" and end>a.get("last_signal_end",0) and now-a.get("last_entry",0)>=300 and a["cash"]>=1: return ("buy","consenso de precio y flujo Binance")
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
    # Execution reference: recent Coinbase BTC/EUR trade, not a fictional price.
    try:
        snap=json.loads(Path("market-snapshot.json").read_text())
        rows=get("https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=5")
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
        up=sum(x["change5"]>TREND for x in valid); down=sum(x["change5"]<-TREND for x in valid)
        if len(valid)>=2 and up>=2 and up>len(valid)/2 and b/v>=FLOW and c/o-1>MOVE: signal="buy"
        elif len(valid)>=2 and down>=2 and down>len(valid)/2 and b/v<=1-FLOW and c/o-1<-MOVE: signal="sell"
        a["coverage"]=len(valid); a["binance_buy_ratio"]=b/v; a["up"]=up; a["down"]=down; a["move1"]=c/o-1; a["signal_end"]=end
    except Exception as e:
        errors.append("Señal: "+str(e)[:100]); a["coverage"]=0; a["binance_buy_ratio"]=None; a["up"]=0; a["down"]=0; a["move1"]=None; a["signal_end"]=None
    try:
        d=get("https://api.exchange.coinbase.com/products/BTC-EUR/ticker")
        from datetime import datetime
        ts=datetime.fromisoformat(d["time"].replace("Z","+00:00")).timestamp()
        p=float(d["price"])
        if not (0<=time.time()-ts<=30 and math.isfinite(p) and p>0): raise ValueError("cotización antigua o inválida")
        price=p
    except Exception as e: errors.append("Precio EUR: "+str(e)[:100])
    # Reject stale prices.
    if price is not None and time.time()-ts>30: price=None; errors.append("Precio caducado durante la consulta")
    now=int(time.time()); order=decision(a,price,signal,now,end,config) if price is not None else None
    if order: execute(a,price,order,now,end,config)
    reasons=[]
    if not config["enabled"]: reasons.append("Bot pausado")
    if price is None: reasons.append("Sin cotización EUR reciente")
    if a["coverage"]<2: reasons.append("Menos de dos mercados sincronizados")
    if a["btc"]==0 and not order:
        if a["up"]<2 or a["up"]<=a["coverage"]/2: reasons.append(f"Coincidencia alcista: {a['up']}/{a['coverage']} (mínimo 2 y mayoría)")
        if a["binance_buy_ratio"] is None or a["binance_buy_ratio"]<FLOW: reasons.append("Flujo comprador Binance inferior al 52% o no disponible")
        if a["move1"] is None or a["move1"]<=MOVE: reasons.append("Subida de 1 minuto insuficiente (umbral 0,01%)")
        if now-a.get("last_entry",0)<300: reasons.append("Pausa de seguridad de 5 minutos")
        if a["cash"]<1: reasons.append("Saldo insuficiente")
        if end<=a.get("last_signal_end",0): reasons.append("Señal ya utilizada o no disponible")
    elif a["btc"]>0 and not order: reasons.append("Posición abierta: esperando señal de salida o límite")
    a["diagnostics"]=reasons
    a["strategy"]="dynamic-demo-v1"
    a.update(updated=now,price=price,signal=signal,config_applied=config,status=("Bot pausado: no ejecuta compras ni ventas" if not config["enabled"] else "Operación virtual registrada" if order else "Sin operación"),errors=errors,equity=a["cash"]+a["btc"]*price if price is not None else a["cash"] if a["btc"]==0 else None)
    FILE.write_text(json.dumps(a,allow_nan=False,ensure_ascii=False),encoding="utf-8")

if __name__=="__main__":
    run()
