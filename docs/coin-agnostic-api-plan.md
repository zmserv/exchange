# ZMServ Exchange: coin-agnostic migration plan

Status: proposal only. No live API or payment processing is implemented by this document.

## Goals
- Support arbitrary asset pairs (e.g. DUCO/XMG and XMG/BTC), not just DUCO as the base.
- Remove Duino-Coin username/password fields and all dependencies on the upstream exchange request endpoint.
- Keep the static frontend separate from a future independently hosted backend.
- Preserve the existing three-step flow: pair, amount, destination and confirmation.

## Proposed API (v1)
Base: https://api.example.invalid/v1 (placeholder; choose a host later).
All amounts and rates are decimal strings, never floating point. Examples are illustrative, not live rates.

### GET /assets
Return supported assets with id, name, network, decimals, icon and deposit/withdraw availability. Use network-specific IDs where needed.

### GET /pairs
Return enabled directional pairs with source, target, min/max source amount, status and notice. No implicit reverse pair.
Example:
```json
{"pairs":[{"id":"duco-xmg","source":"duco","target":"xmg","min":"100","max":"10000","enabled":true,"notice":""}]}
```

### POST /quotes
Request: {"pair_id":"duco-xmg","amount":"200"}
Response: quote_id, source_amount, target_amount, rate (target per source), fees, expires_at (UTC ISO 8601). Backend computes all values and checks limits and available liquidity. Quotes expire; require a fresh confirmation if changed.

### POST /orders
Request: quote_id, destination_address, optional destination_memo, contact_email (optional if status can be retrieved securely).
Require an idempotency key. Return order_id, status, deposit instructions (address and memo if needed), amount, expiry, and an unguessable status token. Never request wallet passwords or private keys. Do not treat an address alone as proof of payment.

### GET /orders/{order_id}
Require status token in Authorization header. Return status, confirmations, timestamps and transaction IDs when available. Do not expose private contact data.
States: awaiting_deposit, confirming, processing, completed, expired, failed, manual_review, refunded. Define allowed transitions and handle late/partial deposits explicitly.

### Errors
JSON: {"error":{"code":"QUOTE_EXPIRED","message":"Request a new quote."}}. Use appropriate HTTP status codes, rate limits and request IDs. Validate addresses on the backend per network, including required memos. No secrets in URLs or logs.

## Frontend migration
1. Replace fixed DUCO labels, icons, IDs and swap logic with source/target assets from /pairs. Reverse only when the reverse pair exists.
2. Remove username/password inputs and old upstream request code. Collect destination and optional memo; show deposit instructions after order creation.
3. Replace per-DUCO calculations with quote display, expiry and explicit confirmation. Handle loading, empty pairs, invalid addresses, network errors and disabled pairs.
4. Update metadata, help text, listing page, README and icons. Remove upstream branding and dependencies only after checking usage.
5. Add a donation button opening a modal. Fetch https://zmserv.github.io/exchange/api/v1/donation as text and render using textContent (not HTML). Show loading/error states; do not assume JSON. Check CORS on deployed site.

## Backend and operations (later)
- Implement asset/pair configuration, quote calculation, persistent order state and per-network adapters.
- Separate deposit monitoring and payout processing from public API. Define confirmation thresholds, reorg handling, fee policy, limits and manual review/refund procedures.
- Keep signing keys off the frontend; use protected key storage, access controls, audit logs, rate limits and idempotent payout processing.
- Use HTTPS, restricted CORS, minimal personal data retention and no credentials in query strings.
- Start with mock assets and test networks. No real funds until independent review and operational/legal requirements are addressed.

## Milestones
1. Agree on schema, asset IDs, supported networks and quote/fee policy.
2. Build mock API and frontend using fixtures; test both directions, expired quotes, duplicate orders, invalid addresses and unavailable liquidity.
3. Implement persistent backend and testnet adapters; verify deposit and payout reconciliation, retries and failure recovery.
4. Review security, operations and legal obligations before any production rollout.

## Open decisions
- Backend hosting and domain; static GitHub Pages cannot run the order processor.
- Initial pairs, networks, quote source, fee model, limits and confirmation counts.
- Custodial versus non-custodial design, manual versus automated settlement, and refund policy.
- Whether email is needed and how users recover order access.
