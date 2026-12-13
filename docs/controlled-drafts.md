# Controlled draft creation (v1, opt-in)

Candidate addon `boteco_draft`; do not install on production or expose mobile writes yet. It adds no separate order model. The explicit operator role inherits catalog read access, with per-POS assignment maintained by administrators. The server validates a closed payload, then uses a narrowly scoped elevated native POS operation with cleared request context. No raw ORM commands, session creation, payments or invoice fields accepted.

JSON-2 method: `pos.order/boteco_create_draft`, argument `payload` with version=1, order_uuid (canonical UUID4), company_id, pos_id, session_id, table_id, lines [{uuid, product_id, quantity, note}]. First version creates an empty-table draft, replaying only the exact request by the same operator; a different request for an occupied table is a conflict. Prices/taxes are obtained from native server models; unsupported product/price configurations are rejected. Only aggregate receipt metadata is returned.

Before any activation: test real HTTPS write-capable credential restricted to this operation and known read methods, ensure the reverse proxy refuses unrelated RPC routes, test attempted direct writes and privilege bypasses, tax-inclusive pricing and rounding, closed sessions, cross-company product/table IDs, concurrent transactions, ambiguous network failures and changed carts. Native UI coexistence and editable shared drafts require a revision/conflict policy. Do not remove Flutter's fail-closed gates. The integration CI currently installs only boteco_base; addon tests are disposable.

## Read-only reconciliation candidate (20.0.1.1.0)

`pos.order/boteco_reconcile_draft` receives the same exact v1 payload. It queries only orders matching authenticated operator, assigned POS, company, UUID and original submission digest. It does not create, edit, pay or invoice anything. A second private digest covers the persisted order state and lines at creation; exact replay also requires that fingerprint to match. Legacy orders without this evidence fail closed.

- `matched`: exact original state, still in the open current session; returns the verified v1 receipt.
- `changed_or_closed`: known original order, but its current state or session is no longer verifiably the original draft; no receipt or financial details returned.
- `unresolved`: no matching identity visible to the operator; never proof that a previous transaction failed or permission to create a replacement.

The fingerprint is current-state evidence, not an audit history. Reconciliation is a transaction snapshot and can race with later native edits. Production proxy and Flutter writing remain disabled. Native CI and disposable HTTPS testing with read-only credentials are required before exposure.
