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

def macro():
    root=ET.fromstring(get("https://www.federalreserve.gov/feeds/press_monetary.xml"))
    items=[]
    for x in root.findall(".//item")[:8]:
        title=x.findtext("title") or ""; link=x.findtext("link") or ""
        if not title or not link.startswith("https://www.federalreserve.gov/"):continue
        try:t=int(parsedate_to_datetime(x.findtext("pubDate")).timestamp())
        except Exception:continue
        items.append({"title":title[:240],"url":link[:500],"timestamp":t})
    return {"items":items,"timestamp":int(time.time()),"source":"Federal Reserve"}
def transfers():
    rows=json.loads(get("https://mempool.space/api/mempool/recent"))
    if not isinstance(rows,list):raise ValueError()
    large=[{"txid":x["txid"],"btc":int(x["value"])/1e8} for x in rows if int(x["value"])>=100*1e8 and len(x["txid"])==64]
    return {"items":large[:10],"sample":len(rows),"timestamp":int(time.time()),"source":"mempool.space","threshold":100}
def etf():
    # Public HTML, accept only complete numeric fund rows reconciling with total.
    from html.parser import HTMLParser
    from datetime import datetime,timezone
    class Table(HTMLParser):
        def __init__(self):super().__init__();self.rows=[];self.row=None;self.cell=None
        def handle_starttag(self,tag,attrs):
            if tag=="tr":self.row=[]
            elif tag in ("td","th") and self.row is not None:self.cell=[]
        def handle_data(self,d):
            if self.cell is not None:self.cell.append(d)
        def handle_endtag(self,tag):
            if tag in ("td","th") and self.cell is not None:self.row.append("".join(self.cell).strip());self.cell=None
            elif tag=="tr" and self.row is not None:self.rows.append(self.row);self.row=None
    p=Table();p.feed(get("https://farside.co.uk/bitcoin-etf-flow-all-data/").decode("utf-8","replace"))
    candidates=[]
    for row in p.rows:
        if len(row)<10:continue
        try:
            t=None
            for fmt in ("%d %b %Y","%d %b %y","%d %B %Y"):
                try:t=int(datetime.strptime(row[0],fmt).replace(tzinfo=timezone.utc).timestamp());break
                except ValueError:pass
            if t is None or not 0<=time.time()-t<7*86400:continue
            def number(x):
                x=x.replace(",","").strip()
                if x.startswith("(") and x.endswith(")"):x="-"+x[1:-1]
                return float(x)
            vals=[number(x) for x in row[1:]]
            if all(math.isfinite(x) for x in vals) and abs(sum(vals[:-1])-vals[-1])<=max(1.,len(vals)*.1):
                candidates.append((t,vals[-1]))
        except (ValueError,TypeError):continue
    if not candidates:raise ValueError()
    t,v=max(candidates)
    return {"usd":v*1e6,"session":t,"timestamp":int(time.time()),"source":"Farside Investors"}

def liquidations():
    # Short observation window, not a five-minute or global total.
    import websocket
    ws=websocket.create_connection("wss://stream.bybit.com/v5/public/linear",timeout=2)
    start=time.monotonic(); events=[]; subscribed=False
    try:
        ws.send(json.dumps({"op":"subscribe","args":["allLiquidation.BTCUSDT"]}))
        while time.monotonic()-start<3:
            ws.settimeout(max(.05,3-(time.monotonic()-start)))
            try:d=json.loads(ws.recv())
            except websocket.WebSocketTimeoutException:break
            if d.get("op")=="subscribe" and d.get("success"):subscribed=True
            if d.get("topic")!="allLiquidation.BTCUSDT":continue
            subscribed=True
            for x in d.get("data",[]):
                if x.get("s")!="BTCUSDT":continue
                q,p=float(x["v"]),float(x["p"])
                if math.isfinite(q*p) and q>0 and p>0:events.append(q*p)
        if not subscribed:raise ValueError("subscription unconfirmed")
        return {"usd":sum(events),"count":len(events),"seconds":round(time.monotonic()-start,1),"timestamp":int(time.time()),"source":"Bybit BTCUSDT sampled bankruptcy-price notional"}
    finally:ws.close()
def event_tags(state,now):
    import re
    patterns={"conflict":r"\b(war|military|invasion|sanctions|ceasefire|missile)\b","rates":r"\b(interest rates?|rate cut|rate hike|federal funds|monetary policy)\b","inflation":r"\b(inflation|consumer prices|cpi)\b","energy":r"\b(uranium|nuclear|oil|gas supply|energy)\b","trade":r"\b(tariffs?|trade restrictions|export controls)\b"}
    items={}
    for source in ("news","macro","world"):
        for n in (state.get(source) or {}).get("items",[]):
            if not 0<=now-n["timestamp"]<=86400:continue
            tags=[k for k,p in patterns.items() if re.search(p,n["title"],re.I)]
            if tags:items[n["url"]]={**n,"tags":tags,"source":source}
    return sorted(items.values(),key=lambda x:x["timestamp"],reverse=True)[:12]
def world():
    root=ET.fromstring(get("https://feeds.bbci.co.uk/news/world/rss.xml"))
    items=[]
    for x in root.findall(".//item")[:25]:
        title=x.findtext("title") or "";link=x.findtext("link") or ""
        if not title or not link.startswith(("https://www.bbc.com/","https://www.bbc.co.uk/")):continue
        try:t=int(parsedate_to_datetime(x.findtext("pubDate")).timestamp())
        except Exception:continue
        items.append({"title":title[:240],"url":link[:500],"timestamp":t})
    return {"items":items,"timestamp":int(time.time()),"source":"BBC World"}
def update(old,now):
    state=dict(old or {}); attempts=dict(state.get("attempts",{})); errors=dict(state.get("errors",{}))
    tasks={"fear":(fear,3600),"funding":(funding,300),"interest":(interest,300),"news":(news,900),"macro":(macro,3600),"transfers":(transfers,300),"etf":(etf,21600),"liquidations":(liquidations,300),"world":(world,1800)}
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
    state["events"]=event_tags(state,now)
    return state
