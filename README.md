# Boteco Pro — Odoo

Local Odoo Community **20.0** addons for [Boteco Pro](https://github.com/marcelo-m7/boteco-pro). Keep operational POS native; remote fiscal integration uses JSON-2 from the local server, never from Flutter. The SaaS 20.x server is a separate system; no custom Python addons are installed there.

## Foundation

`addons/boteco_base` depends on native Restaurant/POS and includes an Odoo runtime compatibility test for the existing mobile read contract. It provides an opt-in catalog-reader role with scoped read ACLs and conditional record rules on the listed native models; it does not create orders, issue invoices, or implement sync. The isolated shell fixture in `tests/seed_contract.py` creates two synthetic companies/POS and a short-lived read-only key. It is not installed with the addon and must only be run against the disposable contract database. The native tests cover product isolation and rejected writes; cross-company HTTPS probes and other model-specific permissions still require integration validation. Do not assign the reader role to operational or administrator accounts; do not use administrator credentials on a device.

Run `make check` for static manifest checks. CI also installs the addon on a fresh PostgreSQL 16 / Odoo 20.0 database and runs its tagged Odoo tests. The parent repository owns the cross-component acceptance probe. See [infra](https://github.com/marcelo-m7/boteco-pro-infra) for the disposable runtime.

No production credentials, fiscal identifiers, customer records or enterprise source code in this repo. Odoo Online fiscal writes remain disabled until a separately validated integration and jurisdiction-specific review.
