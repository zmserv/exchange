"""Local manual exchange prototype. Python 3.10+, no dependencies."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
import json, sqlite3, secrets, time, decimal, html, os

DB = os.path.join(os.path.dirname(__file__), "exchange.sqlite3")
ASSETS = [
    {"id":"duco","name":"Duino-Coin","network":"duco","decimals":8},
    {"id":"xmg","name":"Coin Magi","network":"xmg","decimals":8},
    {"id":"btc","name":"Bitcoin","network":"bitcoin","decimals":8},
]
# Demo rates only, target units per source unit. Enable reverse explicitly.
PAIRS = [
    {"id":"duco-xmg","source":"duco","target":"xmg","min":"100","max":"10000","rate":"0.001","enabled":True,"notice":"Demo rate"},
    {"id":"xmg-duco","source":"xmg","target":"duco","min":"1","max":"10","rate":"900","enabled":True,"notice":"Demo rate"},
]
STATES = {
    "awaiting_deposit":["confirming","expired","manual_review"],
    "confirming":["processing","manual_review"],
    "processing":["completed","manual_review","failed"],
    "manual_review":["confirming","processing","refunded","failed"],
    "expired":["manual_review"], "failed":["manual_review"],
    "completed":[], "refunded":[]
}
def db():
    c=sqlite3.connect(DB, timeout=10)
    c.row_factory=sqlite3.Row
    return c
with db() as c:
    c.executescript("""
    CREATE TABLE IF NOT EXISTS quotes(id TEXT PRIMARY KEY, pair TEXT, amount TEXT, target TEXT, rate TEXT, expires INTEGER);
    CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY, quote_id TEXT UNIQUE, token TEXT, idem TEXT UNIQUE, address TEXT, memo TEXT, email TEXT, status TEXT, created INTEGER, txid TEXT DEFAULT '');
    """)
def uid(): return secrets.token_urlsafe(24)
def now(): return int(time.time())
def pair(pid): return next((p for p in PAIRS if p["id"]==pid and p["enabled"]),None)
def quote_data(q):
    return {"quote_id":q["id"],"pair_id":q["pair"],"source_amount":q["amount"],"target_amount":q["target"],"rate":q["rate"],"fees":"0","expires_at":q["expires"]}
def esc(x): return html.escape(str(x),quote=True)
class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, kind="application/json"):
        raw=(json.dumps(body) if kind=="application/json" else body).encode()
        self.send_response(code); self.send_header("Content-Type",kind+"; charset=utf-8")
        self.send_header("Cache-Control","no-store"); self.end_headers(); self.wfile.write(raw)
    def err(self, code, name): self.send(code,{"error":{"code":name}})
    def body(self):
        n=int(self.headers.get("Content-Length","0"))
        if n<1 or n>16384: raise ValueError()
        d=json.loads(self.rfile.read(n))
        if not isinstance(d,dict): raise ValueError()
        return d
    def do_GET(self):
        path=urlparse(self.path).path
        if path=="/v1/assets": return self.send(200,{"assets":ASSETS})
        if path=="/v1/pairs": return self.send(200,{"pairs":PAIRS})
        if path=="/admin":
            with db() as c: rows=c.execute("SELECT * FROM orders ORDER BY created DESC").fetchall()
            out=["<!doctype html><meta charset=utf-8><title>ZMServ manual desk</title><h1>Manual exchange desk</h1><p>Local prototype. No transfers are executed.</p>"]
            for r in rows:
                out.append("<section><hr><h3>"+esc(r["id"])+"</h3><p>"+esc(r["status"])+" · "+esc(r["address"])+" · "+esc(r["memo"])+" · "+esc(r["email"])+"</p>")
                with db() as c: q=c.execute("SELECT * FROM quotes WHERE id=?",(r["quote_id"],)).fetchone()
                if q: out.append("<p>"+esc(q["pair"])+" : "+esc(q["amount"])+" → "+esc(q["target"])+"</p>")
                out.append('<form method="post" action="/admin/update"><input type="hidden" name="id" value="'+esc(r["id"])+'"><select name="status">')
                for s in STATES[r["status"]]: out.append('<option>'+esc(s)+'</option>')
                out.append('</select><input name="txid" placeholder="Transaction reference"><button>Update</button></form></section>')
            return self.send(200,"".join(out),"text/html")
        if path.startswith("/v1/orders/"):
            with db() as c: r=c.execute("SELECT * FROM orders WHERE id=?",(path.split("/")[-1],)).fetchone()
            if not r or not secrets.compare_digest(self.headers.get("Authorization",""),"Bearer "+r["token"]): return self.err(404,"NOT_FOUND")
            return self.send(200,{"order_id":r["id"],"status":r["status"],"txid":r["txid"]})
        self.err(404,"NOT_FOUND")
    def do_POST(self):
        path=urlparse(self.path).path
        try:
            if path=="/admin/update":
                from urllib.parse import parse_qs
                n=int(self.headers.get("Content-Length","0"))
                if not 0<n<4096: raise ValueError()
                # Local-only form: reject cross-origin browser submissions.
                origin=self.headers.get("Origin")
                if origin != "http://127.0.0.1:8080": return self.err(403,"LOCAL_ONLY")
                d=parse_qs(self.rfile.read(n).decode()); oid=d["id"][0]; status=d["status"][0]
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    r=c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
                    if not r or status not in STATES[r["status"]]: return self.err(409,"INVALID_TRANSITION")
                    c.execute("UPDATE orders SET status=?,txid=? WHERE id=?",(status,d.get("txid",[""])[0][:256],oid))
                self.send_response(303); self.send_header("Location","/admin"); self.end_headers(); return
            d=self.body()
            if path=="/v1/quotes":
                p=pair(d.get("pair_id"))
                if not p: return self.err(400,"PAIR_UNAVAILABLE")
                a=decimal.Decimal(str(d["amount"]))
                if not a.is_finite() or not decimal.Decimal(p["min"])<=a<=decimal.Decimal(p["max"]) or a.as_tuple().exponent < -8: return self.err(400,"INVALID_AMOUNT")
                rate=decimal.Decimal(p["rate"]); target=(a*rate).quantize(decimal.Decimal("0.00000001"),rounding=decimal.ROUND_DOWN)
                q={"id":uid(),"pair":p["id"],"amount":str(a),"target":str(target),"rate":str(rate),"expires":now()+300}
                with db() as c: c.execute("INSERT INTO quotes VALUES (:id,:pair,:amount,:target,:rate,:expires)",q)
                return self.send(201,quote_data(q))
            if path=="/v1/orders":
                idem=self.headers.get("Idempotency-Key","")
                address=d.get("destination_address","").strip()
                if not 8<=len(idem)<=128 or not 1<=len(address)<=256: return self.err(400,"INVALID_ORDER")
                with db() as c:
                    c.execute("BEGIN IMMEDIATE")
                    old=c.execute("SELECT * FROM orders WHERE idem=?",(idem,)).fetchone()
                    if old:
                        if old["quote_id"]!=d["quote_id"] or old["address"]!=address or old["memo"]!=d.get("destination_memo","") or old["email"]!=d.get("contact_email",""): return self.err(409,"IDEMPOTENCY_CONFLICT")
                        return self.send(200,{"order_id":old["id"],"status_token":old["token"],"status":old["status"],"deposit_instructions":"Contact the operator; demo only."})
                    q=c.execute("SELECT * FROM quotes WHERE id=?",(d["quote_id"],)).fetchone()
                    if not q or q["expires"]<=now(): return self.err(409,"QUOTE_EXPIRED")
                    if c.execute("SELECT 1 FROM orders WHERE quote_id=?",(q["id"],)).fetchone(): return self.err(409,"QUOTE_USED")
                    oid=uid(); token=uid()
                    c.execute("INSERT INTO orders(id,quote_id,token,idem,address,memo,email,status,created) VALUES(?,?,?,?,?,?,?,?,?)",(oid,q["id"],token,idem,address,str(d.get("destination_memo",""))[:256],str(d.get("contact_email",""))[:254],"awaiting_deposit",now()))
                return self.send(201,{"order_id":oid,"status_token":token,"status":"awaiting_deposit","deposit_instructions":"Contact the operator; demo only."})
            return self.err(404,"NOT_FOUND")
        except (ValueError, KeyError, TypeError, decimal.DecimalException):
            return self.err(400,"INVALID_REQUEST")
    def log_message(self,*args): pass
if __name__=="__main__":
    print("Local demo: http://127.0.0.1:8080/admin")
    ThreadingHTTPServer(("127.0.0.1",8080),Handler).serve_forever()
