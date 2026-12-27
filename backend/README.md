# Standalone Flask backend

Copy only the contents of this folder to your PythonAnywhere project directory. Install with `pip install -r requirements.txt`. Run locally with `python server.py` (port 8080).

## PythonAnywhere
Add the directory containing server.py to sys.path in your WSGI file, then `from server import app as application`. Set EXCHANGE_ADMIN_PASSWORD to a strong unique password in the WSGI environment before importing. Admin username is admin. Without a password, admin is disabled. Optionally set EXCHANGE_DB to an absolute writable SQLite path and EXCHANGE_FRONTEND_ORIGIN to the frontend origin (default https://zmserv.github.io). Reload the web app.

The database defaults to exchange.sqlite3 beside server.py and is created on startup. Keep it private and out of Git. Edit rates.json in this directory to change rates; it is now independent of the frontend's rates file. Keep both copies in sync manually when needed.

## API
GET /v1/assets and /v1/pairs. POST /v1/quotes with JSON pair_id and amount. POST /v1/orders with quote_id, destination_address, optional destination_memo and contact_email, and an Idempotency-Key header. GET /v1/orders/<id> with Authorization: Bearer <status_token>. Quotes expire after five minutes. GET / returns service status; /admin provides manual order management.

Positive buy rates create DUCO-to-coin pairs; positive sell rates create coin-to-DUCO pairs. Rates are target units per source unit. min_sell applies to sell pairs. Maximum is 1 billion source units.

The backend does not verify deposits or send payouts. Establish verified deposit instructions and reconciliation procedures before accepting funds. No tests have been run.
