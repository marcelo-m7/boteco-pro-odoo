"""Run only with Odoo shell against the disposable contract database.

The shell receives env from Odoo. Emit IDs and a short-lived readonly API key
to a local file owned by the caller, never stdout. No persistent seed addon.
"""
from datetime import datetime, timedelta
import json
import os
from pathlib import Path

from odoo import Command


if env.cr.dbname != "boteco_contract_test":
    raise RuntimeError("Only the disposable contract database is allowed")
if env["res.users"].search_count([("login", "=", "boteco.contract")]):
    raise RuntimeError("Fixture already exists; use a fresh disposable database")

a = env.company
b = env["res.company"].create({"name": "Boteco Synthetic B", "country_id": a.country_id.id})
# Odoo creates the accounting/POS defaults in each company's own context.
if not b.chart_template:
    env["account.chart.template"].try_loading(a.chart_template or "generic_coa", b)
if not a.chart_template:
    env["account.chart.template"].try_loading("generic_coa", a)
category = env["pos.category"].create({"name": "Boteco QA Catalog"})
def make_pos(company, name):
    return env["pos.config"].with_company(company).create({
        "name": name, "company_id": company.id, "module_pos_restaurant": True,
        "limit_categories": True, "iface_available_categ_ids": [Command.set(category.ids)],
    })
# The fresh base can already have a POS created by native installation.
env["pos.config"].with_context(active_test=False).search([]).write({"active": False})
pa, pb = make_pos(a, "Boteco QA A"), make_pos(b, "Boteco QA B")
def make_product(company, name, price):
    return env["product.product"].with_company(company).create({
        "name": name, "company_id": company.id, "list_price": price,
        "available_in_pos": True, "pos_categ_ids": [Command.set(category.ids)],
    })
products = make_product(a, "Café QA", 3) | make_product(a, "Suco QA", 5) | make_product(a, "Petisco QA", 8)
other = make_product(b, "Foreign QA", 7)
fa, fb = pa.floor_ids, pb.floor_ids
assert len(fa) == len(fb) == len(fa.table_ids) == len(fb.table_ids) == 1
reader = env["res.users"].create({
    "name": "Boteco Contract Reader", "login": "boteco.contract",
    "company_id": a.id, "company_ids": [Command.set(a.ids)],
    "group_ids": [Command.set([env.ref("boteco_base.group_catalog_reader").id])],
})
key = env["res.users.apikeys"].with_user(reader).sudo()._generate(
    "rpc", "Boteco disposable contract", datetime.now() + timedelta(minutes=30), readonly=True,
)
data = dict(company_id=a.id, foreign_company_id=b.id, pos_id=pa.id, foreign_pos_id=pb.id,
            category_id=category.id, floor_id=fa.id, foreign_floor_id=fb.id,
            table_id=fa.table_ids.id, foreign_table_id=fb.table_ids.id,
            product_ids=products.ids, foreign_product_id=other.id)
# Write atomically only to the dedicated ephemeral mount; never overwrite existing files.
for name, value in (("fixture.json", json.dumps(data)), ("api-key", key)):
    target = Path("/tmp/boteco-fixture") / name
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        stream.write(value + "\n")
env.cr.commit()
print("Boteco disposable fixture created (credentials not printed)")
