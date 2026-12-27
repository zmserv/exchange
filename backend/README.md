# Standalone Flask exchange backend

Deploy only the contents of this directory to PythonAnywhere. No files outside this directory are required.

## Deploy
\`\`\`bash
cd /home/zmserv/exchange
pip install -r requirements.txt
\`\`\`
PythonAnywhere WSGI:
\`\`\`python
import sys
sys.path.insert(0, "/home/zmserv/exchange")
from server import app as application
\`\`\`
Reload and visit \`/setup\` once to create the administrator. The admin password is stored as a Werkzeug password hash in the private SQLite database. Use HTTPS.

## Pricing model
Every asset has an \`eur_value\`: the EUR reference value of one whole coin. For a source coin A and target coin B:
\`target amount = source amount × (A.eur_value / B.eur_value)\`.
Any two listed coins with positive EUR values automatically get both directional pairs. DUCO is a normal asset, not a required intermediary. The backend does not fetch or verify market prices; the admin must maintain the EUR reference values. Assets without a positive EUR value are not exchangeable.

Manage coins and EUR values at \`/admin\`. Add coins in the Add a coin form; new coins start unlisted. Configure ticker, display name, EUR value, network, decimals, limits and optional address prefix/length metadata.

## Files
- \`server.py\`: Flask API, setup and admin dashboard.
- \`rates.json\`: all coin metadata and EUR reference values.
- \`config.txt\`: backend deployment settings.
- \`exchange.sqlite3\`: created beside server.py; stores quotes, orders and admin credentials. Keep private and persistent.

## API
- \`GET /\`: service status.
- \`GET /v1/assets\`: coin catalogue and EUR values.
- \`GET /v1/pairs\`: all available directed coin pairs and calculated rates.
- \`POST /v1/quotes\`: JSON \`{"pair_id":"coin1-coin2","amount":"1.0"}\`.
- \`POST /v1/orders\`: JSON \`quote_id\`, \`destination_address\`, optional memo/email; requires \`Idempotency-Key\`.
- \`GET /v1/orders/<id>\`: requires \`Authorization: Bearer <status_token>\`.
- \`GET /setup\`: one-time administrator setup.
- \`GET /admin\`: catalogue, EUR price editor, coin creation and manual order desk.

Quotes expire after five minutes. This backend does not verify deposits or send payouts; establish deposit instructions and reconciliation procedures before accepting funds.
