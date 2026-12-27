# Flask exchange backend

Install dependencies with `pip install -r requirements.txt`. Run from the repository root with `python backend/server.py`. Open http://127.0.0.1:8080/ .

The backend reads `api/v1/rates` on each catalog request. For each listed coin, positive buy rates create DUCO-to-coin pairs and positive sell rates create coin-to-DUCO pairs. Rates are target units per source unit. min_sell applies to sell pairs. The maximum is a limit of 1 billion source units. Edit the JSON file to change rates.

## Admin
Set the environment variable `EXCHANGE_ADMIN_PASSWORD` to a strong unique password. Visit /admin and log in as admin. Without the variable, admin access is disabled. The dashboard lists orders and allows manual status updates. Use HTTPS and restrict access before deployment.

## API
GET /v1/assets and /v1/pairs. POST /v1/quotes with JSON pair_id and amount. POST /v1/orders with quote_id, destination_address, optional destination_memo and contact_email, and an Idempotency-Key header. GET /v1/orders/<id> with Authorization: Bearer <status_token>. Quotes expire after five minutes.

## PythonAnywhere
Configure a Flask WSGI web app pointing to `backend.server:app` with the repository root on sys.path. Set EXCHANGE_ADMIN_PASSWORD and optionally EXCHANGE_DB to a persistent writable SQLite path outside public static directories. Serve the frontend and API on the same origin. Reload after changes. Keep secrets and database files out of Git.

## Operations
Orders are recorded and statuses can be changed manually. The backend does not verify deposits or send payouts. Establish verified deposit instructions, network-specific validation, reconciliation and secure payout procedures before accepting funds. No tests have been run.
