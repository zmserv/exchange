# ZMServ Exchange

One Flask exchange application serves the trade desk at `/` or `/trade`, and the admin desk at `/admin`. Forms are processed on the server; the browser does not call an API. GitHub Pages is only a static landing page, not another exchange.

## Deploy
Install `requirements.txt` and configure PythonAnywhere WSGI to import `backend.server:app` from the repository root. Set `EXCHANGE_DB` to a persistent writable SQLite path outside public web directories. Use HTTPS. Publish the Flask URL as the exchange URL; update the static landing page with that URL after deployment.

Admin credentials are generated once as an 8-character username and 8-character password in `.exchange-admin.json` beside the database (or at `EXCHANGE_CREDENTIALS`). Read that private file on the server to log in. Keep it outside public directories and out of Git. Alternatively set `EXCHANGE_ADMIN_USERNAME` and `EXCHANGE_ADMIN_PASSWORD` in the WSGI environment. The admin desk supports rate overrides, a percentage fee and manual order status updates.

Rates start from `api/v1/rates`. Existing JSON API endpoints remain available for integrations, but the web exchange uses server-side forms. Rates and fee overrides persist in SQLite. Quotes expire after five minutes.

## Manual operations
Orders are requests, not automatic transfers. Verify deposits, destination addresses, network requirements, liquidity and payouts independently. Do not accept funds until deposit instructions and operational procedures are ready. The static landing page is not a second exchange.

See [LICENSE](LICENSE).
