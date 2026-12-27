"""Standalone Flask exchange backend. Runtime data stays inside this directory."""
from flask import Flask, request, jsonify, render_template_string, redirect, abort
from decimal import Decimal, DecimalException, ROUND_DOWN
from pathlib import Path
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from urllib.parse import urlsplit
import sqlite3, json, os, re, secrets, time, hmac

ROOT = Path(__file__).resolve().parent
DB = Path(os.environ.get("EXCHANGE_DB", str(ROOT / "exchange.sqlite3")))
RATES = ROOT / "rates.json"
CONFIG_FILE = ROOT / "config.txt"
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 16384
# Demo-only build: this backend does not process real deposits or payouts.
DEMO_MODE = True
STATES = {"awaiting_deposit":["confirming","expired","manual_review"],"confirming":["processing","manual_review"],"processing":["completed","manual_review","failed"],"manual_review":["confirming","processing","refunded","failed"],"expired":["manual_review"],"failed":["manual_review"],"completed":[],"refunded":[]}
DEFAULT_CONFIG = {"frontendBase":"https://zmserv.github.io/exchange/","apiBase":"https://zmserv.pythonanywhere.com","ratesPath":"v1/pairs"}

def read_config():
    values = DEFAULT_CONFIG.copy()
    if CONFIG_FILE.exists():
        for line in CONFIG_FILE.read_text(encoding="utf-8").splitlines():
            line=line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            k,v=line.split("=",1)
            if k.strip() in values: values[k.strip()]=v.strip()
    return values

def frontend_origin():
    u=urlsplit(read_config().get("frontendBase",""))
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""

def db():
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(DB,timeout=10); c.row_factory=sqlite3.Row
    return c

