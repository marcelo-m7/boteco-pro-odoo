"""Characterize native Odoo 20 draft persistence, not a public write API."""
from copy import deepcopy
from uuid import uuid4

from odoo import Command
from odoo.addons.point_of_sale.tests.common import TestPoSCommon
from odoo.exceptions import AccessError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestNativeDraft(TestPoSCommon):
    def setUp(self):
        super().setUp()
        self.config = self.basic_config
        self.config.write({"module_pos_restaurant": True})
        self.table = self.config.floor_ids.table_ids[:1]
        self.assertTrue(self.table)
        self.open_new_session()
        self.assertEqual(self.pos_session.state, "opened")
        self.product = self.env["product.product"].create({
            "name": "Boteco QA draft", "available_in_pos": True,
            "company_id": self.env.company.id, "list_price": 4.0,
            "taxes_id": [Command.clear()],
        })

    def payload(self, order_uuid, line_uuid, quantity=2):
        data = self.create_ui_order_data(
            [{"product": self.product, "quantity": quantity, "uuid": line_uuid}],
            pos_order_ui_args={"state": "draft", "table_id": self.table.id},
            payments=[], uuid=order_uuid,
        )
        # Odoo's replay path mutates the commands in place.
        data["lines"] = [list(command) for command in data["lines"]]
        return data

    def sync(self, payload):
        return self.env["pos.order"].sync_from_ui([deepcopy(payload)])

    def test_native_draft_replay_and_second_device(self):
        order_uuid, line_uuid = str(uuid4()), str(uuid4())
        payload = self.payload(order_uuid, line_uuid)
        self.sync(payload)
        orders = self.env["pos.order"]
        first = orders.search([("uuid", "=", order_uuid)])
        self.assertEqual(len(first), 1)
        self.assertEqual(first.table_id, self.table)
        self.assertEqual(first.state, "draft")
        self.assertEqual(first.lines.uuid, line_uuid)
        self.assertEqual(first.lines.qty, 2)
        self.assertFalse(first.payment_ids)
        self.assertFalse(first.account_move)
        self.sync(payload)
        self.assertEqual(orders.search_count([("uuid", "=", order_uuid)]), 1)
        self.assertEqual(len(first.lines), 1)
        self.assertEqual(first.lines.qty, 2)

        # A separate device uses a different UUID for the same table. Native
        # Restaurant reuses the open order and appends the distinct line.
        other_uuid, other_line = str(uuid4()), str(uuid4())
        second = self.payload(other_uuid, other_line, quantity=1)
        self.sync(second)
        drafts = orders.search([
            ("config_id", "=", self.config.id),
            ("table_id", "=", self.table.id),
            ("state", "=", "draft"),
        ])
        self.assertEqual(drafts, first)
        self.assertEqual(set(drafts.lines.mapped("uuid")), {line_uuid, other_line})
        self.sync(second)
        self.assertEqual(len(drafts.lines), 2)
        self.assertEqual(sum(drafts.lines.mapped("qty")), 3)
        self.assertFalse(drafts.payment_ids)
        self.assertFalse(drafts.account_move)
        self.assertFalse(drafts.to_invoice)

    def test_catalog_reader_cannot_create_draft(self):
        company = self.env.company
        reader = self.env["res.users"].create({
            "name": "Boteco QA read-only",
            "login": "boteco.draft.reader",
            "company_id": company.id,
            "company_ids": [Command.set(company.ids)],
            "group_ids": [Command.set([self.env.ref("boteco_base.group_catalog_reader").id])],
        })
        payload = self.payload(str(uuid4()), str(uuid4()))
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env["pos.order"].with_user(reader).with_context(
                allowed_company_ids=company.ids
            ).sync_from_ui([deepcopy(payload)])
        self.assertFalse(self.env["pos.order"].search([("uuid", "=", payload["uuid"])]))
