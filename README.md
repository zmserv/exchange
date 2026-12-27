# ZMServ Exchange

Coin-agnostic exchange prototype with a static frontend and a Flask backend.

Public site: [https://zmserv.github.io/exchange/](https://zmserv.github.io/exchange/)

## Features

- Asset and pair catalog generated from the rates API.
- Quotes, demo orders and token-protected order status.
- Flask admin interface at `/admin`.
- SQLite order storage.

**Demo only:** no real transfers are executed.

## API

The frontend uses the public base URL above. Endpoints:

- `GET /v1/assets`
- `GET /v1/pairs`
- `POST /v1/quotes`
- `POST /v1/orders` (with `Idempotency-Key`)
- `GET /v1/orders/<order_id>` (bearer status token)

Rates are read from `api/v1/rates`. Listed assets with positive buy or sell rates generate the corresponding DUCO pairs.

## Backend setup

Install dependencies with `pip install -r requirements.txt`. Run the Flask application from `backend/server.py` using a WSGI server or follow the PythonAnywhere instructions in [backend/README.md](backend/README.md). Set `EXCHANGE_ADMIN_PASSWORD` before using the admin interface.

If hosting the API separately, change `API` in `index.html` to the backend URL and configure cross-origin access as needed. GitHub Pages serves static files only; it cannot run Flask.

## License

See [LICENSE](LICENSE).
