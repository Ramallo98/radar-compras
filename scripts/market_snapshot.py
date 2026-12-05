import json, time, urllib.request, concurrent.futures, math
from pathlib import Path
sources={
 "Binance":("BTC/USDT","https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=10"),
 "Coinbase":("BTC/USD","https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60"),
 "Kraken":("BTC/USD","https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1"),
 "OKX":("BTC/USDT","https://www.okx.com/api/v5/market/candles?instId=BTC-USDT&bar=1m&limit=10"),
 "Bybit":("BTC/USDT","https://api.bybit.com/v5/market/kline?category=spot&symbol=BTCUSDT&interval=1&limit=10")}
FLOW_PAIRS=("BTCUSDT","BTCUSDC","BTCEUR","BTCFDUSD")
def flow_read(symbol):
 try:
  url="https://data-api.binance.vision/api/v3/klines?interval=1m&limit="+("70" if symbol=="BTCEUR" else "5")+"&symbol="+symbol
  with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarMarket/1.0"}),timeout=7) as res: rows=json.load(res)
  out=[]
  for x in rows:
   end=(int(x[6])+1)//1000
   total,buy,count=float(x[5]),float(x[9]),int(x[8])
   if end<=time.time() and end%60==0 and math.isfinite(total) and math.isfinite(buy) and 0<=buy<=total and count>=0:
    out.append({"name":"Binance","pair":symbol,"end":end,"btc":total,"buy_btc":buy,"sell_btc":total-buy,"trades":count,"close":float(x[4])})
  return out
 except Exception: return []

def read(item):
 name,(pair,url)=item
 try:
  with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarMarket/1.0"}),timeout=12) as res: d=json.load(res)
  if name=="Kraken": d=next(v for k,v in d["result"].items() if k!="last")
  elif name=="OKX": d=[x for x in d["data"] if x[8]=="1"]
  elif name=="Bybit": d=d["result"]["list"]
  now=int(time.time())
  raw={int(float(x[0])/(1 if name in ("Coinbase","Kraken") else 1000)):x for x in d}
  rows={t:float(x[4]) for t,x in raw.items()}
  volumes=[]
  if name!="Binance":
   for t,x in raw.items():
    if t+60>now or t%60: continue
    try:
     total=float(x[6] if name=="Kraken" else x[5])
     count=int(x[7]) if name=="Kraken" else None
     if math.isfinite(total) and total>=0 and (count is None or count>=0):
      volumes.append({"name":name,"pair":pair,"end":t+60,"btc":total,"trades":count,"buy_btc":None,"sell_btc":None})
    except (ValueError,TypeError,IndexError): pass
  end=now//60*60-60
  for t in (end,end-60):
   if all(rows.get(t-i*60,0)>0 for i in range(6)):
    return {"name":name,"pair":pair,"end":t+60,"close":rows[t],"change5":rows[t]/rows[t-300]-1,"volumes":volumes}
  raise ValueError("velas incompletas")
 except Exception as e: return {"name":name,"pair":pair,"error":str(e)[:150]}
EXTRA={
 "Bitstamp":("BTC/USD","https://www.bitstamp.net/api/v2/ohlc/btcusd/?step=60&limit=5&exclude_current_candle=true"),
 "Bitfinex":("BTC/USD","https://api-pub.bitfinex.com/v2/candles/trade:1m:tBTCUSD/hist?limit=5"),
 "KuCoin":("BTC/USDT","https://api.kucoin.com/api/v1/market/candles?type=1min&symbol=BTC-USDT"),
 "Bitget":("BTC/USDT","https://api.bitget.com/api/v2/spot/market/candles?symbol=BTCUSDT&granularity=1min&limit=5")}
def extra_read(item):
 name,(pair,url)=item
 try:
  with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarMarket/1.0"}),timeout=7) as res: d=json.load(res)
  if name=="Bitstamp": rows=[(int(x["timestamp"]),float(x["volume"])) for x in d["data"]["ohlc"]]
  elif name=="Bitfinex": rows=[(int(x[0])//1000,float(x[5])) for x in d]
  elif name=="KuCoin": rows=[(int(x[0]),float(x[5])) for x in d["data"]]
  else: rows=[(int(x[0])//1000,float(x[5])) for x in d["data"]]
  return [{"name":name,"pair":pair,"end":t+60,"btc":v,"trades":None,"buy_btc":None,"sell_btc":None} for t,v in rows if t%60==0 and t+60<=time.time() and math.isfinite(v) and v>=0]
 except Exception: return []
with concurrent.futures.ThreadPoolExecutor(max_workers=13) as pool:
 price_jobs=[pool.submit(read,item) for item in sources.items()]
 flow_jobs=[pool.submit(flow_read,pair) for pair in FLOW_PAIRS]
 extra_jobs=[pool.submit(extra_read,item) for item in EXTRA.items()]
 markets=[j.result() for j in price_jobs]
 flows=[row for j in flow_jobs+extra_jobs for row in j.result()]
 for m in markets: flows.extend(m.pop("volumes",[]))
 flows=list({(x["name"],x["pair"],x["end"]):x for x in flows}.values())
 now=int(time.time())
 ends=[now//60*60,now//60*60-60]
 end=max(ends,key=lambda t:(sum(x["end"]==t for x in flows),t))
 btc_ai_rows={str(x["end"]):x["close"] for x in flows if x["name"]=="Binance" and x["pair"]=="BTCEUR" and math.isfinite(x.get("close",0)) and x["close"]>0}
 selected=[x for x in flows if x["end"]==end]
 counts=[x for x in selected if x["trades"] is not None]
 directional=[x for x in selected if x["buy_btc"] is not None]
 flow={"end":end,"pairs":selected,"expected":len(FLOW_PAIRS)+len(EXTRA)+len(sources)-1,"trades":sum(x["trades"] for x in counts) if counts else None,"count_pairs":len(counts),"direction_pairs":len(directional),"btc":sum(x["btc"] for x in selected) if selected else None,"buy_btc":sum(x["buy_btc"] for x in directional) if directional else None,"sell_btc":sum(x["sell_btc"] for x in directional) if directional else None,"scope":"Selected BTC spot pairs only"}
p=Path("market-snapshot.json")
p.write_text(json.dumps({"collected":int(time.time()),"markets":markets,"flow":flow,"btc_ai_rows":btc_ai_rows},allow_nan=False),encoding="utf-8")