with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS quotes(id TEXT PRIMARY KEY,pair TEXT,amount TEXT,target TEXT,rate TEXT,expires INTEGER);
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,quote_id TEXT UNIQUE,token TEXT,idem TEXT UNIQUE,from_address TEXT NOT NULL DEFAULT '',address TEXT,memo TEXT,email TEXT,status TEXT,created INTEGER,txid TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
    """)
    columns = {row["name"] for row in c.execute("PRAGMA table_info(orders)")}
    if "from_address" not in columns:
        c.execute("ALTER TABLE orders ADD COLUMN from_address TEXT NOT NULL DEFAULT ''")

def uid(): return secrets.token_urlsafe(24)
def now(): return int(time.time())
def err(code,name): return jsonify(error={"code":name}),code

def read_rates():
    data=json.loads(RATES.read_text(encoding="utf-8"))
    if not isinstance(data.get("result"),dict): raise ValueError("rates.json must contain a result object")
    result=data["result"]
    result.setdefault("duco",{"name":"Duino-Coin","network":"duco","decimals":8,"listed":True,"eur_value":None,"min_amount":0.00000001,"max_amount":1000000000,"liquidity":"HIGH","notice":""})
    for coin,v in result.items():
        v.setdefault("name",coin.upper()); v.setdefault("network",coin); v.setdefault("decimals",8)
        v.setdefault("listed",False); v.setdefault("eur_value",None)
        v.setdefault("min_amount",0.00000001); v.setdefault("max_amount",1000000000)
        v.setdefault("liquidity",""); v.setdefault("notice","")
    return data

def write_rates(data):
    tmp=RATES.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    os.replace(tmp,RATES)

def catalog():
    coins=read_rates()["result"]
    assets=[]
    for coin,v in coins.items():
        if not re.fullmatch(r"[a-z0-9]{2,12}",coin): continue
        eur=v.get("eur_value")
        try: eur_d=Decimal(str(eur)) if eur is not None and str(eur).strip() else None
        except DecimalException: eur_d=None
        valid=eur_d is not None and eur_d.is_finite() and eur_d>0
        assets.append({"id":coin,"name":v.get("name",coin.upper()),"network":v.get("network",coin),"decimals":int(v.get("decimals",8)),"eur_value":str(eur_d) if valid else None,"listed":bool(v.get("listed"))})
    available={a["id"]:a for a in assets if a["listed"] and a["eur_value"]}
    pairs=[]
    for source in available.values():
        for target in available.values():
            if source["id"]==target["id"]: continue
            sv=Decimal(source["eur_value"]); tv=Decimal(target["eur_value"])
            rate=sv/tv
            settings=coins[source["id"]]
            minimum=Decimal(str(settings.get("min_amount",0.00000001)))
            maximum=Decimal(str(settings.get("max_amount",1000000000)))
            pairs.append({"id":source["id"]+"-"+target["id"],"source":source["id"],"target":target["id"],"rate":str(rate),"min":str(minimum),"max":str(maximum),"enabled":True,"notice":settings.get("notice",""),"liquidity":settings.get("liquidity",""),"source_eur":source["eur_value"],"target_eur":target["eur_value"]})
    return assets,pairs

@app.after_request
def cors(response):
    origin=frontend_origin()
    if request.path.startswith("/v1/") and origin and request.headers.get("Origin")==origin:
        response.headers["Access-Control-Allow-Origin"]=origin
        response.headers["Vary"]="Origin"
        response.headers["Access-Control-Allow-Methods"]="GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"]="Content-Type, Authorization, Idempotency-Key"
    return response

@app.get("/")
def index(): return jsonify(service="exchange",status="ok",mode="demo",demo_only=True,setup_required=not admin_exists(),rate_unit="EUR per coin")

def admin_exists():
    with db() as c: return c.execute("SELECT 1 FROM settings WHERE key='admin_username'").fetchone() is not None

@app.get("/v1/assets")
def assets(): return jsonify(assets=catalog()[0],rate_currency="EUR")
@app.get("/v1/pairs")
def pairs(): return jsonify(pairs=catalog()[1],rate_currency="EUR")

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
        return jsonify(quote_id=q["id"],pair_id=q["pair"],source_amount=q["amount"],target_amount=q["target"],rate=q["rate"],rate_currency="EUR reference",fees="0",expires_at=q["expires"]),201
    except (ValueError,TypeError,KeyError,DecimalException,AttributeError): return err(400,"INVALID_REQUEST")

@app.post("/v1/orders")
def orders():
    try:
        d=request.get_json(); idem=request.headers.get("Idempotency-Key","")
        from_address=d.get("from_address","").strip()
        address=d.get("destination_address","").strip()
        memo,email=d.get("destination_memo",""),d.get("contact_email","")
        if not 8<=len(idem)<=128 or not 1<=len(from_address)<=256 or not 1<=len(address)<=256 or len(memo)>256 or len(email)>254: return err(400,"INVALID_ORDER")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            old=c.execute("SELECT * FROM orders WHERE idem=?",(idem,)).fetchone()
            if old:
                if (old["quote_id"],old["from_address"],old["address"],old["memo"],old["email"])!=(d["quote_id"],from_address,address,memo,email): return err(409,"IDEMPOTENCY_CONFLICT")
                return order_response(old["id"],old["token"],old["status"])
            q=c.execute("SELECT * FROM quotes WHERE id=?",(d["quote_id"],)).fetchone()
            if not q or q["expires"]<=now(): return err(409,"QUOTE_EXPIRED")
            if c.execute("SELECT 1 FROM orders WHERE quote_id=?",(q["id"],)).fetchone(): return err(409,"QUOTE_USED")
            oid,token=uid(),uid()
            c.execute("INSERT INTO orders(id,quote_id,token,idem,from_address,address,memo,email,status,created) VALUES(?,?,?,?,?,?,?,?,?,?)",(oid,q["id"],token,idem,from_address,address,memo,email,"awaiting_deposit",now()))
        return order_response(oid,token,"awaiting_deposit",201)
    except (ValueError,TypeError,KeyError,AttributeError): return err(400,"INVALID_REQUEST")

def order_response(oid,token,status,code=200):
    return jsonify(order_id=oid,status_token=token,status=status,mode="demo",deposit_instructions="DEMO ORDER ONLY: do not send real funds. This demo does not process deposits or payouts."),code

@app.get("/v1/orders/lookup")
def lookup_orders():
    coin=request.args.get("coin","").strip().lower()
    address=request.args.get("address","").strip()
    if not re.fullmatch(r"[a-z0-9]{2,12}",coin) or not 1<=len(address)<=256:
        return err(400,"INVALID_LOOKUP")
    with db() as c:
        rows=c.execute("""
            SELECT o.id,o.status,o.created,q.pair,q.amount,q.target
            FROM orders o JOIN quotes q ON q.id=o.quote_id
            WHERE o.status NOT IN (?,?,?,?)
              AND ((substr(q.pair,1,instr(q.pair,'-')-1)=? AND lower(o.from_address)=lower(?))
                OR (substr(q.pair,instr(q.pair,'-')+1)=? AND lower(o.address)=lower(?)))
            ORDER BY o.created DESC LIMIT 50
        """,("completed","failed","expired","refunded",coin,address,coin,address)).fetchall()
    return jsonify(mode="demo",orders=[{"order_id":r["id"],"pair":r["pair"],"source_amount":r["amount"],"target_amount":r["target"],"status":r["status"],"created_at":r["created"]} for r in rows])

@app.get("/v1/orders/<oid>")
def status(oid):
    with db() as c: r=c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not r or not hmac.compare_digest(request.headers.get("Authorization",""),"Bearer "+r["token"]): return err(404,"NOT_FOUND")
    return jsonify(order_id=oid,status=r["status"],txid=r["txid"])

def admin_auth(fn):
    @wraps(fn)
    def wrapped(*args,**kwargs):
        if not admin_exists(): return redirect("/setup")
        auth=request.authorization
        with db() as c:
            row=c.execute("SELECT value FROM settings WHERE key='admin_username'").fetchone()
            hashed=c.execute("SELECT value FROM settings WHERE key='admin_password_hash'").fetchone()
        valid=bool(auth and row and hashed and hmac.compare_digest(auth.username,row["value"]) and check_password_hash(hashed["value"],auth.password or ""))
        if not valid: return ("Admin authentication required",401,{"WWW-Authenticate":'Basic realm="Exchange admin"'})
        return fn(*args,**kwargs)
    return wrapped

def csrf():
    with db() as c: row=c.execute("SELECT value FROM settings WHERE key='csrf_secret'").fetchone()
    return hmac.new((row["value"] if row else "").encode(),b"exchange-admin-form","sha256").hexdigest()

SETUP_HTML="""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>ZMServ · Setup</title><style>body{margin:0;background:#0b1020;color:#eaf0ff;font:16px system-ui;display:grid;min-height:100vh;place-items:center}.card{width:min(440px,calc(100% - 48px));padding:32px;background:#151e33;border:1px solid #293754;border-radius:22px;box-shadow:0 24px 80px #0006}h1{margin-top:0}label{display:block;margin:16px 0 6px;color:#aab8d2}input{box-sizing:border-box;width:100%;padding:13px;border-radius:10px;border:1px solid #344565;background:#0c1426;color:white}button{margin-top:20px;padding:13px 18px;border:0;border-radius:10px;background:#7c6cff;color:white;font-weight:700;cursor:pointer}.error{color:#ff9eaa}</style></head><body><form class=card method=post><h1>Set up your exchange</h1><p>Create the first administrator account. This setup page disables itself after completion.</p><label>Username</label><input name=username minlength=3 maxlength=64 required autocomplete=username><label>Password</label><input type=password name=password minlength=12 required autocomplete=new-password><label>Confirm password</label><input type=password name=confirm minlength=12 required autocomplete=new-password><button>Create admin account</button><p class=error>{{error}}</p></form></body></html>"""

ADMIN_HTML="""<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>ZMServ · Admin</title><style>
:root{color-scheme:dark;--bg:#0b1020;--panel:#141d31;--line:#283653;--muted:#91a1bd;--text:#edf2ff;--accent:#8b7bff;--green:#45d6a0}*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 12% 0%,#25245b 0,transparent 36%),var(--bg);color:var(--text);font:15px/1.5 Inter,ui-sans-serif,system-ui}header{padding:30px max(22px,calc((100vw - 1180px)/2));border-bottom:1px solid var(--line);background:#0b1020b8;backdrop-filter:blur(16px)}header small,.muted{color:var(--muted)}h1{margin:4px 0;font-size:27px}.wrap{max-width:1180px;margin:28px auto;padding:0 20px}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.stat,.panel{background:linear-gradient(145deg,#19243b,#111a2c);border:1px solid var(--line);border-radius:17px;padding:20px}.stat strong{font-size:25px;display:block}.panel{margin-top:18px;overflow:hidden}.panel h2{margin:0 0 5px;font-size:19px}.top{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:16px}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;min-width:920px}th{text-align:left;color:#9eacc6;font-size:12px;text-transform:uppercase;letter-spacing:.08em}td,th{padding:10px 8px;border-bottom:1px solid #283653}input,select{width:100%;min-width:88px;padding:9px 10px;border:1px solid #344665;border-radius:9px;background:#0b1426;color:#edf2ff}input[type=checkbox]{width:auto;min-width:0;accent-color:var(--accent)}button{border:0;border-radius:10px;padding:10px 15px;background:var(--accent);color:white;font-weight:700;cursor:pointer}button.secondary{background:#263653}button:hover{filter:brightness(1.12)}.formgrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px}.field label{display:block;color:var(--muted);font-size:12px;margin:0 0 6px}.field.wide{grid-column:span 2}.actions{display:flex;gap:8px;align-items:center}.pill{display:inline-block;padding:3px 8px;border-radius:20px;background:#183c37;color:#6be0b4;font-size:12px}.order{padding:14px 0;border-top:1px solid var(--line)}.order h3{margin:0 0 4px;font-size:14px;overflow-wrap:anywhere}@media(max-width:760px){.grid{grid-template-columns:1fr}.formgrid{grid-template-columns:repeat(2,minmax(0,1fr))}.wrap{margin:18px auto}.panel{padding:15px}}@media(max-width:430px){.formgrid{grid-template-columns:1fr}.field.wide{grid-column:span 1}}
</style></head><body><header><small>ZMServ / EXCHANGE CONTROL</small><h1>Exchange dashboard</h1><small>DEMO MODE · Manage simulated orders and EUR reference prices. No real deposits or payouts.</small></header><main class=wrap>
<div class=grid><div class=stat><small>Coin catalogue</small><strong>{{rates|length}}</strong><small>Assets configured</small></div><div class=stat><small>Listed coins</small><strong>{{listed}}</strong><small>Visible to customers when EUR price is set</small></div><div class=stat><small>Open orders</small><strong>{{open_orders}}</strong><small>Awaiting operator action</small></div></div>
<section class=panel><div class=top><div><h2>Coin catalogue</h2><div class=muted>Set each coin's value in EUR per 1 coin. Pairs are generated automatically.</div></div><span class=pill>EUR base pricing</span></div>
<form method=post action=/admin/rates><input type=hidden name=csrf value="{{token}}"><div class=scroll><table><thead><tr><th>Coin</th><th>Name</th><th>Listed</th><th>EUR / coin</th><th>Network</th><th>Decimals</th><th>Min amount</th><th>Max amount</th><th>Liquidity</th><th>Notice</th></tr></thead><tbody>
{% for coin,v in rates.items() %}<tr><td><b>{{coin|upper}}</b></td><td><input name="name_{{coin}}" value="{{v.get('name',coin)}}" maxlength=64></td><td><input type=checkbox name="listed_{{coin}}" {% if v.get('listed') %}checked{% endif %}></td><td><input name="eur_{{coin}}" value="{{v.get('eur_value') if v.get('eur_value') is not none else ''}}" placeholder="e.g. 0.025" inputmode=decimal></td><td><input name="network_{{coin}}" value="{{v.get('network',coin)}}" maxlength=32></td><td><input name="decimals_{{coin}}" value="{{v.get('decimals',8)}}" type=number min=0 max=18></td><td><input name="min_{{coin}}" value="{{v.get('min_amount',0.00000001)}}" inputmode=decimal></td><td><input name="max_{{coin}}" value="{{v.get('max_amount',1000000000)}}" inputmode=decimal></td><td><input name="liquidity_{{coin}}" value="{{v.get('liquidity','')}}" maxlength=32></td><td><input name="notice_{{coin}}" value="{{v.get('notice','')}}" maxlength=500></td></tr>{% endfor %}
</tbody></table></div><p class=muted>Coins with no positive EUR value are automatically excluded from exchange pairs, even if listed.</p><button>Save coin settings</button></form></section>
<section class=panel><h2>Add a coin</h2><p class=muted>New coins start unlisted. Enter a real EUR value before enabling them.</p><form method=post action=/admin/coins><input type=hidden name=csrf value="{{token}}"><div class=formgrid>
<div class=field><label>Coin ID / ticker</label><input name=id placeholder="xmg" pattern="[a-z0-9]{2,12}" required></div><div class=field><label>Display name</label><input name=name placeholder="Coin Magi" maxlength=64 required></div><div class=field><label>EUR value per coin</label><input name=eur_value placeholder="0.025" inputmode=decimal></div><div class=field><label>Network</label><input name=network placeholder="xmg" maxlength=32></div><div class=field><label>Decimals</label><input name=decimals type=number min=0 max=18 value=8></div><div class=field><label>Minimum amount</label><input name=min_amount value="0.00000001" inputmode=decimal></div><div class=field><label>Maximum amount</label><input name=max_amount value="1000000000" inputmode=decimal></div><div class=field><label>Liquidity label</label><input name=liquidity placeholder="LOW / HIGH"></div><div class="field wide"><label>Address validation prefix (optional)</label><input name=prefix placeholder="e.g. 9 or xmg_"></div><div class=field><label>Address length (optional)</label><input name=address_length type=number min=1 max=256 placeholder="34"></div></div><p><button>Add coin</button></p></form></section>
<section class=panel><h2>Orders</h2><p class=muted>Review incoming orders and update their status manually.</p>{% for r in rows %}<div class=order><h3>{{r.id}}</h3><div>{{r.pair}} · {{r.amount}} → {{r.target}} · <span class=pill>{{r.status}}</span></div><div class=muted><b>Sender wallet:</b> {{r.from_address}}<br><b>Destination wallet:</b> {{r.address}}<br><b>Memo:</b> {{r.memo or "—"}} · <b>Email:</b> {{r.email or "—"}}</div>{% if states[r.status] %}<form class=actions method=post action=/admin/order><input type=hidden name=csrf value="{{token}}"><input type=hidden name=id value="{{r.id}}"><select name=status>{% for s in states[r.status] %}<option>{{s}}</option>{% endfor %}</select><input name=txid placeholder="Transaction reference"><button>Update</button></form>{% endif %}</div>{% else %}<p class=muted>No orders yet.</p>{% endfor %}</section>
</main></body></html>"""

@app.route("/setup",methods=["GET","POST"])
def setup():
    if admin_exists(): return ("Setup is already complete.",403)
    error=""
    if request.method=="POST":
        username=request.form.get("username","").strip(); password=request.form.get("password","")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}",username): error="Username must be 3–64 letters, numbers, dots, underscores or hyphens."
        elif len(password)<12: error="Use a password with at least 12 characters."
        elif password!=request.form.get("confirm",""): error="Passwords do not match."
        else:
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM settings WHERE key='admin_username'").fetchone(): return ("Setup is already complete.",403)
                c.executemany("INSERT INTO settings(key,value) VALUES(?,?)",[("admin_username",username),("admin_password_hash",generate_password_hash(password)),("csrf_secret",secrets.token_hex(32))])
            return redirect("/admin")
    return render_template_string(SETUP_HTML,error=error)

