import hashlib
import json
import math
from uuid import UUID

from odoo import api, Command, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import SQL


def _positive_id(value):
    return type(value) is int and value > 0


def _uuid4(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValidationError("Invalid submission UUID")
    try:
        parsed = UUID(value)
    except ValueError:
        raise ValidationError("Invalid submission UUID") from None
    if parsed.version != 4 or str(parsed) != value:
        raise ValidationError("Invalid submission UUID")
    return value


def _validate(payload):
    keys = {"version", "order_uuid", "company_id", "pos_id", "session_id", "table_id", "lines"}
    if not isinstance(payload, dict) or set(payload) != keys:
        raise ValidationError("Invalid draft schema")
    if type(payload["version"]) is not int or payload["version"] != 1:
        raise ValidationError("Unsupported draft version")
    _uuid4(payload["order_uuid"])
    if not all(_positive_id(payload[k]) for k in ("company_id", "pos_id", "session_id", "table_id")):
        raise ValidationError("Invalid draft scope")
    lines = payload["lines"]
    if not isinstance(lines, list) or not 1 <= len(lines) <= 50:
        raise ValidationError("Invalid draft lines")
    seen = set()
    for line in lines:
        if not isinstance(line, dict) or set(line) != {"uuid", "product_id", "quantity", "note"}:
            raise ValidationError("Invalid draft line schema")
        uid = _uuid4(line["uuid"])
        if uid in seen or not _positive_id(line["product_id"]):
            raise ValidationError("Invalid draft line identity")
        seen.add(uid)
        if type(line["quantity"]) is not int or not 1 <= line["quantity"] <= 100:
            raise ValidationError("Invalid draft quantity")
        if not isinstance(line["note"], str) or len(line["note"]) > 300:
            raise ValidationError("Invalid draft note")
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


class PosConfig(models.Model):
    _inherit = "pos.config"

    boteco_draft_user_ids = fields.Many2many(
        "res.users", "boteco_pos_draft_user_rel", "config_id", "user_id",
        string="Authorized Boteco draft operators", groups="base.group_system", copy=False,
    )


class PosOrder(models.Model):
    _inherit = "pos.order"

    boteco_submission_digest = fields.Char(groups="base.group_system", copy=False, readonly=True)

    boteco_submission_state_digest = fields.Char(
        groups="base.group_system", copy=False, readonly=True,
    )

    @api.model
    def _boteco_authorized_scope(self, payload):
        """Clear caller context and constrain privileged reads to the assigned POS."""
        actor = self.with_context({}).env.user
        if not actor.has_group("boteco_draft.group_draft_operator"):
            raise AccessError("Boteco draft permission required")
        if payload["company_id"] != actor.company_id.id or payload["company_id"] not in actor.company_ids.ids:
            raise AccessError("Invalid draft scope")
        orders = self.with_context({}, allowed_company_ids=[actor.company_id.id]).sudo()
        config = orders.env["pos.config"].browse(payload["pos_id"]).exists()
        if (not config or not config.active or not config.module_pos_restaurant
                or config.company_id.id != actor.company_id.id
                or actor.id not in config.boteco_draft_user_ids.ids):
            raise AccessError("Invalid draft scope")
        return actor, orders, config

    @api.model
    def boteco_reconcile_draft(self, payload):
        """Read only: distinguish current exact matches from uncertain outcomes."""
        digest = _validate(payload)
        actor, orders, config = self._boteco_authorized_scope(payload)
        # Exact identity and tenant scope in the query itself: no unrelated
        # order is read or disclosed, including when a UUID is guessed.
        order = orders.search([
            ("uuid", "=", payload["order_uuid"]),
            ("company_id", "=", config.company_id.id),
            ("config_id", "=", config.id),
            ("user_id", "=", actor.id),
            ("boteco_submission_digest", "=", digest),
        ], limit=1)
        if not order:
            return {"version": 1, "status": "unresolved"}
        if (order.session_id.id != payload["session_id"]
                or order.table_id.id != payload["table_id"]
                or order.session_id.state != "opened"
                or config.current_session_id != order.session_id
                or not order._boteco_matches_original_state()):
            return {"version": 1, "status": "changed_or_closed"}
        return {
            "version": 1, "status": "matched",
            "receipt": order._boteco_draft_result(replayed=True),
        }

    def _boteco_state_digest(self):
        """Fingerprint the persisted order, not freshly calculated catalog prices."""
        self.ensure_one()
        value = {
            "uuid": self.uuid, "company": self.company_id.id,
            "config": self.config_id.id, "session": self.session_id.id,
            "table": self.table_id.id, "operator": self.user_id.id,
            "currency": self.currency_id.id, "pricelist": self.pricelist_id.id,
            "fiscal_position": self.fiscal_position_id.id, "partner": self.partner_id.id,
            "state": self.state, "total": self.amount_total, "tax": self.amount_tax,
            "paid": self.amount_paid, "return": self.amount_return,
            "to_invoice": self.to_invoice, "invoice": self.account_move.id,
            "payments": sorted(self.payment_ids.ids),
            "lines": sorted([
                [line.uuid, line.product_id.id, line.qty, line.note or "",
                 line.price_unit, line.discount, line.price_subtotal,
                 line.price_subtotal_incl, sorted(line.tax_ids.ids)]
                for line in self.lines
            ], key=lambda line: str(line[0])),
        }
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()

    def _boteco_matches_original_state(self):
        self.ensure_one()
        return bool(
            self.state == "draft" and not self.payment_ids and not self.account_move
            and not self.to_invoice and self.boteco_submission_state_digest
            and self.boteco_submission_state_digest == self._boteco_state_digest()
        )

    @api.model
    def boteco_create_draft(self, payload):
        """Create-only v1. Explicit authorization before narrow privileged native POS call."""
        # A readonly bearer uses a PostgreSQL readonly cursor in Odoo 20.
        # Reject explicitly rather than surfacing a database HTTP 500.
        if self.env.cr.readonly:
            raise AccessError("Writable Boteco draft credential required")
        digest = _validate(payload)
        actor, orders, config = self._boteco_authorized_scope(payload)
        session = orders.env["pos.session"].browse(payload["session_id"]).exists()
        table = orders.env["restaurant.table"].browse(payload["table_id"]).exists()
        if (not session or session.config_id != config or not table or not table.active
                or table.floor_id.active is False or config not in table.floor_id.pos_config_ids
                or any(c.company_id != config.company_id for c in table.floor_id.pos_config_ids)):
            raise AccessError("Invalid draft scope")

        # Serialize table creation with native Restaurant's own table-row update.
        # PostgreSQL/Odoo transaction retry handles serialization failures.
        orders.env.cr.execute(SQL(
            "UPDATE restaurant_table SET write_date = write_date WHERE id = %s", table.id
        ))
        orders.env.cr.execute(SQL("SELECT id FROM pos_session WHERE id = %s FOR UPDATE", session.id))
        session.invalidate_recordset(["state"])
        if session.state != "opened" or config.current_session_id != session:
            raise ValidationError("An open current session is required")

        previous = orders.search([("uuid", "=", payload["order_uuid"])], limit=1)
        if previous:
            if (previous.company_id != config.company_id or previous.config_id != config
                    or previous.session_id != session or previous.table_id != table
                    or previous.user_id.id != actor.id
                    or previous.boteco_submission_digest != digest
                    or not previous._boteco_matches_original_state()):
                raise ValidationError("Draft conflict")
            return previous._boteco_draft_result(replayed=True)
        if orders.search_count([
            ("config_id", "=", config.id), ("table_id", "=", table.id), ("state", "=", "draft"),
        ]):
            raise ValidationError("Table already has an open draft")
        if orders.env["pos.order.line"].search_count([("uuid", "in", [l["uuid"] for l in payload["lines"]])]):
            raise ValidationError("Draft line conflict")

        pricelist = config.pricelist_id
        currency = config.currency_id
        if (not pricelist or not currency or pricelist.currency_id != currency
                or config.cash_rounding or config.use_presets):
            raise ValidationError("Unsupported pricing configuration")
        fiscal_position = config.default_fiscal_position_id
        commands = []
        total_base = total_included = 0.0
        for line in payload["lines"]:
            product = orders.env["product.product"].browse(line["product_id"]).exists()
            if (not product or not product.active or not product.available_in_pos
                    or (product.company_id and product.company_id != config.company_id)
                    or (config.limit_categories and not product.pos_categ_ids & config.iface_available_categ_ids)):
                raise AccessError("Product not available for this POS")
            if product.type == "combo" or product.product_tmpl_id.attribute_line_ids:
                raise ValidationError("Unsupported product configuration")
            qty = line["quantity"]
            price = pricelist._get_product_price(product, qty)
            if not math.isfinite(price) or price < 0:
                raise ValidationError("Unsupported product price")
            taxes = fiscal_position.map_tax(product.taxes_id.filtered_domain(
                orders.env["account.tax"]._check_company_domain(config.company_id)
            ))
            amounts = taxes.compute_all(price, currency, qty, product=product) if taxes else {
                "total_excluded": currency.round(price * qty),
                "total_included": currency.round(price * qty),
            }
            total_base += amounts["total_excluded"]
            total_included += amounts["total_included"]
            commands.append([0, 0, {
                "uuid": line["uuid"], "product_id": product.id, "qty": qty,
                "note": line["note"], "price_unit": price,
                "price_subtotal": amounts["total_excluded"],
                "price_subtotal_incl": amounts["total_included"],
                "tax_ids": [Command.set(taxes.ids)],
            }])

        orders.sync_from_ui([{
            "uuid": payload["order_uuid"], "state": "draft", "session_id": session.id,
            "company_id": config.company_id.id, "table_id": table.id, "user_id": actor.id,
            "date_order": fields.Datetime.to_string(fields.Datetime.now()),
            "name": "Boteco draft", "pricelist_id": pricelist.id,
            "fiscal_position_id": fiscal_position.id, "partner_id": False,
            "lines": commands, "payment_ids": [], "to_invoice": False,
            "amount_paid": 0, "amount_return": 0,
            "amount_tax": currency.round(total_included - total_base),
            "amount_total": currency.round(total_included),
            "boteco_submission_digest": digest,
        }])
        created = orders.search([("uuid", "=", payload["order_uuid"])], limit=1)
        if not created or created.state != "draft" or created.payment_ids or created.account_move:
            raise ValidationError("Draft persistence failed")
        created.boteco_submission_state_digest = created._boteco_state_digest()
        return created._boteco_draft_result(replayed=False)

    def _boteco_draft_result(self, replayed):
        self.ensure_one()
        return {
            "version": 1, "order_id": self.id, "order_uuid": self.uuid,
            "state": self.state, "currency_id": self.currency_id.id,
            "amount_total": self.amount_total, "amount_tax": self.amount_tax,
            "line_uuids": sorted(self.lines.mapped("uuid")), "replayed": replayed,
        }
