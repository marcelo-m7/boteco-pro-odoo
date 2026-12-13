from odoo import release
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestMobileContract(TransactionCase):
    def test_major_version(self):
        self.assertEqual(release.version_info[0], 20)

    def test_native_mobile_fields(self):
        expected = {
            "res.users": "id name login company_id company_ids lang tz",
            "res.company": "id name currency_id country_id",
            "pos.config": "id name company_id active limit_categories iface_available_categ_ids module_pos_restaurant current_session_state currency_id pricelist_id available_pricelist_ids use_pricelist payment_method_ids current_session_id",
            "pos.category": "id name parent_id sequence",
            "product.product": "id display_name lst_price product_tmpl_id default_code barcode uom_id currency_id pos_categ_ids write_date",
            "restaurant.floor": "id name pos_config_ids sequence",
            "restaurant.table": "id table_number seats floor_id active",
            "pos.session": "id name state config_id user_id currency_id payment_method_ids rescue start_at stop_at",
            "pos.payment.method": "id name active is_cash_count split_transactions sequence type payment_method_type",
            "res.currency": "id name symbol position decimal_places rounding",
            "product.pricelist": "id name currency_id company_id active",
        }
        for model, fields in expected.items():
            with self.subTest(model=model):
                missing = set(fields.split()) - set(self.env[model]._fields)
                self.assertFalse(missing, f"{model}: missing {sorted(missing)}")