@app.route("/admin/rates",methods=["POST"])
@admin_auth
def save_rates():
    if not hmac.compare_digest(request.form.get("csrf",""),csrf()): abort(403)
    data=read_rates()
    for coin,v in data["result"].items():
        if not re.fullmatch(r"[a-z0-9]{2,12}",coin): continue
        try:
            raw=request.form.get("eur_"+coin,"").strip()
            eur=Decimal(raw) if raw else None
            if eur is not None and (not eur.is_finite() or eur<=0): raise ValueError()
            minimum=Decimal(request.form.get("min_"+coin,str(v.get("min_amount",0.00000001))))
            maximum=Decimal(request.form.get("max_"+coin,str(v.get("max_amount",1000000000))))
            if not minimum.is_finite() or not maximum.is_finite() or minimum<=0 or maximum<minimum: raise ValueError()
            decimals=int(request.form.get("decimals_"+coin,str(v.get("decimals",8))))
            if not 0<=decimals<=18: raise ValueError()
        except (ValueError,DecimalException): abort(400,"Invalid EUR value or limits for "+coin)
        v.update(name=request.form.get("name_"+coin,v.get("name",coin))[:64],eur_value=float(eur) if eur is not None else None,listed=request.form.get("listed_"+coin)=="on",network=request.form.get("network_"+coin,coin)[:32],decimals=decimals,min_amount=float(minimum),max_amount=float(maximum),liquidity=request.form.get("liquidity_"+coin,"")[:32],notice=request.form.get("notice_"+coin,"")[:500])
    write_rates(data)
    return redirect("/admin",code=303)

