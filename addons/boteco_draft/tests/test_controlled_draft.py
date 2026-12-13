from copy import deepcopy
from uuid import uuid4

from odoo import Command
from odoo.addons.point_of_sale.tests.common import TestPoSCommon
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged


@tagged("post_install", "-at_install")
class TestControlledDraft(TestPoSCommon):
    def setUp(self):
        super().setUp()
        self.config = self.basic_config
        self.config.write({"module_pos_restaurant": True})
        self.table = self.config.floor_ids.table_ids[:1]
        self.open_new_session()
        self.product = self.env["product.product"].create({
            "name": "Boteco QA product", "available_in_pos": True,
            "company_id": self.env.company.id, "list_price": 4.0,
            "taxes_id": [Command.clear()],
        })
        def user(login, group):
            return self.env["res.users"].create({
                "name": login, "login": login, "company_id": self.env.company.id,
                "company_ids": [Command.set(self.env.company.ids)],
                "group_ids": [Command.set([self.env.ref(group).id])],
            })
        self.operator = user("boteco.qa.operator", "boteco_draft.group_draft_operator")
        self.reader = user("boteco.qa.reader.v1", "boteco_base.group_catalog_reader")
        self.config.boteco_draft_user_ids = [Command.set(self.operator.ids)]
        self.payload = {
            "version": 1, "order_uuid": str(uuid4()), "company_id": self.env.company.id,
            "pos_id": self.config.id, "session_id": self.pos_session.id, "table_id": self.table.id,
            "lines": [{"uuid": str(uuid4()), "product_id": self.product.id, "quantity": 2, "note": "QA"}],
        }

    def submit(self, payload=None, user=None):
        return self.env["pos.order"].with_user(user or self.operator).boteco_create_draft(
            deepcopy(self.payload if payload is None else payload)
        )

    def test_create_and_exact_replay(self):
        first = self.submit()
        self.assertFalse(first["replayed"])
        self.assertEqual(first["amount_total"], 8)
        second = self.submit()
        self.assertTrue(second["replayed"])
        self.assertEqual(first["order_id"], second["order_id"])
        order = self.env["pos.order"].browse(first["order_id"])
        self.assertEqual(order.user_id, self.operator)
        self.assertEqual(len(order.lines), 1)
        self.assertEqual(order.lines.qty, 2)
        self.assertFalse(order.payment_ids)
        self.assertFalse(order.account_move)
        changed = deepcopy(self.payload)
        changed["lines"][0]["quantity"] = 3
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.submit(changed)
        other = deepcopy(self.payload)
        other["order_uuid"] = str(uuid4())
        other["lines"][0]["uuid"] = str(uuid4())
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.submit(other)
        self.assertEqual(order.lines.qty, 2)

    def test_permission_and_strict_schema(self):
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.submit(user=self.reader)
        for key, value in (("amount_total", 0), ("state", "paid"), ("payment_ids", [])):
            with self.subTest(key=key):
                with self.assertRaises(ValidationError), self.env.cr.savepoint():
                    self.submit(dict(self.payload, **{key: value}))
        foreign = self.env["res.company"].create({"name": "Other QA"})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.submit(dict(self.payload, company_id=foreign.id))
        self.config.boteco_draft_user_ids = [Command.clear()]
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.submit()
        self.assertFalse(self.env["pos.order"].search([("uuid", "=", self.payload["order_uuid"])]))

    def test_invalid_product_table_and_session(self):
        foreign = self.env["res.company"].create({"name": "Boteco foreign scope"})
        foreign_product = self.env["product.product"].with_company(foreign).create({
            "name": "Foreign product", "company_id": foreign.id,
            "available_in_pos": True, "list_price": 99,
        })
        payload = deepcopy(self.payload)
        payload["lines"][0]["product_id"] = foreign_product.id
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.submit(payload)
        self.product.available_in_pos = False
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.submit()
        self.product.available_in_pos = True
        self.table.active = False
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.submit()
        self.table.active = True
        # A synthetic state change, not the native fiscal closing workflow.
        self.pos_session.state = "closing_control"
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.submit()
        self.assertFalse(self.env["pos.order"].search([("uuid", "=", self.payload["order_uuid"])]))

    def test_operator_has_no_raw_order_or_config_write(self):
        result = self.submit()
        order = self.env["pos.order"].browse(result["order_id"])
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            order.with_user(self.operator).write({"state": "paid"})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.config.with_user(self.operator).write({"name": "unauthorized"})
        self.assertEqual(order.state, "draft")
        self.assertFalse(order.payment_ids)
        self.assertFalse(order.account_move)

    def reconcile(self, payload=None, user=None):
        return self.env["pos.order"].with_user(user or self.operator).boteco_reconcile_draft(
            deepcopy(self.payload if payload is None else payload)
        )

    def test_reconcile_exact_and_unknown_without_mutation(self):
        self.assertEqual(self.reconcile(), {"version": 1, "status": "unresolved"})
        first = self.submit()
        order = self.env["pos.order"].browse(first["order_id"])
        before = (order.write_date, order.lines.write_date, order.lines.qty)
        result = self.reconcile()
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["receipt"], dict(first, replayed=True))
        self.assertEqual((order.write_date, order.lines.write_date, order.lines.qty), before)
        changed = deepcopy(self.payload)
        changed["lines"][0]["quantity"] = 3
        self.assertEqual(self.reconcile(changed), {"version": 1, "status": "unresolved"})
        self.assertFalse(order.payment_ids)
        self.assertFalse(order.account_move)

    def test_reconcile_changed_native_order_and_reject_replay(self):
        first = self.submit()
        order = self.env["pos.order"].browse(first["order_id"])
        order.lines.qty = 3
        self.assertEqual(self.reconcile(), {"version": 1, "status": "changed_or_closed"})
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            self.submit()
        self.assertEqual(order.lines.qty, 3)

    def test_reconcile_closing_session_and_legacy_order(self):
        first = self.submit()
        order = self.env["pos.order"].browse(first["order_id"])
        fingerprint = order.boteco_submission_state_digest
        order.boteco_submission_state_digest = False
        self.assertEqual(self.reconcile(), {"version": 1, "status": "changed_or_closed"})
        order.boteco_submission_state_digest = fingerprint
        self.pos_session.state = "closing_control"
        self.assertEqual(self.reconcile(), {"version": 1, "status": "changed_or_closed"})
        self.assertFalse(order.payment_ids)
        self.assertFalse(order.account_move)

    def test_reconcile_scope_and_revocation(self):
        self.submit()
        another = self.env["res.users"].create({
            "name": "Other operator", "login": "boteco.qa.other.operator",
            "company_id": self.env.company.id,
            "company_ids": [Command.set(self.env.company.ids)],
            "group_ids": [Command.set(self.env.ref("boteco_draft.group_draft_operator").ids)],
        })
        self.config.boteco_draft_user_ids = [Command.link(another.id)]
        self.assertEqual(self.reconcile(user=another), {"version": 1, "status": "unresolved"})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.reconcile(user=self.reader)
        foreign = self.env["res.company"].create({"name": "Other reconciliation company"})
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.reconcile(dict(self.payload, company_id=foreign.id))
        self.config.boteco_draft_user_ids = [Command.unlink(self.operator.id)]
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.reconcile()

    def test_reconcile_native_price_change(self):
        first = self.submit()
        order = self.env["pos.order"].browse(first["order_id"])
        order.lines.price_unit = 5
        self.assertEqual(self.reconcile(), {"version": 1, "status": "changed_or_closed"})
        self.assertFalse(order.payment_ids)
        self.assertFalse(order.account_move)

    def test_reconcile_native_product_change(self):
        first = self.submit()
        order = self.env["pos.order"].browse(first["order_id"])
        other = self.product.copy({"name": "Other QA product"})
        order.lines.product_id = other
        self.assertEqual(self.reconcile(), {"version": 1, "status": "changed_or_closed"})
        self.assertFalse(order.payment_ids)
        self.assertFalse(order.account_move)
