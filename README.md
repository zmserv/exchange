# ZMServ Exchange (demo workflow)

> **Demo-only build:** this project records simulated exchange orders for software/workflow testing. It does not process real deposits or payouts. Do not send real funds to addresses displayed or entered in this demo.

Frontend: https://zmserv.github.io/exchange/

Flask API and manual order desk with rates from `api/v1/rates`. Listed assets with positive buy/sell rates generate DUCO pairs. Orders and quotes are stored in SQLite.

## Deployment

Install `requirements.txt` and deploy `backend.server:app` as a WSGI application (see [backend setup](backend/README.md)). Set `EXCHANGE_ADMIN_PASSWORD` and a persistent writable `EXCHANGE_DB` path. Use HTTPS.

Edit root `config.js`: `frontendBase` is the public Pages URL (used for CORS), `apiBase` is the Flask public URL (leave blank until deployed), and `ratesPath` is the repository-relative rates JSON file. Deploy the same config and rates file to PythonAnywhere and reload the Flask app after changes. GitHub Pages cannot serve Flask endpoints. Keep passwords in environment variables, never in config.js.

## API

- GET `/v1/assets`, `/v1/pairs`
- POST `/v1/quotes` with pair_id and amount
- POST `/v1/orders` with quote_id, required from_address and destination_address, optional destination_memo and contact_email; supply Idempotency-Key
- GET `/v1/orders/lookup?coin=<coin-id>&address=<wallet>` returns limited details for matching open demo orders (sender wallet on the source coin or destination wallet on the target coin)
- GET `/v1/orders/<id>` with bearer status token
- `/admin`: authenticated manual order desk

## Operations

The backend records simulated orders and supports manual status changes. Sender and destination wallet addresses are stored separately. The public tracker only returns limited fields for open orders matching the selected coin and wallet. No blockchain verification, deposit handling, or payout functionality is provided in this demo build.

See [LICENSE](LICENSE).
