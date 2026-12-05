"""Private scheduled DEMO worker; uses only public exchange market data."""
import json, math, os, pathlib, subprocess, sys, tempfile, time
from flask import Flask, jsonify
from google.cloud import firestore
app=Flask(__name__)
project=os.environ["RADAR_PROJECT"]
if not project.startswith("radar-") or project=="contafia-515216":
    raise RuntimeError("Use a separate radar-* Google Cloud project")
db=firestore.Client(project=project)
ref=db.collection("radar_bot").document("demo")
config_ref=db.collection("radar_config").document("demo")
DEFAULT={"enabled":True,"size":100,"stop":2,"target":4}
def read_config(snap):
    if not snap.exists: return DEFAULT.copy()
    c=snap.to_dict()
    if set(c)!=set(DEFAULT) or type(c["enabled"]) is not bool or not all(type(c[k]) in (int,float) and math.isfinite(c[k]) and lo<=c[k]<=hi for k,lo,hi in [("size",1,10000),("stop",0.5,20),("target",0.5,50)]):
        return {**DEFAULT,"enabled":False}
    return c

scripts=pathlib.Path(__file__).resolve().parent.parent/"scripts"

@firestore.transactional
def persist(tx, previous, account, market, minute, config):
    snap=ref.get(transaction=tx)
    current=snap.to_dict() or {}
    if read_config(config_ref.get(transaction=tx))!=config: return False
    if current.get("version",0)!=previous or current.get("minute",0)>=minute:
        return False
    history=account.pop("history",[])
    for i,trade in enumerate(history):
        tx.create(ref.collection("trades").document(f"{minute}-{i}"),trade)
    tx.set(ref,{"version":previous+1,"minute":minute,"account":account,"market":market})
    return True

@app.post("/tick")
def tick():
    minute=int(time.time())//60
    old=ref.get().to_dict() or {}
    config=read_config(config_ref.get())
    if old.get("minute",0)>=minute:
        return jsonify(status="already processed")
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        if old.get("account"):
            (root/"bot-demo.json").write_text(json.dumps({**old["account"],"history":[]}))
        (root/"bot-config.json").write_text(json.dumps(config))
        for name in ("market_snapshot.py","paper_bot.py"):
            subprocess.run([sys.executable,str(scripts/name)],cwd=tmp,check=True,timeout=40)
        account=json.loads((root/"bot-demo.json").read_text())
        market=json.loads((root/"market-snapshot.json").read_text())
        # Independent crypto observations; equities intentionally disconnected.
        try:
            if str(scripts) not in sys.path: sys.path.insert(0,str(scripts))
            from active_ai import update_bitcoin
            account["btc_model_state"]=update_bitcoin(account.get("btc_model_state"),int(time.time()))
            from altcoins import update as alt_update
            alt_update(account,int(time.time()))
            account.pop("alt_error",None)
        except Exception as e:
            account["alt_error"]=type(e).__name__
        try:
            if str(scripts) not in sys.path: sys.path.insert(0,str(scripts))
            from market_context import update as context_update
            account["market_context"]=context_update(account.get("market_context"),int(time.time()))
        except Exception:
            pass
        try:
            if str(scripts) not in sys.path: sys.path.insert(0,str(scripts))
            from event_impact import update as impact_update
            impact_update(account,int(time.time()))
            account.pop("impact_error",None)
        except Exception as e:
            account["impact_error"]=type(e).__name__
        saved=persist(db.transaction(),old.get("version",0),account,market,minute,config)
    return jsonify(status="saved" if saved else "duplicate",minute=minute)

@app.get("/health")
def health():
    return jsonify(service="radar-demo",mode="paper-only")
