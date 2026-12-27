# ZMServ Exchange

Frontend: https://zmserv.github.io/exchange/

Flask API and manual order desk with rates from `api/v1/rates`. Listed assets with positive buy/sell rates generate DUCO pairs. Orders and quotes are stored in SQLite.

## Deployment

Install `requirements.txt` and deploy `backend.server:app` as a WSGI application (see [backend setup](backend/README.md)). Set `EXCHANGE_ADMIN_PASSWORD` and a persistent writable `EXCHANGE_DB` path. Use HTTPS.

The frontend uses same-origin API routes by default. For GitHub Pages, set `window.EXCHANGE_API_BASE` to the deployed Flask origin before the frontend script, and configure CORS for that origin on the backend. GitHub Pages cannot serve Flask endpoints. The Pages URL is not the API host.

## API

- GET `/v1/assets`, `/v1/pairs`
- POST `/v1/quotes` with pair_id and amount
- POST `/v1/orders` with quote_id, destination_address, optional destination_memo and contact_email; supply Idempotency-Key
- GET `/v1/orders/<id>` with bearer status token
- `/admin`: authenticated manual order desk

## Operations

The backend records orders and supports manual status changes. It does not automatically verify deposits, validate all wallet addresses, or send payouts. Establish verified deposit instructions, network-specific validation, reconciliation and secure payout procedures before accepting funds. Never send funds based on an unverified order.

See [LICENSE](LICENSE).
