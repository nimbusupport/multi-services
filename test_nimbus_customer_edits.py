import os
from unittest import TestCase
from unittest.mock import Mock, patch
from uuid import uuid4

from cryptography.fernet import Fernet

import app


class CustomerEdits(TestCase):
    def setUp(self):
        number = "ORD-2026-99901"
        self.path = "/nimbus-360-central/customer/" + number
        self.origin = {"Origin": "http://localhost"}
        self.client = app.app.test_client()
        self.card = app.nimbus_forms.customer_card_from_record({"payload": {
            "order": {"order_number": number, "project_number": "123"},
            "customer": {"business_name": "לקוח בדיקה"}}})
        self.card["order_id"] = str(uuid4())
        with self.client.session_transaction() as session:
            session.update(logged_in=True, username="employee@example.com", role="user",
                           full_name="עובד בדיקה", allowed_pages=["nimbus_360"], access_level="read_write")
        self.enterContext(patch.dict(os.environ, NIMBUS_PBX_KEY=Fernet.generate_key().decode()))
        self.enterContext(patch.object(app, "get_user_profile_by_email", return_value=None))
        self.enterContext(patch.object(app, "get_nimbus_customer_card", return_value=self.card))
        self.enterContext(patch.object(app.nimbus_order_inbox, "enabled", return_value=True))
        self.enterContext(patch.object(app, "register_service_activity"))
        self.db = self.enterContext(patch.object(app, "_supabase_request", side_effect=self.storage))
        self.rows = []
        self.data = dict(order_id=self.card["order_id"], domain="1234", username="cdruser",
                         password="test-secret", extensions=[dict(number="200", password="test-extension")])

    def storage(self, method, path, **kwargs):
        if method == "GET":
            self.assertEqual(path, "nimbus_pbx_setups")
            return Mock(json=lambda: self.rows)
        body = kwargs["json_body"]
        if path == "rpc/nimbus_create_manual_pbx":
            if self.rows:
                return Mock(json=lambda: False)
            self.rows.append(dict(run_id=body["p_run"], domain=body["p_domain"], encrypted_data=body["p_data"]))
        else:
            self.assertEqual(path, "rpc/nimbus_edit_business")
        return Mock(json=lambda: True)

    def save(self, **extra):
        return self.client.post(self.path + "/pbx/manual", headers=self.origin, json={**self.data, **extra})

    def test_centrex_defaults(self):
        self.card.update(domain_number="6769", phone_range_start="0772354270",
                         phone_range="0772354270 – 0772354279", items=[
                             dict(sku="HOT-000007", quantity="2.00"),
                             dict(sku="hot-000007", quantity=1),
                             dict(sku="HOT-000050", quantity=12)])
        html = self.client.get(self.path).get_data(as_text=True)
        self.assertIn('data-licenses="3" data-leading="0772354270"', html)
        self.assertIn('name="domain" value="6769"', html)
        self.assertNotIn("Aa@0772354270", html)
        self.assertEqual(app.nimbus_forms.centrex_licenses({"items": []}), 0)

    def test_manual(self):
        html = self.client.get(self.path).get_data(as_text=True)
        self.assertIn('id="manual-pbx"', html)
        self.assertIn('id="business-editor"', html)
        self.assertEqual(self.save(created="2025-08-12T09:05").status_code, 200)
        self.assertNotIn("test-secret", str(self.rows))
        record = app.load_pbx(self.card["order_number"])
        self.assertEqual(record["domain_created_at"], "2025-08-12T09:05:00+03:00")
        self.assertEqual(record["extensions"]["200"], "test-extension")
        self.assertEqual(self.save().status_code, 409)
        html = self.client.get(self.path).get_data(as_text=True)
        self.assertNotIn('id="manual-pbx"', html)
        self.assertNotIn("test-extension", html)

    def test_validation(self):
        self.assertEqual(self.save(extensions=self.data["extensions"] * 2).status_code, 400)
        self.assertEqual(self.save(created="2099-12-12T12:00").status_code, 400)
        with patch.dict(os.environ, NIMBUS_PBX_KEY=""):
            self.assertEqual(self.save().status_code, 503)
        self.db.assert_not_called()

    def test_permissions(self):
        for origin, access in [("https://example.org", "read_write"), ("http://localhost", "read_only")]:
            with self.client.session_transaction() as session:
                session["access_level"] = access
            self.origin["Origin"] = origin
            self.assertEqual(self.save().status_code, 403)
            self.assertEqual(self.client.patch(self.path + "/business", headers=self.origin, json={}).status_code, 403)
        self.db.assert_not_called()
        html = self.client.get(self.path).get_data(as_text=True)
        self.assertNotIn('id="manual-pbx"', html)
        self.assertNotIn('id="business-editor"', html)

    def test_write_permission_changes_in_open_session(self):
        profile = dict(active=True, allowed_pages=["nimbus_360"], access_level="read_only")
        with patch.object(app, "get_user_profile_by_email", return_value=profile):
            self.assertEqual(self.save().status_code, 403)
            profile["access_level"] = "read_write"
            self.assertEqual(self.save().status_code, 200)
        record = app.load_pbx(self.card["order_number"])
        self.assertEqual(record["created_by"], "עובד בדיקה")
        created = app.datetime.fromisoformat(record["domain_created_at"])
        self.assertLess(abs((app.israel_now() - created).total_seconds()), 10)

    def test_business(self):
        changes = dict(contact_name="לקוח חדש", phone="0501234567", phone_range="031234567",
                       discrete_phone_numbers="039999999,039999999")
        data = dict(order_id=self.card["order_id"], changes=changes,
                    previous={k: self.card.get(k) for k in [*changes, "phone_range_start"]})
        path = self.path + "/business"
        self.assertEqual(self.client.patch(path, json=data, headers=self.origin).status_code, 200)
        saved = self.db.call_args.kwargs["json_body"]["p_changes"]
        self.assertEqual(saved["phone_range_start"], "031234567")
        self.assertEqual(saved["discrete_phone_numbers"], ["039999999"])
        changes["technician_name"] = "אחר"
        self.assertEqual(self.client.patch(path, json=data, headers=self.origin).status_code, 400)
