"""Self-contained Flask exchange backend. All runtime files live beside this module."""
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
STATES = {"awaiting_deposit":["confirming","expired","manual_review"],"confirming":["processing","manual_review"],"processing":["completed","manual_review","failed"],"manual_review":["confirming","processing","refunded","failed"],"expired":["manual_review"],"failed":["manual_review"],"completed":[],"refunded":[]}

DEFAULT_CONFIG = {
    "frontendBase": "https://zmserv.github.io/exchange/",
    "apiBase": "",
    "ratesPath": "api/v1/rates"
}
def read_config():
    values = DEFAULT_CONFIG.copy()
    if CONFIG_FILE.exists():
        for line in CONFIG_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            key, value = line.split("=", 1)
            if key.strip() in values: values[key.strip()] = value.strip()
    return values

def frontend_origin():
    base = read_config().get("frontendBase", "")
    u = urlsplit(base)
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""

def db():
    DB.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=10)
    c.row_factory = sqlite3.Row
    return c

with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS quotes(id TEXT PRIMARY KEY, pair TEXT, amount TEXT, target TEXT, rate TEXT, expires INTEGER);
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, quote_id TEXT UNIQUE, token TEXT, idem TEXT UNIQUE, address TEXT, memo TEXT, email TEXT, status TEXT, created INTEGER, txid TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
    """)

def uid(): return secrets.token_urlsafe(24)
def now(): return int(time.time())
def err(code, name): return jsonify(error={"code":name}), code

def admin_exists():
    with db() as c:
        return c.execute("SELECT 1 FROM settings WHERE key='admin_username'").fetchone() is not None

def catalog():
    with RATES.open(encoding="utf-8") as f:
        rates = json.load(f)["result"]
    assets = [{"id":"duco","name":"Duino-Coin","network":"duco","decimals":8}]
    pairs = []
    for coin, v in rates.items():
        if not re.fullmatch(r"[a-z0-9]+", coin) or not v.get("listed") or coin == "duco": continue
        assets.append({"id":coin,"name":v.get("name",coin.upper()),"network":coin,"decimals":8})
        for source, target, key in [("duco",coin,"buy"),(coin,"duco","sell")]:
            rate = Decimal(str(v.get(key, 0)))
            if not rate.is_finite() or rate <= 0: continue
            minimum = Decimal(str(v.get("min_sell",0))) if key == "sell" else Decimal(0)
            pairs.append({"id":source+"-"+target,"source":source,"target":target,"rate":str(rate),"min":str(minimum or Decimal("0.00000001")),"max":"1000000000","enabled":True,"notice":v.get("notice",""),"liquidity":v.get("liquidity","")})
    return assets, pairs

@app.after_request
def cors(response):
    origin = frontend_origin()
    if request.path.startswith("/v1/") and origin and request.headers.get("Origin") == origin:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Vary"] = "Origin"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, Idempotency-Key"
    return response

@app.get("/")
def index(): return jsonify(service="exchange", status="ok", setup_required=not admin_exists())

@app.get("/v1/assets")
def assets(): return jsonify(assets=catalog()[0])
@app.get("/v1/pairs")
def pairs(): return jsonify(pairs=catalog()[1])

@app.post("/v1/quotes")
def quotes():
    try:
        d = request.get_json()
        p = next((p for p in catalog()[1] if p["id"] == d["pair_id"]), None)
        if not p: return err(400,"PAIR_UNAVAILABLE")
        a = Decimal(str(d["amount"]))
        if not a.is_finite() or not Decimal(p["min"]) <= a <= Decimal(p["max"]) or a.as_tuple().exponent < -8: return err(400,"INVALID_AMOUNT")
        rate = Decimal(p["rate"])
        target = (a * rate).quantize(Decimal("0.00000001"), rounding=ROUND_DOWN)
        if target <= 0: return err(400,"INVALID_AMOUNT")
        q = {"id":uid(),"pair":p["id"],"amount":str(a),"target":str(target),"rate":str(rate),"expires":now()+300}
        with db() as c: c.execute("INSERT INTO quotes VALUES (:id,:pair,:amount,:target,:rate,:expires)", q)
        return jsonify(quote_id=q["id"],pair_id=q["pair"],source_amount=q["amount"],target_amount=q["target"],rate=q["rate"],fees="0",expires_at=q["expires"]),201
    except (ValueError,TypeError,KeyError,DecimalException,AttributeError): return err(400,"INVALID_REQUEST")

@app.post("/v1/orders")
def orders():
    try:
        d = request.get_json()
        idem = request.headers.get("Idempotency-Key","")
        address = d.get("destination_address","").strip()
        memo, email = d.get("destination_memo",""), d.get("contact_email","")
        if not 8 <= len(idem) <= 128 or not 1 <= len(address) <= 256 or len(memo)>256 or len(email)>254: return err(400,"INVALID_ORDER")
        with db() as c:
            c.execute("BEGIN IMMEDIATE")
            old = c.execute("SELECT * FROM orders WHERE idem=?", (idem,)).fetchone()
            if old:
                if (old["quote_id"],old["address"],old["memo"],old["email"]) != (d["quote_id"],address,memo,email): return err(409,"IDEMPOTENCY_CONFLICT")
                return order_response(old["id"],old["token"],old["status"])
            q = c.execute("SELECT * FROM quotes WHERE id=?", (d["quote_id"],)).fetchone()
            if not q or q["expires"] <= now(): return err(409,"QUOTE_EXPIRED")
            if c.execute("SELECT 1 FROM orders WHERE quote_id=?", (q["id"],)).fetchone(): return err(409,"QUOTE_USED")
            oid, token = uid(), uid()
            c.execute("INSERT INTO orders(id,quote_id,token,idem,address,memo,email,status,created) VALUES(?,?,?,?,?,?,?,?,?)",(oid,q["id"],token,idem,address,memo,email,"awaiting_deposit",now()))
        return order_response(oid,token,"awaiting_deposit",201)
    except (ValueError,TypeError,KeyError,AttributeError): return err(400,"INVALID_REQUEST")

def order_response(oid, token, status, code=200):
    return jsonify(order_id=oid,status_token=token,status=status,deposit_instructions="Await operator confirmation before sending funds."),code

@app.get("/v1/orders/<oid>")
def status(oid):
    with db() as c: r = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not r or not hmac.compare_digest(request.headers.get("Authorization",""),"Bearer "+r["token"]): return err(404,"NOT_FOUND")
    return jsonify(order_id=oid,status=r["status"],txid=r["txid"])

def admin_auth(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not admin_exists(): return redirect("/setup")
        auth = request.authorization
        with db() as c:
            row = c.execute("SELECT value FROM settings WHERE key='admin_username'").fetchone()
            hashed = c.execute("SELECT value FROM settings WHERE key='admin_password_hash'").fetchone()
        valid = bool(auth and row and hashed and hmac.compare_digest(auth.username, row["value"]) and check_password_hash(hashed["value"], auth.password or ""))
        if not valid:
            return ("Admin authentication required",401,{"WWW-Authenticate":'Basic realm="Exchange admin"'})
        return fn(*args, **kwargs)
    return wrapped

def csrf():
    with db() as c:
        row = c.execute("SELECT value FROM settings WHERE key='csrf_secret'").fetchone()
    secret = row["value"] if row else ""
    return hmac.new(secret.encode(), b"exchange-admin-form", "sha256").hexdigest()

SETUP_HTML = """<!doctype html><meta charset=utf-8><title>Exchange setup</title><h1>Initial admin setup</h1><p>Create the administrator account. This page disables itself after setup.</p>
<form method=post><label>Username <input name=username minlength=3 maxlength=64 required autocomplete=username></label><p><label>Password <input type=password name=password minlength=12 required autocomplete=new-password></label></p><p><label>Confirm password <input type=password name=confirm minlength=12 required autocomplete=new-password></label></p><button>Create admin account</button></form><p>{{error}}</p>"""

@app.route("/setup", methods=["GET","POST"])
def setup():
    if admin_exists(): return ("Setup is already complete.", 403)
    error = ""
    if request.method == "POST":
        username = request.form.get("username","").strip()
        password = request.form.get("password","")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", username): error = "Username must be 3–64 letters, numbers, dots, underscores or hyphens."
        elif len(password) < 12: error = "Use a password with at least 12 characters."
        elif password != request.form.get("confirm",""): error = "Passwords do not match."
        else:
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM settings WHERE key='admin_username'").fetchone(): return ("Setup is already complete.",403)
                c.executemany("INSERT INTO settings(key,value) VALUES(?,?)", [
                    ("admin_username", username),
                    ("admin_password_hash", generate_password_hash(password)),
                    ("csrf_secret", secrets.token_hex(32))
                ])
            return redirect("/admin")
    return render_template_string(SETUP_HTML, error=error)

ADMIN_HTML = """<!doctype html><meta charset=utf-8><title>Exchange admin</title><h1>Exchange administration</h1>
<h2>Rates</h2><p>Rates are saved to rates.json inside this backend directory. Buy = DUCO to asset; sell = asset to DUCO.</p>
<form method=post action=/admin/rates><input type=hidden name=csrf value="{{token}}"><table border=1 cellpadding=6><tr><th>Asset</th><th>Listed</th><th>Buy rate</th><th>Sell rate</th><th>Minimum sell</th><th>Liquidity</th><th>Notice</th></tr>
{% for coin,v in rates.items() %}<tr><td>{{coin}} — {{v.get('name',coin)}}</td><td><input type=checkbox name="listed_{{coin}}" {% if v.get('listed') %}checked{% endif %}></td><td><input name="buy_{{coin}}" value="{{v.get('buy',0)}}" size=14></td><td><input name="sell_{{coin}}" value="{{v.get('sell',0)}}" size=14></td><td><input name="min_sell_{{coin}}" value="{{v.get('min_sell',0)}}" size=14></td><td><input name="liquidity_{{coin}}" value="{{v.get('liquidity','')}}" size=10></td><td><input name="notice_{{coin}}" value="{{v.get('notice','')}}" size=35></td></tr>{% endfor %}</table><p><button>Save rates</button></p></form>
<h2>Orders</h2>{% for r in rows %}<hr><h3>{{r.id}}</h3><p>{{r.pair}}: {{r.amount}} → {{r.target}} | {{r.status}}</p><p>{{r.address}} {{r.memo}} {{r.email}}</p>
{% if states[r.status] %}<form method=post action=/admin/order><input type=hidden name=csrf value="{{token}}"><input type=hidden name=id value="{{r.id}}"><select name=status>{% for s in states[r.status] %}<option>{{s}}</option>{% endfor %}</select><input name=txid placeholder="Transaction reference"><button>Update order</button></form>{% endif %}{% endfor %}"""

@app.route("/admin/rates", methods=["POST"])
@admin_auth
def save_rates():
    if not hmac.compare_digest(request.form.get("csrf",""), csrf()): abort(403)
    data = json.loads(RATES.read_text(encoding="utf-8"))
    for coin, v in data["result"].items():
        if not re.fullmatch(r"[a-z0-9]+", coin): continue
        try:
            for field in ("buy","sell","min_sell"):
                value = Decimal(request.form.get(f"{field}_{coin}", str(v.get(field,0))))
                if not value.is_finite() or value < 0: raise ValueError()
                v[field] = float(value)
        except (ValueError, DecimalException): abort(400, "Invalid rate for "+coin)
        v["listed"] = request.form.get("listed_"+coin) == "on"
        v["liquidity"] = request.form.get("liquidity_"+coin,"")[:32]
        v["notice"] = request.form.get("notice_"+coin,"")[:500]
    tmp = RATES.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    os.replace(tmp, RATES)
    return redirect("/admin", code=303)

@app.route("/admin/order", methods=["POST"])
@admin_auth
def update_order():
    if not hmac.compare_digest(request.form.get("csrf",""), csrf()): abort(403)
    with db() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM orders WHERE id=?", (request.form.get("id"),)).fetchone()
        s = request.form.get("status")
        if not r or s not in STATES.get(r["status"], []): abort(409)
        c.execute("UPDATE orders SET status=?,txid=? WHERE id=?", (s,request.form.get("txid","")[:256],r["id"]))
    return redirect("/admin", code=303)

@app.route("/admin", methods=["GET"])
@admin_auth
def admin():
    with db() as c:
        rows = c.execute("SELECT o.*,q.pair,q.amount,q.target FROM orders o JOIN quotes q ON q.id=o.quote_id ORDER BY o.created DESC").fetchall()
    rates = json.loads(RATES.read_text(encoding="utf-8"))["result"]
    return render_template_string(ADMIN_HTML, rows=rows, states=STATES, token=csrf(), rates=rates)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080)
