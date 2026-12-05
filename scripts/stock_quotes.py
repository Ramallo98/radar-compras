"""Optional private stock quotes, read-only. No orders, no key in persisted data."""
import os, time, math, json, urllib.request, concurrent.futures
SYMBOLS=("NVDA","IREN","TSLA","AAPL","MSFT")
def quote(symbol,key,now):
    try:
        req=urllib.request.Request("https://finnhub.io/api/v1/quote?symbol="+symbol,headers={"X-Finnhub-Token":key,"User-Agent":"RadarMarket/1.0"})
        with urllib.request.urlopen(req,timeout=4) as res: d=json.load(res)
        price,prev,ts=float(d["c"]),float(d["pc"]),int(d["t"])
        if not all(math.isfinite(x) and x>0 for x in (price,prev)) or not 0<ts<=now+60: return None
        return {"price":price,"change":100*(price/prev-1),"timestamp":ts,"currency":"USD"}
    except Exception: return None
def update(a,now):
    key=os.environ.get("FINNHUB_API_KEY")
    if not key:
        a["stocks"]={"status":"missing_key","quotes":{}}
        return
    old=a.get("stocks") or {}
    if now-old.get("attempted",0)<300: return
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        results=list(pool.map(lambda s:quote(s,key,now),SYMBOLS))
    quotes=dict(old.get("quotes",{}))
    quotes.update({s:q for s,q in zip(SYMBOLS,results) if q})
    a["stocks"]={"status":"ok" if all(results) else "partial","attempted":now,"quotes":quotes,"source":"Finnhub","observed":sum(q is not None for q in results)}
