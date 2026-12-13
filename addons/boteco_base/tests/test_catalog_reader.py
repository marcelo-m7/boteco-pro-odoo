from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestCatalogReader(TransactionCase):
    def test_scope_and_write_rejection(self):
        company = self.env.company
        foreign = self.env["res.company"].create({"name": "Boteco QA B"})
        reader = self.env["res.users"].create({
            "name": "QA Catalog Reader",
            "login": "boteco.qa.reader",
            "company_id": company.id,
            "company_ids": [Command.set(company.ids)],
            "group_ids": [Command.set([self.env.ref("boteco_base.group_catalog_reader").id])],
        })
        product = self.env["product.product"].create({
            "name": "QA A", "company_id": company.id, "list_price": 3,
        })
        other = self.env["product.product"].with_company(foreign).create({
            "name": "QA B", "company_id": foreign.id, "list_price": 4,
        })
        visible = self.env["product.product"].with_user(reader).with_context(
            allowed_company_ids=company.ids
        )
        self.assertEqual(visible.search([("id", "in", (product | other).ids)]), product)
        with self.assertRaises(AccessError):
            visible.browse(product.id).write({"name": "forbidden"})
        with self.assertRaises(AccessError):
            visible.browse(product.id).unlink()
        with self.assertRaises(AccessError):
            visible.create({"name": "forbidden", "company_id": company.id})
        with self.assertRaises(AccessError):
            visible.with_context(allowed_company_ids=foreign.ids).search([("id", "=", other.id)])
        # The global conditional rules must not restrict normal administrators.
        self.assertTrue(other.exists())
        self.assertTrue(self.env["product.product"].search([("id", "=", other.id)]))
