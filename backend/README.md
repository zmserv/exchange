# Manual exchange backend prototype

Python 3.10+; no third-party dependencies. From the repository root:

```sh
python3 backend/server.py
```

Open http://127.0.0.1:8080/admin . SQLite data is stored in backend/exchange.sqlite3. This is a local demo, not a production service. Rates are fixtures, not live prices. No wallet transfers or real deposit addresses are generated. Do not send funds or enter real personal data. The dashboard is local and has no operator login; do not expose it to the internet or a shared network.

## API

- GET /v1/assets: asset metadata.
- GET /v1/pairs: directional pairs, rate, min/max source amounts and notices.
- POST /v1/quotes: JSON {"pair_id":"duco-xmg","amount":"200"}. Returns quote_id, source_amount, target_amount, rate, fees and expires_at (Unix seconds). Quotes expire after five minutes.
- POST /v1/orders: JSON {"quote_id":"...","destination_address":"...","destination_memo":"","contact_email":""}. Supply an Idempotency-Key header (8–128 characters). Returns order_id, status_token, status and demo deposit instructions. A quote can be used once.
- GET /v1/orders/{id}: send Authorization: Bearer <status_token>. Returns status and transaction reference.

POST bodies are JSON except the local admin form. Errors use {"error":{"code":"..."}}. Example:

```sh
curl -H 'Content-Type: application/json' -d '{"pair_id":"duco-xmg","amount":"200"}' http://127.0.0.1:8080/v1/quotes
```

The dashboard lists orders and allows manual status transitions and transaction references. It does not verify deposits or execute payouts. The existing frontend still uses the upstream API; it has not been migrated. The new API follows the proposed v1 route layout, not the old DUCO request format.

## Before deployment
- Add authenticated operator access, authorization, CSRF protection, deployment-grade HTTP serving and TLS; keep admin private.
- Add network-specific address validation, real deposit instructions, confirmation and reconciliation procedures, and durable audit history.
- Define rates, fees, precision, limits, liquidity, refund and expiry policies; add automated tests and independent review.
- Configure frontend origin and API base URL only after deployment architecture is chosen. GitHub Pages cannot host this Python process.
- Avoid committing SQLite databases or personal data.
