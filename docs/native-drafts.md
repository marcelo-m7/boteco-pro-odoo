# Native restaurant drafts — Odoo 20

Status: characterization test, not enabled mobile writes.

Odoo 20 POS uses `pos.order.sync_from_ui` and native UUID uniqueness on orders and lines. Restaurant's native open-order lookup also selects a draft on the same table/configuration. It serializes concurrent table operations using an update on the table row. Do not copy or replace this behavior with an independent order database.

The tests exercise the real native POS flow on a disposable open session: first draft, replay of the same order and line IDs, second device with a new line on the same table, replay, and rejection of the catalog-reader role. Native tests run as test users; they are not proof of arbitrary production RPC authorization. No payment, invoicing or session close.

## Before enabling Flutter writes

- Expose a narrow, versioned draft submission operation; never forward raw client-provided ORM commands or arbitrary sync_from_ui payloads.
- Resolve operator, company, allowed POS, open session, table, products and currency on the server. Reject closed sessions, cross-company IDs, unavailable products, unexpected fields and unsupported combos/pricing cases. Use a dedicated operational role, not the existing reader or admin.
- Calculate price and taxes with native server-side pricelist and fiscal-position mechanisms. Treat captured mobile prices as display hints only. Return authoritative total and explicit conflicts.
- Stable order and line UUIDs are allocated and persisted before network calls. Reuse an immutable submission payload on retry. Distinguish exact replay from changed payload; stale revisions must not silently overwrite another operator. Native table merging means the returned canonical order UUID may differ from the submitted UUID.
- Require explicit conflict handling, authorization tests for every path, and simultaneous two-client tests. Do not call payments, invoice generation, session opening/closing or fiscal endpoints from this operation.
- Keep the existing app read-only until these gates and native client tests pass.

The native API can modify paid orders in some cases, so the mere existence of sync_from_ui is not a suitable security boundary for a mobile credential. Keep the local fiscal integration out of the draft operation.
