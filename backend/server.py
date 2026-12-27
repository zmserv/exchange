"""Flask exchange API and manual order desk."""
from flask import Flask, request, jsonify, render_template_string, redirect, abort, send_from_directory
from decimal import Decimal, DecimalException, ROUND_DOWN
from pathlib import Path
import sqlite3, json, os, re, secrets, time, hmac, string
from functools import wraps

ROOT = Path(__file__).resolve().parent.parent
DB = Path(os.environ.get("EXCHANGE_DB", str(ROOT / "backend" / "exchange.sqlite3")))
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 16384
STATES = {"awaiting_deposit":["confirming","expired","manual_review"],"confirming":["processing","manual_review"],"processing":["completed","manual_review","failed"],"manual_review":["confirming","processing","refunded","failed"],"expired":["manual_review"],"failed":["manual_review"],"completed":[],"refunded":[]}
def db():
    c=sqlite3.connect(DB, timeout=10)
    c.row_factory=sqlite3.Row
    return c
with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS quotes(id TEXT PRIMARY KEY, pair TEXT, amount TEXT, target TEXT, rate TEXT, expires INTEGER);
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, quote_id TEXT UNIQUE, token TEXT, idem TEXT UNIQUE, address TEXT, memo TEXT, email TEXT, status TEXT, created INTEGER, txid TEXT DEFAULT '');
    """)
def uid(): return secrets.token_urlsafe(24)
def now(): return int(time.time())
def err(code, name): return jsonify(error={"code":name}), code
def catalog():
    with (ROOT / "api/v1/rates").open() as f:
        rates=json.load(f, parse_float=Decimal)["result"]
    assets=[{"id":"duco","name":"Duino-Coin","network":"duco","decimals":8}]
    pairs=[]
    with db() as c: overrides=dict(c.execute("SELECT key,value FROM settings").fetchall())
    fee=Decimal(overrides.get("fee","0"))
    for coin, v in rates.items():
        if not re.fullmatch("[a-z0-9]+",coin) or not v.get("listed") or coin=="duco": continue
        assets.append({"id":coin,"name":v.get("name",coin.upper()),"network":coin,"decimals":8})
        for direction, source, target in [("buy","duco",coin),("sell",coin,"duco")]:
            rate=Decimal(overrides.get(coin+"."+direction,str(v.get(direction,0)))) * (1-fee/100)
            if not rate.is_finite() or rate<=0: continue
            minimum=Decimal(str(v.get("min_sell",0)))/rate if direction=="sell" else Decimal(0)
            pairs.append({"id":source+"-"+target,"source":source,"target":target,"rate":str(rate),"min":str(minimum or Decimal("0.00000001")),"max":"1000000000","enabled":True,"notice":v.get("notice",""),"liquidity":v.get("liquidity","")})
    return assets,pairs
@app.get("/")
@app.get("/index.html")
def index(): return redirect("/trade")
@app.get("/css/<path:name>")
def css(name): return send_from_directory(ROOT/"css",name)
@app.get("/v1/assets")
def assets(): return jsonify(assets=catalog()[0])
@app.get("/v1/pairs")
def pairs(): return jsonify(pairs=catalog()[1])
@app.post("/v1/quotes")
def quotes():
    try:
        d=request.get_json()
        p=next((p for p in catalog()[1] if p["id"]==d["pair_id"]),None)
        if not p: return err(400,"PAIR_UNAVAILABLE")
        a=Decimal(str(d["amount"]))
        if not a.is_finite() or not Decimal(p["min"])<=a<=Decimal(p["max"]) or a.as_tuple().exponent < -8: return err(400,"INVALID_AMOUNT")
        rate=Decimal(p["rate"])
        target=(a*rate).quantize(Decimal("0.00000001"),rounding=ROUND_DOWN)
        if target<=0: return err(400,"INVALID_AMOUNT")
        q={"id":uid(),"pair":p["id"],"amount":str(a),"target":str(target),"rate":str(rate),"expires":now()+300}
        with db() as c: c.execute("INSERT INTO quotes VALUES (:id,:pair,:amount,:target,:rate,:expires)",q)
        return jsonify(quote_id=q["id"],pair_id=q["pair"],source_amount=q["amount"],target_amount=q["target"],rate=q["rate"],fees="0",expires_at=q["expires"]),201
    except (ValueError,TypeError,KeyError,DecimalException): return err(400,"INVALID_REQUEST")
@app.post("/v1/orders")
def orders():
    try:
        d=request.get_json(); idem=request.headers.get("Idempotency-Key","")
        address=d.get("destination_address","").strip()
        memo=d.get("destination_memo",""); email=d.get("contact_email","")
        if not 8<=len(idem)<=128 or not 1<=len(address)<=256 or len(memo)>256 or len(email)>254: return err(400,"INVALID_ORDER")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT * FROM orders WHERE idem=?",(idem,)).fetchone()
            if old:
                if (old["quote_id"],old["address"],old["memo"],old["email"])!=(d["quote_id"],address,memo,email): return err(409,"IDEMPOTENCY_CONFLICT")
                return order_response(old["id"],old["token"],old["status"])
            q=c.execute("SELECT * FROM quotes WHERE id=?",(d["quote_id"],)).fetchone()
            if not q or q["expires"]<=now(): return err(409,"QUOTE_EXPIRED")
            if c.execute("SELECT 1 FROM orders WHERE quote_id=?",(q["id"],)).fetchone(): return err(409,"QUOTE_USED")
            oid,token=uid(),uid()
            c.execute("INSERT INTO orders(id,quote_id,token,idem,address,memo,email,status,created) VALUES(?,?,?,?,?,?,?,?,?)",(oid,q["id"],token,idem,address,memo,email,"awaiting_deposit",now()))
        return order_response(oid,token,"awaiting_deposit",201)
    except (ValueError,TypeError,KeyError,AttributeError): return err(400,"INVALID_REQUEST")
def order_response(oid,token,status,code=200):
    return jsonify(order_id=oid,status_token=token,status=status,deposit_instructions="Await operator confirmation before sending funds."),code
@app.get("/v1/orders/<oid>")
def status(oid):
    with db() as c: r=c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not r or not hmac.compare_digest(request.headers.get("Authorization",""),"Bearer "+r["token"]): return err(404,"NOT_FOUND")
    return jsonify(order_id=oid,status=r["status"],txid=r["txid"])
def credentials():
    if os.environ.get("EXCHANGE_ADMIN_PASSWORD"):
        return os.environ.get("EXCHANGE_ADMIN_USERNAME","admin"),os.environ["EXCHANGE_ADMIN_PASSWORD"]
    path=Path(os.environ.get("EXCHANGE_CREDENTIALS",str(DB.parent / ".exchange-admin.json")))
    if not path.exists():
        alphabet=string.ascii_letters+string.digits
        data=["".join(secrets.choice(alphabet) for _ in range(8)) for i in range(2)]
        try:
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w") as f: json.dump(data,f)
        except FileExistsError: pass
    return json.loads(path.read_text())
def admin_auth(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        username,password=credentials()
        auth=request.authorization
        if not password or not auth or auth.username!=username or not hmac.compare_digest(auth.password or "",password):
            return ("Admin authentication required",401,{"WWW-Authenticate":'Basic realm="Exchange admin"'})
        return fn(*args,**kwargs)
    return wrapped
# CSRF token is signed using the operator password; never expose admin over plain HTTP.
def csrf():
    return hmac.new(credentials()[1].encode(),b"exchange-admin-form", "sha256").hexdigest()
@app.route("/admin",methods=["GET","POST"])
@admin_auth
def admin():
    if request.method=="POST":
        if not hmac.compare_digest(request.form.get("csrf",""),csrf()): abort(403)
        if request.form.get("action")=="settings":
            key=request.form.get("key","")
            allowed={"fee"} | {p["target"]+".buy" for p in catalog()[1] if p["source"]=="duco"} | {p["source"]+".sell" for p in catalog()[1] if p["target"]=="duco"}
            try:
                value=Decimal(request.form["value"])
                if key not in allowed or not value.is_finite() or value<0 or (key=="fee" and value>=100): abort(400)
            except (KeyError,DecimalException): abort(400)
            with db() as c: c.execute("INSERT OR REPLACE INTO settings VALUES (?,?)",(key,str(value)))
            return redirect("/admin",code=303)
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            r=c.execute("SELECT * FROM orders WHERE id=?",(request.form.get("id"),)).fetchone()
            s=request.form.get("status")
            if not r or s not in STATES.get(r["status"],[]): abort(409)
            c.execute("UPDATE orders SET status=?,txid=? WHERE id=?",(s,request.form.get("txid","")[:256],r["id"]))
        return redirect("/admin",code=303)
    with db() as c:
        rows=c.execute("SELECT o.*,q.pair,q.amount,q.target FROM orders o JOIN quotes q ON q.id=o.quote_id ORDER BY o.created DESC").fetchall()
    with db() as c: settings=dict(c.execute("SELECT key,value FROM settings").fetchall())
    keys=["fee"]+sorted({(p["target"]+".buy" if p["source"]=="duco" else p["source"]+".sell") for p in catalog()[1]})
    return render_template_string("""<!doctype html><meta charset=utf-8><title>Exchange admin</title><h1>Manual exchange desk</h1><p>Manual order management. Verify deposits and payouts independently.</p><h2>Rates and fees</h2><form method=post><input type=hidden name=csrf value="{{token}}"><input type=hidden name=action value=settings><select name=key>{% for k in keys %}<option value="{{k}}">{{k}} ({{settings.get(k,"default")}})</option>{% endfor %}</select><input name=value required placeholder="Rate or fee %"><button>Save</button></form><h2>Orders</h2>
    {% for r in rows %}<hr><h3>{{r.id}}</h3><p>{{r.pair}}: {{r.amount}} → {{r.target}} | {{r.status}}</p><p>{{r.address}} {{r.memo}} {{r.email}}</p>
    {% if states[r.status] %}<form method=post><input type=hidden name=csrf value="{{token}}"><input type=hidden name=id value="{{r.id}}"><select name=status>{% for s in states[r.status] %}<option>{{s}}</option>{% endfor %}</select><input name=txid placeholder="Transaction reference"><button>Update</button></form>{% endif %}{% endfor %}""",rows=rows,states=STATES,token=csrf(),keys=keys,settings=settings)
if __name__=="__main__": app.run(host="127.0.0.1",port=8080)