@app.route("/admin/coins",methods=["POST"])
@admin_auth
def add_coin():
    if not hmac.compare_digest(request.form.get("csrf",""),csrf()): abort(403)
    coin=request.form.get("id","").strip().lower()
    name=request.form.get("name","").strip()
    if not re.fullmatch(r"[a-z0-9]{2,12}",coin) or not name: abort(400,"Invalid coin ID or name")
    data=read_rates()
    if coin in data["result"]: abort(409,"Coin already exists")
    try:
        raw=request.form.get("eur_value","").strip()
        eur=Decimal(raw) if raw else None
        if eur is not None and (not eur.is_finite() or eur<=0): raise ValueError()
        minimum=Decimal(request.form.get("min_amount","0.00000001"))
        maximum=Decimal(request.form.get("max_amount","1000000000"))
        decimals=int(request.form.get("decimals","8"))
        if not minimum.is_finite() or not maximum.is_finite() or minimum<=0 or maximum<minimum or not 0<=decimals<=18: raise ValueError()
    except (ValueError,DecimalException): abort(400,"Invalid EUR value, decimals or amount limits")
    entry={"name":name[:64],"network":request.form.get("network",coin)[:32],"decimals":decimals,"listed":False,"eur_value":float(eur) if eur is not None else None,"min_amount":float(minimum),"max_amount":float(maximum),"liquidity":request.form.get("liquidity","")[:32],"notice":""}
    prefix=request.form.get("prefix","").strip()
    length=request.form.get("address_length","").strip()
    if prefix or length:
        entry["address"]={}
        if prefix: entry["address"]["prefix"]=prefix[:32]
        if length:
            try: entry["address"]["length"]=int(length)
            except ValueError: abort(400,"Invalid address length")
    data["result"][coin]=entry
    write_rates(data)
    return redirect("/admin",code=303)

