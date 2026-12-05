"""Private scheduled DEMO worker; uses only public exchange market data."""
import json, os, pathlib, subprocess, sys, tempfile, time
from flask import Flask, jsonify
from google.cloud import firestore
app=Flask(__name__)
project=os.environ["RADAR_PROJECT"]
if not project.startswith("radar-") or project=="contafia-515216":
    raise RuntimeError("Use a separate radar-* Google Cloud project")
db=firestore.Client(project=project)
ref=db.collection("radar_bot").document("demo")
scripts=pathlib.Path(__file__).resolve().parent.parent/"scripts"

@firestore.transactional
def persist(tx, previous, account, market, minute):
    snap=ref.get(transaction=tx)
    current=snap.to_dict() or {}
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
    if old.get("minute",0)>=minute:
        return jsonify(status="already processed")
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp)
        if old.get("account"):
            (root/"bot-demo.json").write_text(json.dumps({**old["account"],"history":[]}))
        for name in ("market_snapshot.py","paper_bot.py"):
            subprocess.run([sys.executable,str(scripts/name)],cwd=tmp,check=True,timeout=40)
        account=json.loads((root/"bot-demo.json").read_text())
        market=json.loads((root/"market-snapshot.json").read_text())
        saved=persist(db.transaction(),old.get("version",0),account,market,minute)
    return jsonify(status="saved" if saved else "duplicate",minute=minute)

@app.get("/health")
def health():
    return jsonify(service="radar-demo",mode="paper-only")
