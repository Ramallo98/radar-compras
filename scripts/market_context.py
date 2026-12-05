"""Public context, read-only. Missing values are never treated as zero."""
import time, json, math, urllib.request, concurrent.futures, xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
def get(url):
    with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarMarket/1.0"}),timeout=4) as r:
        return r.read(1000000)
def fear():
    d=json.loads(get("https://api.alternative.me/fng/?limit=1"))["data"][0]
    v=int(d["value"]); t=int(d["timestamp"])
    if not 0<=v<=100 or not 0<=time.time()-t<172800: raise ValueError()
    return {"value":v,"timestamp":t,"source":"Alternative.me"}
def funding():
    d=json.loads(get("https://fapi.binance.com/fapi/v1/premiumIndex?symbol=BTCUSDT"))
    v=float(d["lastFundingRate"]); t=int(d["time"])//1000
    if not math.isfinite(v) or not -5<=time.time()-t<300: raise ValueError()
    return {"rate":v,"timestamp":t,"source":"Binance BTCUSDT perpetual"}
def interest():
    d=json.loads(get("https://fapi.binance.com/fapi/v1/openInterest?symbol=BTCUSDT"))
    v=float(d["openInterest"]); t=int(d["time"])//1000
    if not math.isfinite(v) or v<0 or not -5<=time.time()-t<300: raise ValueError()
    return {"btc":v,"timestamp":t,"source":"Binance BTCUSDT perpetual"}
def news():
    root=ET.fromstring(get("https://cointelegraph.com/rss"))
    items=[]
    for x in root.findall(".//item")[:30]:
        title=(x.findtext("title") or "").strip()
        link=(x.findtext("link") or "").strip()
        if not title or not link.startswith("https://cointelegraph.com/"): continue
        try:t=int(parsedate_to_datetime(x.findtext("pubDate")).timestamp())
        except Exception:continue
        if not 0<=time.time()-t<172800:continue
        if not any(w in title.lower() for w in ("bitcoin","btc","fed","etf","inflation","crypto","liquidat")):continue
        items.append({"title":title[:240],"url":link[:500],"timestamp":t})
    return {"items":items[:8],"source":"Cointelegraph","timestamp":int(time.time())}
def update(old,now):
    state=dict(old or {}); attempts=dict(state.get("attempts",{})); errors=dict(state.get("errors",{}))
    tasks={"fear":(fear,3600),"funding":(funding,300),"interest":(interest,300),"news":(news,900)}
    due={k:f for k,(f,interval) in tasks.items() if now-attempts.get(k,0)>=interval}
    if not due:return state
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs={k:pool.submit(f) for k,f in due.items()}
        for k,j in jobs.items():
            attempts[k]=now
            try:
                value=j.result()
                if k=="interest":
                    prev=state.get(k) or {}
                    if prev.get("btc",0)>0 and 0<value["timestamp"]-prev.get("timestamp",0)<=900:
                        value["change"]=value["btc"]/prev["btc"]-1
                state[k]=value;errors.pop(k,None)
            except Exception:errors[k]="No disponible"
    state.update(attempts=attempts,errors=errors)
    return state
