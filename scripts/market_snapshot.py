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
  url="https://data-api.binance.vision/api/v3/klines?interval=1m&limit=5&symbol="+symbol
  with urllib.request.urlopen(urllib.request.Request(url,headers={"User-Agent":"RadarMarket/1.0"}),timeout=7) as res: rows=json.load(res)
  out=[]
  for x in rows:
   end=(int(x[6])+1)//1000
   total,buy,count=float(x[5]),float(x[9]),int(x[8])
   if end<=time.time() and end%60==0 and math.isfinite(total) and math.isfinite(buy) and 0<=buy<=total and count>=0:
    out.append({"name":"Binance","pair":symbol,"end":end,"btc":total,"buy_btc":buy,"sell_btc":total-buy,"trades":count})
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
  rows={int(float(x[0])/(1 if name in ("Coinbase","Kraken") else 1000)):float(x[4]) for x in d}
  end=now//60*60-60
  for t in (end,end-60):
   if all(rows.get(t-i*60,0)>0 for i in range(6)):
    return {"name":name,"pair":pair,"end":t+60,"close":rows[t],"change5":rows[t]/rows[t-300]-1}
  raise ValueError("velas incompletas")
 except Exception as e: return {"name":name,"pair":pair,"error":str(e)[:150]}
with concurrent.futures.ThreadPoolExecutor(max_workers=9) as pool:
 price_jobs=[pool.submit(read,item) for item in sources.items()]
 flow_jobs=[pool.submit(flow_read,pair) for pair in FLOW_PAIRS]
 markets=[j.result() for j in price_jobs]
 flows=[row for j in flow_jobs for row in j.result()]
 now=int(time.time())
 ends=[now//60*60,now//60*60-60]
 end=max(ends,key=lambda t:(sum(x["end"]==t for x in flows),t))
 selected=[x for x in flows if x["end"]==end]
 flow={"end":end,"pairs":selected,"expected":len(FLOW_PAIRS),"trades":sum(x["trades"] for x in selected),"btc":sum(x["btc"] for x in selected),"buy_btc":sum(x["buy_btc"] for x in selected),"sell_btc":sum(x["sell_btc"] for x in selected),"scope":"Binance spot, selected BTC pairs only"}
p=Path("market-snapshot.json")
p.write_text(json.dumps({"collected":int(time.time()),"markets":markets,"flow":flow},allow_nan=False),encoding="utf-8")
