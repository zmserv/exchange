# Standalone Flask exchange backend

This directory is the complete backend deployment unit. Copy only the contents of `backend/` to your PythonAnywhere project directory. Nothing outside this directory is read or required.

## Install and deploy

```bash
cd /home/zmserv/exchange
pip install -r requirements.txt
```

Set the directory containing `server.py` on `sys.path` in your PythonAnywhere WSGI file:

```python
import sys
sys.path.insert(0, "/home/zmserv/exchange")
from server import app as application
```

Reload the web app and visit `/setup`. On the first visit, create an admin username and password (minimum 12 characters). The setup route disables itself once the account is created. The password is stored as a password hash in the private SQLite database, not in source control or config.txt. Admin access uses HTTP Basic authentication; serve the site over HTTPS.

## Backend files

- `server.py`: Flask API, first-run setup, admin panel and rate editor.
- `rates.json`: starting rates; after setup, edit them through `/admin`.
- `config.txt`: backend-side counterpart to the frontend config.js settings.
- `exchange.sqlite3`: created automatically beside server.py; stores orders, quotes and admin credentials. Keep it private and persistent.

## config.txt

The file uses simple `key=value` lines:

```
frontendBase=https://zmserv.github.io/exchange/
apiBase=
ratesPath=api/v1/rates
```

`frontendBase` controls the allowed CORS origin. `apiBase` records the public API base URL for deployment reference. `ratesPath` records the rates endpoint path. The backend reads this file from its own directory only.

## Rates and API

The admin panel lets you update each asset's listed status, buy rate, sell rate, minimum sell amount, liquidity label and notice. Changes are saved atomically to this backend's `rates.json` and take effect on subsequent API requests. Buy rates create DUCO-to-asset pairs; sell rates create asset-to-DUCO pairs.

- `GET /`: service status and whether initial setup is required.
- `GET /v1/assets`, `GET /v1/pairs`.
- `POST /v1/quotes` with JSON `pair_id` and `amount`.
- `POST /v1/orders` with `quote_id`, `destination_address`, optional `destination_memo` and `contact_email`, plus an `Idempotency-Key` header.
- `GET /v1/orders/<id>` with `Authorization: Bearer <status_token>`.
- `GET /setup`: one-time administrator setup.
- `GET /admin`: rate editor and manual order desk.

Quotes expire after five minutes. The backend does not verify deposits or send payouts. Establish verified deposit instructions and reconciliation procedures before accepting funds.
