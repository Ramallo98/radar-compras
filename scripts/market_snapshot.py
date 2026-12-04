import json, time, urllib.request, concurrent.futures
from pathlib import Path
sources={
 "Binance":("BTC/USDT","https://data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=1m&limit=10"),
 "Coinbase":("BTC/USD","https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=60"),
 "Kraken":("BTC/USD","https://api.kraken.com/0/public/OHLC?pair=XBTUSD&interval=1"),
 "OKX":("BTC/USDT","https://www.okx.com/api/v5/market/candles?instId=BTC-USDT&bar=1m&limit=10"),
 "Bybit":("BTC/USDT","https://api.bybit.com/v5/market/kline?category=spot&symbol=BTCUSDT&interval=1&limit=10")}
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
with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool: markets=list(pool.map(read,sources.items()))
p=Path("market-snapshot.json")
p.write_text(json.dumps({"collected":int(time.time()),"markets":markets},allow_nan=False),encoding="utf-8")