@app.route("/admin/order",methods=["POST"])
@admin_auth
def update_order():
    if not hmac.compare_digest(request.form.get("csrf",""),csrf()): abort(403)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        r=c.execute("SELECT * FROM orders WHERE id=?",(request.form.get("id"),)).fetchone()
        s=request.form.get("status")
        if not r or s not in STATES.get(r["status"],[]): abort(409)
        c.execute("UPDATE orders SET status=?,txid=? WHERE id=?",(s,request.form.get("txid","")[:256],r["id"]))
    return redirect("/admin",code=303)

@app.route("/admin",methods=["GET"])
@admin_auth
def admin():
    with db() as c:
        rows=c.execute("SELECT o.*,q.pair,q.amount,q.target FROM orders o JOIN quotes q ON q.id=o.quote_id ORDER BY o.created DESC").fetchall()
    rates=read_rates()["result"]
    listed=sum(1 for v in rates.values() if v.get("listed") and v.get("eur_value") and float(v["eur_value"])>0)
    open_orders=sum(1 for r in rows if r["status"] not in ("completed","failed","expired","refunded"))
    return render_template_string(ADMIN_HTML,rows=rows,states=STATES,token=csrf(),rates=rates,listed=listed,open_orders=open_orders)

if __name__=="__main__": app.run(host="127.0.0.1",port=8080)
